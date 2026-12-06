from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Case, F, OuterRef, Subquery, When
from django.db.models.functions import Coalesce
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.access import business_member
from accounts.models import Business
from accounts.verification import has_verified_authority
from orders.views import get_order, render_order
from wifaq.demo_checkout import processing_delay_ms, select_method, submit_result

from . import services
from .forms import ApprovalForm, PayoutRequestForm, PayoutResultForm, TopUpForm
from .models import DemoPayment, DemoPayout, DemoTopUp, DemoWallet


@business_member
@require_http_methods(["GET", "POST"])
def wallet(request, membership):
    if not membership.is_owner:
        raise PermissionDenied
    business = membership.business
    account = DemoWallet.objects.filter(business=business).first()
    requires_review = settings.REQUIRE_BUSINESS_VERIFICATION
    approved = requires_review and has_verified_authority(business, user=request.user)
    can_fund = services.can_fund_shop_wallet(membership, wallet_exists=account is not None, approved=approved)
    form = TopUpForm(initial={"request_key": uuid4()}) if can_fund else None
    status = 200
    error = ""
    if request.method == "POST":
        if not can_fund:
            raise PermissionDenied
        form = TopUpForm(request.POST)
        if form.is_valid():
            try:
                payment = services.start_top_up(
                    membership=membership,
                    request_key=form.cleaned_data["request_key"],
                    amount_minor=int(form.cleaned_data["amount"] * 100),
                )
            except services.BankingConflict as conflict:
                status = 409
                error = str(conflict)
            else:
                return redirect("top-up-checkout", pk=payment.pk)
        else:
            status = 400
            error = "Check the top-up amount and try again."
    return render(request, "banking/wallet.html", {
        "membership": membership,
        "wallet": account,
        "reserved_minor": services.reserved_total(business) if account else 0,
        "top_up_form": form,
        "error": error,
        "requires_review": requires_review,
        "approved": approved,
        "pending_top_up": (
            DemoTopUp.objects.filter(wallet=account, status=DemoTopUp.Status.PENDING).order_by("-pk").first()
            if can_fund else None
        ),
        "pending_payout_minor": services.pending_payout_total(business) if business.kind == Business.Kind.SUPPLIER else 0,
    }, status=status)


def shop_top_up(membership, pk):
    if not membership.is_owner or membership.business.kind != Business.Kind.SHOP:
        raise PermissionDenied
    return get_object_or_404(DemoTopUp, pk=pk, wallet__business=membership.business)


@business_member
@require_http_methods(["GET", "POST"])
def top_up_checkout(request, membership, pk):
    payment = shop_top_up(membership, pk)
    pending = payment.status == DemoTopUp.Status.PENDING
    if pending and payment.gateway_ready_at:
        return redirect("top-up-gateway", pk=pk)
    error = ""
    if request.method == "POST" and pending:
        method = request.POST.get("method")
        if method in DemoTopUp.Method.values:
            select_method(payment, method)
            return redirect("top-up-handoff", pk=pk)
        error = "Choose a payment method."
    return render(request, "banking/top_up_checkout.html", {
        "membership": membership, "wallet_payment": True, "payment": payment, "error": error,
    }, status=400 if error else 200)


@business_member
@require_safe
def top_up_handoff(request, membership, pk):
    payment = shop_top_up(membership, pk)
    if payment.status != DemoTopUp.Status.PENDING or not payment.method:
        return redirect("top-up-checkout", pk=pk)
    if payment.gateway_ready_at:
        return redirect("top-up-gateway", pk=pk)
    return render(request, "payments/handoff.html", {
        "membership": membership, "wallet_payment": True, "payment": payment,
        "checkout_url": reverse("top-up-checkout", args=[pk]), "gateway_url": reverse("top-up-gateway", args=[pk]),
    })


@business_member
@require_http_methods(["GET", "POST"])
def top_up_gateway(request, membership, pk):
    payment = shop_top_up(membership, pk)
    if payment.status != DemoTopUp.Status.PENDING or not payment.method:
        return redirect("top-up-checkout", pk=pk)
    error = ""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "check":
            try:
                services.finish_top_up(payment=payment, membership=membership)
            except services.BankingConflict as conflict:
                error = str(conflict)
        elif action in ("approve", "decline") and request.POST.get("method") == payment.method:
            submit_result(payment, payment.method, approved=action == "approve")
        else:
            return HttpResponseBadRequest("Reload the payment page and try again.")
        if not error:
            payment.refresh_from_db()
            return redirect("top-up-gateway" if payment.status == DemoTopUp.Status.PENDING else "top-up-checkout", pk=pk)
    return render(request, "payments/gateway.html", {
        "membership": membership, "wallet_payment": True, "payment": payment, "error": error,
        "delay_ms": processing_delay_ms(payment), "payment_purpose": "Wifaq wallet top-up",
        "return_url": reverse("banking"), "return_label": "Wallet",
        "checkout_url": reverse("top-up-checkout", args=[pk]),
    }, status=409 if error else 200)


@business_member
@require_http_methods(["GET", "POST"])
def supplier_payout(request, membership, pk):
    if not membership.is_owner or membership.business.kind != Business.Kind.SUPPLIER:
        raise PermissionDenied
    payment = get_object_or_404(
        DemoPayment.objects.select_related("order__buyer"),
        order_id=pk, order__supplier=membership.business, settled_minor__gt=0,
    )
    error = ""
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "request":
                form = PayoutRequestForm(request.POST)
                if not form.is_valid():
                    return HttpResponseBadRequest("Reload the payout and try again.")
                services.request_payout(membership=membership, payment=payment, **form.cleaned_data)
            elif action in (DemoPayout.Status.DEPOSITED, DemoPayout.Status.FAILED):
                form = PayoutResultForm(request.POST)
                if not form.is_valid():
                    return HttpResponseBadRequest("Choose a pending payout.")
                payout = get_object_or_404(payment.payouts, pk=form.cleaned_data["payout"])
                services.finish_payout(membership=membership, payout=payout, outcome=action)
            else:
                return HttpResponseBadRequest("Choose a payout action.")
        except services.BankingConflict as conflict:
            error = str(conflict)
        else:
            return redirect("supplier-payout", pk=pk)
    attempts = list(payment.payouts.all()[:20])
    return render(request, "banking/payout.html", {
        "membership": membership, "wallet_payment": True, "payment": payment, "attempts": attempts,
        "latest": attempts[0] if attempts else None, "error": error,
        "payout_request": PayoutRequestForm(initial={"request_key": uuid4()}),
    }, status=409 if error else 200)


@business_member
@require_safe
def billing(request, membership):
    if not membership.is_owner:
        raise PermissionDenied
    business = membership.business
    is_shop = business.kind == Business.Kind.SHOP
    tabs = {"orders": "Payments" if is_shop else "Payouts"}
    if is_shop:
        tabs.update({"top-ups": "Top-ups", "membership": "Membership"})

    active = request.GET.get("type", "orders")
    if active not in tabs:
        active = "orders"
    if active == "top-ups":
        activity = Case(
            When(status=DemoTopUp.Status.PENDING, then=F("created_at")), default=Coalesce("confirmed_at", "decided_at"),
        )
        rows = DemoTopUp.objects.filter(wallet__business=business).order_by(activity.desc(nulls_last=True), "-pk")
    elif active == "membership":
        rows = business.supplier_access_payments.all()
    else:
        participant = {"order__buyer": business} if is_shop else {"order__supplier": business}
        rows = DemoPayment.objects.select_related("order__buyer", "order__supplier").filter(
            settled_minor__isnull=False, **participant,
        ).order_by(F("settled_at").desc(nulls_last=True), "-pk")
        if not is_shop:
            payouts = DemoPayout.objects.filter(payment=OuterRef("pk"))
            rows = rows.filter(settled_minor__gt=0).annotate(
                payout_status=Subquery(payouts.values("status")[:1]),
                payout_pk=Subquery(payouts.values("pk")[:1]),
            )

    return render(request, "banking/billing.html", {
        "membership": membership, "is_shop": is_shop, "tabs": tabs, "active": active,
        "transaction_page": Paginator(rows, 20).get_page(request.GET.get("page")),
    })


@business_member
@require_POST
def verify(request, membership):
    if not membership.is_owner:
        raise PermissionDenied
    try:
        services.activate_wallet(membership)
    except services.BankingConflict:
        return redirect("business-verification")
    return redirect("banking")


@business_member
@require_POST
def reserve(request, membership, pk):
    order = get_order(membership, pk)
    if not membership.is_owner or order.buyer_id != membership.business_id:
        raise PermissionDenied
    try:
        services.reserve(order=order, membership=membership)
    except services.BankingConflict as conflict:
        return render_order(request, membership, get_order(membership, pk), str(conflict), status=409)
    return redirect("order", pk=pk)


@business_member
@require_POST
def approve(request, membership, pk):
    order = get_order(membership, pk)
    if not membership.is_owner or order.buyer_id != membership.business_id:
        raise PermissionDenied
    form = ApprovalForm(request.POST)
    if not form.is_valid():
        return render_order(request, membership, order, "Reload the order before approving payment.", status=400)
    try:
        services.settle(order=order, membership=membership, **form.cleaned_data)
    except services.BankingConflict as conflict:
        return render_order(request, membership, get_order(membership, pk), str(conflict), status=409)
    return redirect("order", pk=pk)
