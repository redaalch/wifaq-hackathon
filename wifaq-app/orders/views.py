from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.access import business_member
from accounts.models import Business
from accounts.verification import has_verified_authority
from banking.models import DemoWallet
from marketplace.forms import SupplierRatingForm
from marketplace.models import Listing, SupplierRating
from marketplace.subscriptions import supplier_access_required
from marketplace.suppliers import leave_supplier_rating

from . import handoffs, services
from .forms import DeliveryCountForm, DeliveryResponseForm, OrderRequestForm, OrderResponseForm
from .models import Delivery, Order


def get_order(membership, pk):
    return get_object_or_404(services.orders_for_business(membership.business), pk=pk)


def render_order(request, membership, order, error="", status=200, rating_form=None):
    delivery = getattr(order, "delivery", None)
    is_supplier = membership.business_id == order.supplier_id
    show_payment = settings.DEMO_BANKING and delivery is not None
    payment = getattr(order, "demo_payment", None) if show_payment or settings.DEMO_DISPUTES else None
    ticket = getattr(order, "dispute", None)
    dispute = ticket if settings.DEMO_DISPUTES else None
    dispute_open = ticket is not None and ticket.is_open
    handoff = getattr(delivery, "handoff", None)
    check_in_open = handoffs.is_open_for_check_in(order, delivery, disputed=ticket is not None)
    check_in_available = check_in_open and not (handoff and handoff.checked_in_at)
    owner_can_pay = (
        show_payment and not is_supplier and membership.is_owner and not dispute_open
        and (delivery.status != Delivery.Status.RESOLVED or delivery.accepted_quantity > 0)
    )
    verification_needed = (
        owner_can_pay and settings.REQUIRE_BUSINESS_VERIFICATION
        and not has_verified_authority(order.buyer, user=request.user)
    )
    can_pay = owner_can_pay and not verification_needed
    buyer_wallet = DemoWallet.objects.filter(business=order.buyer).first() if can_pay else None
    needs_payee = (
        payment is not None and payment.settled_minor is None
        and delivery.count_final and delivery.accepted_quantity > 0
    )
    waiting_for_payee = needs_payee and (
        not DemoWallet.objects.filter(business=order.supplier).exists()
        or (settings.REQUIRE_BUSINESS_VERIFICATION and not has_verified_authority(order.supplier))
    )
    reviewable = show_payment and membership.is_owner and not is_supplier and not dispute and (
        payment is not None and payment.settled_minor is not None and payment.settled_minor > 0
        and delivery.status == Delivery.Status.AGREED and order.status == Order.Status.ACCEPTED
    )
    rating = getattr(order, "supplier_rating", None) if reviewable else None
    return render(request, "orders/detail.html", {
        "membership": membership,
        "order": order,
        "delivery": delivery,
        "delivery_events": delivery.events.all() if delivery is not None else (),
        "handoff_checked_in_at": handoff.checked_in_at if handoff else None,
        "handoff_code_active": handoff is not None and handoff.expires_at > timezone.now(),
        "can_issue_handoff": is_supplier and membership.is_owner and check_in_available,
        "can_scan_handoff": not is_supplier and check_in_available,
        "dispute": dispute,
        "dispute_open": dispute_open,
        "can_open_dispute": (
            settings.DEMO_DISPUTES and order.status == Order.Status.ACCEPTED
            and delivery is not None and dispute is None
            and (payment is None or payment.settled_minor is None)
        ),
        "error": error,
        "is_supplier": is_supplier,
        "show_payment": show_payment,
        "payment": payment,
        "can_pay": can_pay,
        "payment_verification_needed": verification_needed,
        "buyer_wallet": buyer_wallet,
        "waiting_for_payee": waiting_for_payee,
        "supplier_rating": rating,
        "rating_form": (rating_form or SupplierRatingForm()) if reviewable and not rating else None,
        "can_answer_order": is_supplier and membership.is_owner and order.status == Order.Status.REQUESTED,
        "can_report_delivery": ticket is None and delivery is not None and not is_supplier and not delivery.count_final,
        "can_answer_delivery": (
            ticket is None and delivery is not None and is_supplier and membership.is_owner
            and delivery.status == Delivery.Status.PROPOSED
        ),
    }, status=status)


@business_member
@require_POST
def rate_supplier(request, membership, pk):
    order = get_order(membership, pk)
    if not membership.is_owner or order.buyer_id != membership.business_id:
        raise PermissionDenied
    if SupplierRating.objects.filter(order=order).exists():
        return redirect("order", pk=pk)
    form = SupplierRatingForm(request.POST)
    if not form.is_valid():
        return render_order(request, membership, order, status=400, rating_form=form)
    if not leave_supplier_rating(order, form.cleaned_data):
        return render_order(request, membership, order, "You can rate the supplier after payment settles.", status=409)
    return redirect("order", pk=pk)


@business_member
def order_list(request, membership):
    return render(request, "orders/list.html", {
        "membership": membership, "orders": services.orders_for_business(membership.business)[:100],
    })


@business_member
def order_detail(request, membership, pk):
    return render_order(request, membership, get_order(membership, pk))


@business_member
@require_POST
@supplier_access_required
def request_order(request, membership, listing_id):
    if not membership.is_owner or membership.business.kind != Business.Kind.SHOP:
        raise PermissionDenied
    form = OrderRequestForm(request.POST)
    if form.is_valid():
        try:
            order = services.create_order(buyer=membership.business, listing_id=listing_id, **form.cleaned_data)
        except Listing.DoesNotExist as error:
            raise Http404 from error
        except services.OrderConflict as error:
            return HttpResponse(str(error), status=409, content_type="text/plain; charset=utf-8")
        return redirect("order", pk=order.pk)
    listing = get_object_or_404(Listing.objects.select_related("supplier"), pk=listing_id, active=True,
                               supplier__kind=Business.Kind.SUPPLIER)
    return render(request, "marketplace/listing.html", {
        "membership": membership, "listing": listing, "form": form,
    }, status=400)


@business_member
@require_POST
def respond_to_order(request, membership, pk):
    order = get_order(membership, pk)
    if not membership.is_owner or order.supplier_id != membership.business_id:
        raise PermissionDenied
    form = OrderResponseForm(request.POST)
    if not form.is_valid():
        return render_order(request, membership, order, "Choose Accept order or Decline order.", status=400)
    try:
        services.decide_order(order=order, supplier=membership.business, **form.cleaned_data)
    except services.OrderConflict as error:
        return render_order(request, membership, get_order(membership, pk), str(error), status=409)
    return redirect("order", pk=order.pk)


@business_member
@require_POST
def report_delivery(request, membership, pk):
    order = get_order(membership, pk)
    if order.buyer_id != membership.business_id:
        raise PermissionDenied
    form = DeliveryCountForm(request.POST, ordered_quantity=order.quantity)
    if not form.is_valid():
        return render_order(request, membership, order, "Enter a count between zero and the ordered quantity.", status=400)
    try:
        services.record_count(order=order, membership=membership, **form.cleaned_data)
    except services.OrderConflict as error:
        return render_order(request, membership, get_order(membership, pk), str(error), status=409)
    return redirect("order", pk=order.pk)


@business_member
@require_POST
def respond_to_delivery(request, membership, pk):
    order = get_order(membership, pk)
    if not membership.is_owner or order.supplier_id != membership.business_id:
        raise PermissionDenied
    form = DeliveryResponseForm(request.POST)
    if not form.is_valid():
        return render_order(request, membership, order, "Choose Confirm count or Request recount.", status=400)
    try:
        services.decide_count(order=order, membership=membership, **form.cleaned_data)
    except services.OrderConflict as error:
        return render_order(request, membership, get_order(membership, pk), str(error), status=409)
    return redirect("order", pk=order.pk)
