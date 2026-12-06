from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from accounts.access import business_member
from accounts.models import Business
from wifaq.demo_checkout import processing_delay_ms

from .models import SupplierAccessPayment
from .subscriptions import (
    ACCESS_DAYS, CIH_DISCOUNT_PERCENT, PLAN_PRICE_MINOR, active_supplier_access, finish_simulated_checkout,
    membership_checkout_enabled, membership_quote, select_simulated_method, start_checkout, submit_simulated_payment,
)


@business_member
@require_http_methods(["GET", "POST"])
def supplier_membership(request, membership):
    checkout_available = membership_checkout_enabled()
    business = membership.business
    if business.kind != Business.Kind.SHOP:
        return redirect("directory")
    if request.method == "POST":
        if not membership.is_owner or not checkout_available:
            raise PermissionDenied
        payment = start_checkout(membership)
        if payment is not None:
            return redirect("supplier-membership-checkout", pk=payment.pk)
        return redirect("supplier-membership")
    active = active_supplier_access(business)
    recent_payment = business.supplier_access_payments.first() if membership.is_owner else None
    amount, cih_discount = membership_quote(business)
    if recent_payment and recent_payment.status == SupplierAccessPayment.Status.PENDING:
        amount, cih_discount = recent_payment.amount_minor, recent_payment.cih_discount
    return render(request, "marketplace/membership.html", {
        "membership": membership,
        "active": active,
        "recent_payment": recent_payment,
        "amount": amount,
        "regular_price": PLAN_PRICE_MINOR,
        "cih_discount": cih_discount,
        "discount_percent": CIH_DISCOUNT_PERCENT,
        "access_days": ACCESS_DAYS,
        "checkout_available": checkout_available,
    })


@business_member
@require_http_methods(["GET", "POST"])
def supplier_membership_checkout(request, membership, pk):
    checkout_available = membership_checkout_enabled()
    payment = shop_payment(membership, pk)
    if checkout_available and payment.status == SupplierAccessPayment.Status.PENDING and payment.gateway_ready_at:
        return redirect("supplier-membership-gateway", pk=pk)
    error = ""
    if request.method == "POST":
        if not checkout_available:
            raise PermissionDenied
        if payment.status != SupplierAccessPayment.Status.PENDING:
            return redirect("supplier-membership-checkout", pk=pk)
        method = request.POST.get("method")
        if method in SupplierAccessPayment.Method.values:
            select_simulated_method(payment, method)
            return redirect("supplier-membership-handoff", pk=pk)
        error = "Choose a payment method."
    return render(request, "marketplace/membership_checkout.html", {
        "membership": membership,
        "membership_payment": True,
        "payment": payment,
        "active": active_supplier_access(membership.business),
        "access_days": ACCESS_DAYS,
        "discount_percent": CIH_DISCOUNT_PERCENT,
        "checkout_available": checkout_available,
        "error": error,
    }, status=400 if error else 200)


def shop_payment(membership, pk):
    if not membership.is_owner or membership.business.kind != Business.Kind.SHOP:
        raise PermissionDenied
    return get_object_or_404(SupplierAccessPayment, pk=pk, business_id=membership.business_id)


@business_member
@require_safe
def supplier_membership_handoff(request, membership, pk):
    if not membership_checkout_enabled():
        raise PermissionDenied
    payment = shop_payment(membership, pk)
    if payment.status != SupplierAccessPayment.Status.PENDING or not payment.method:
        return redirect("supplier-membership-checkout", pk=pk)
    if payment.gateway_ready_at:
        return redirect("supplier-membership-gateway", pk=pk)
    return render(request, "payments/handoff.html", {
        "membership": membership, "membership_payment": True, "payment": payment,
        "checkout_url": reverse("supplier-membership-checkout", args=[pk]),
        "gateway_url": reverse("supplier-membership-gateway", args=[pk]),
    })


@business_member
@require_http_methods(["GET", "POST"])
def supplier_membership_gateway(request, membership, pk):
    if not membership_checkout_enabled():
        raise PermissionDenied
    payment = shop_payment(membership, pk)
    if payment.status != SupplierAccessPayment.Status.PENDING or not payment.method:
        return redirect("supplier-membership-checkout", pk=pk)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "check":
            finish_simulated_checkout(payment)
        elif action in ("approve", "decline") and request.POST.get("method") == payment.method:
            submit_simulated_payment(payment, payment.method, approved=action == "approve")
        else:
            return HttpResponseBadRequest("Reload the payment page and try again.")
        payment.refresh_from_db()
        destination = ("supplier-membership-gateway" if payment.status == SupplierAccessPayment.Status.PENDING
                       else "supplier-membership-checkout")
        return redirect(destination, pk=pk)
    return render(request, "payments/gateway.html", {
        "membership": membership, "membership_payment": True, "payment": payment,
        "delay_ms": processing_delay_ms(payment), "payment_purpose": "Wifaq shop membership",
        "return_url": reverse("supplier-membership"), "return_label": "Membership",
        "checkout_url": reverse("supplier-membership-checkout", args=[pk]),
    })
