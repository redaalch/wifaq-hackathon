from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction
from django.db.models import F, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.access import business_member
from accounts.models import Business
from banking.services import BankingConflict

from .dispute_forms import DisputeForm, DisputeMessageForm, DisputeResolutionForm, DisputeVideoForm
from .dispute_services import lock_open_ticket, resolve_dispute, reviewable_tickets
from .models import Delivery, DisputeEvidence, DisputeMessage, DisputeTicket, Order
from .services import OrderConflict, lock_accepted_order
from .views import get_order


def render_ticket(
    request, ticket, membership=None, *, message_form=None, video_form=None,
    resolution_form=None, preview=None, error="", status=200,
):
    is_reviewer = membership is None
    own_side = membership.business.kind if membership else None
    evidence = {clip.side: clip for clip in ticket.evidence.defer("content")}
    resolution = getattr(ticket, "resolution", None)
    can_resolve = is_reviewer and resolution is None and settings.DEMO_BANKING
    payment = getattr(ticket.order, "demo_payment", None) if can_resolve else None
    if can_resolve and resolution_form is None:
        resolution_form = DisputeResolutionForm(ordered_quantity=ticket.order.quantity)
    return render(request, "orders/dispute_ticket.html", {
        "membership": membership,
        "order": ticket.order,
        "ticket": ticket,
        "is_reviewer": is_reviewer,
        "messages_in_ticket": ticket.messages.all(),
        "clips": [
            {"side": side, "label": label, "file": evidence.get(side), "can_download": is_reviewer or side == own_side}
            for side, label in (
                (Business.Kind.SUPPLIER, "Packing and sealing"),
                (Business.Kind.SHOP, "Opening and count"),
            )
        ],
        "request_clip": resolution is None and own_side is not None and own_side not in evidence,
        "video_form": DisputeVideoForm() if video_form is None else video_form,
        "message_form": DisputeMessageForm() if message_form is None else message_form,
        "resolution": resolution,
        "can_resolve": can_resolve,
        "resolution_form": resolution_form,
        "reservation": payment if payment and payment.settled_minor is None else None,
        "preview": preview,
        "error": error,
    }, status=status)


@business_member
@require_http_methods(["GET", "POST"])
def order_dispute(request, membership, pk):
    order = get_order(membership, pk)
    ticket = getattr(order, "dispute", None)
    if ticket is not None:
        if request.method == "POST":
            return redirect("order-dispute", pk=pk)
        return render_ticket(request, ticket, membership)
    if order.status != Order.Status.ACCEPTED or getattr(order, "delivery", None) is None:
        raise Http404

    form = DisputeForm(request.POST if request.method == "POST" else None)
    error = ""
    status = 200
    if request.method == "POST":
        if form.is_valid():
            with transaction.atomic():
                if not lock_accepted_order(order):
                    raise Http404
                if Order.objects.filter(pk=pk, demo_payment__settled_minor__isnull=False).exists():
                    error = "This order has already settled. Contact support with the payment reference."
                else:
                    delivery = Delivery.objects.get(order=order)
                    DisputeTicket.objects.get_or_create(order=order, defaults={
                        "opened_by": membership.user, "opened_side": membership.business.kind,
                        "reason": form.cleaned_data["reason"], "delivery_version": delivery.version,
                        "reported_quantity": delivery.accepted_quantity,
                    })
                    return redirect("order-dispute", pk=pk)
            status = 409
        else:
            status = 400
    elif Order.objects.filter(pk=pk, demo_payment__settled_minor__isnull=False).exists():
        raise Http404
    return render(request, "orders/dispute_open.html", {
        "membership": membership, "order": order, "form": form, "error": error,
    }, status=status)


def participant_ticket(membership, pk):
    order = get_order(membership, pk)
    return get_object_or_404(DisputeTicket.objects.select_related("order", "resolution__payment"), order=order)


@business_member
@require_POST
def upload_dispute_video(request, membership, pk):
    ticket = participant_ticket(membership, pk)
    side = membership.business.kind
    if not ticket.is_open or ticket.evidence.filter(side=side).exists():
        return redirect("order-dispute", pk=pk)
    form = DisputeVideoForm(request.POST, request.FILES)
    if not form.is_valid():
        return render_ticket(request, ticket, membership, video_form=form, status=400)
    upload, extension = form.cleaned_data["video"]
    content = upload.read()
    with transaction.atomic():
        if lock_open_ticket(ticket):
            DisputeEvidence.objects.get_or_create(ticket=ticket, side=side, defaults={
                "uploaded_by": membership.user, "extension": extension, "content": content,
            })
    return redirect("order-dispute", pk=pk)


def video_download(ticket, side):
    evidence = get_object_or_404(DisputeEvidence, ticket=ticket, side=side)
    response = HttpResponse(evidence.content, content_type="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{evidence.filename}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@business_member
@require_safe
def participant_video(request, membership, pk, side):
    ticket = participant_ticket(membership, pk)
    if side != membership.business.kind:
        raise Http404
    return video_download(ticket, side)


@business_member
@require_POST
def participant_message(request, membership, pk):
    ticket = participant_ticket(membership, pk)
    return reply_to_ticket(request, ticket, membership)


def reply_to_ticket(request, ticket, membership=None):
    if not ticket.is_open:
        return ticket_redirect(ticket, membership)
    form = DisputeMessageForm(request.POST)
    if not form.is_valid():
        return render_ticket(request, ticket, membership, message_form=form, status=400)
    sender = membership.business.kind if membership else DisputeMessage.Sender.SUPPORT
    with transaction.atomic():
        if lock_open_ticket(ticket):
            DisputeMessage.objects.create(
                ticket=ticket, author=request.user, sender=sender, body=form.cleaned_data["message"],
            )
    return ticket_redirect(ticket, membership)


def ticket_redirect(ticket, membership):
    if membership is None:
        return redirect("support-dispute", pk=ticket.pk)
    return redirect("order-dispute", pk=ticket.order_id)


@login_required
@permission_required("orders.review_dispute", raise_exception=True)
@never_cache
@require_safe
def support_disputes(request):
    tickets = reviewable_tickets(request.user).filter(
        Q(reviewer__isnull=True, resolution__isnull=True) | Q(reviewer=request.user),
    ).select_related("order", "resolution").order_by(F("resolution__resolved_at").desc(nulls_first=True), "-opened_at")
    return render(request, "orders/support_disputes.html", {"tickets": tickets})


@login_required
@permission_required("orders.review_dispute", raise_exception=True)
@never_cache
@require_POST
def claim_dispute(request, pk):
    reviewable_tickets(request.user).filter(pk=pk, reviewer__isnull=True, resolution__isnull=True).update(
        reviewer=request.user,
    )
    assigned_ticket(request, pk)
    return redirect("support-dispute", pk=pk)


def assigned_ticket(request, pk):
    return get_object_or_404(
        reviewable_tickets(request.user).select_related("order__buyer", "order__supplier", "resolution__payment"),
        pk=pk, reviewer=request.user,
    )


@login_required
@permission_required("orders.review_dispute", raise_exception=True)
@never_cache
@require_http_methods(["GET", "POST"])
def support_dispute(request, pk):
    ticket = assigned_ticket(request, pk)
    if request.method == "POST":
        return reply_to_ticket(request, ticket)
    return render_ticket(request, ticket)


@login_required
@permission_required("orders.review_dispute", raise_exception=True)
@never_cache
@require_POST
def support_resolution(request, pk):
    ticket = assigned_ticket(request, pk)
    form = DisputeResolutionForm(request.POST, ordered_quantity=ticket.order.quantity)
    if not form.is_valid():
        return render_ticket(request, ticket, resolution_form=form, status=400)
    if request.POST.get("action") == "confirm":
        try:
            resolve_dispute(ticket=ticket, reviewer=request.user, **form.cleaned_data)
        except (BankingConflict, OrderConflict) as conflict:
            return render_ticket(
                request, assigned_ticket(request, pk), resolution_form=form, error=str(conflict), status=409,
            )
        return redirect("support-dispute", pk=pk)
    if not ticket.is_open:
        return redirect("support-dispute", pk=pk)
    if request.POST.get("action") == "edit":
        return render_ticket(request, ticket, resolution_form=form)
    payment = getattr(ticket.order, "demo_payment", None)
    amount = form.cleaned_data["quantity"] * ticket.order.unit_price_minor
    if payment and (payment.settled_minor is not None or amount > payment.reserved_minor):
        return render_ticket(
            request, ticket, resolution_form=form, error="This reservation cannot cover the decision.", status=409,
        )
    preview = {
        **form.cleaned_data, "amount": amount,
        "returned": payment.reserved_minor - amount if payment else None,
    }
    return render_ticket(request, ticket, preview=preview)


@login_required
@permission_required("orders.review_dispute", raise_exception=True)
@never_cache
@require_safe
def reviewer_video(request, pk, side):
    return video_download(assigned_ticket(request, pk), side)
