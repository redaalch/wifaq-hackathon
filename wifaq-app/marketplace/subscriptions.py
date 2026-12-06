from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.shortcuts import redirect
from django.utils import timezone

from accounts.models import Business
from accounts.verification import verified_authority_cases
from wifaq.demo_checkout import select_method, submit_result

from .models import SupplierAccessPayment


PLAN_PRICE_MINOR = 14900
CIH_DISCOUNT_PERCENT = 15
ACCESS_DAYS = 30


def membership_quote(business):
    eligible = verified_authority_cases().filter(business=business, cih_offer_confirmed=True).exists()
    amount = PLAN_PRICE_MINOR * (100 - CIH_DISCOUNT_PERCENT) // 100 if eligible else PLAN_PRICE_MINOR
    return amount, eligible


def membership_checkout_enabled():
    return settings.DEBUG or settings.HOSTED_DEMO


def active_supplier_access(business):
    if not membership_checkout_enabled():
        return None
    return SupplierAccessPayment.objects.filter(
        business=business, status=SupplierAccessPayment.Status.PAID, access_until__gt=timezone.now(),
    ).order_by("-access_until").first()


def supplier_access_required(view):
    @wraps(view)
    def with_supplier_access(request, membership, *args, **kwargs):
        if membership.business.kind == Business.Kind.SHOP and not active_supplier_access(membership.business):
            return redirect("supplier-membership")
        return view(request, membership, *args, **kwargs)
    return with_supplier_access


def lock_business(business):
    # The no-op update serializes checkout writes on SQLite and row-locking databases.
    Business.objects.filter(pk=business.pk).update(kind=F("kind"))


@transaction.atomic
def start_checkout(membership):
    business = membership.business
    lock_business(business)
    if active_supplier_access(business):
        return None
    amount, cih_discount = membership_quote(business)
    payment, _ = SupplierAccessPayment.objects.get_or_create(
        business=business, status=SupplierAccessPayment.Status.PENDING,
        defaults={"amount_minor": amount, "cih_discount": cih_discount, "initiated_by": membership.user},
    )
    return payment


@transaction.atomic
def select_simulated_method(payment, method):
    lock_business(payment.business)
    select_method(payment, method)


@transaction.atomic
def submit_simulated_payment(payment, method, approved):
    lock_business(payment.business)
    submit_result(payment, method, approved=approved)


@transaction.atomic
def finish_simulated_checkout(payment):
    lock_business(payment.business)
    now = timezone.now()
    ready = SupplierAccessPayment.objects.filter(
        pk=payment.pk, status=SupplierAccessPayment.Status.PENDING, gateway_ready_at__lte=now,
    ).first()
    if ready is None:
        return
    ready.status = SupplierAccessPayment.Status.PAID if ready.gateway_approved else SupplierAccessPayment.Status.DECLINED
    ready.decided_at = now
    ready.access_until = now + timedelta(days=ACCESS_DAYS) if ready.gateway_approved else None
    ready.save(update_fields=["status", "decided_at", "access_until"])
