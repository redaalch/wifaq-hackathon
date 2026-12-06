from django.conf import settings
from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from accounts.models import Business
from accounts.verification import has_verified_authority
from orders.models import Delivery, DisputeTicket
from orders.services import lock_accepted_order

from .models import DemoPayment, DemoPayout, DemoTopUp, DemoWallet


class BankingConflict(Exception):
    pass


def can_fund_shop_wallet(membership, *, wallet_exists, approved):
    return (
        membership.is_owner and membership.business.kind == Business.Kind.SHOP and wallet_exists
        and (not settings.REQUIRE_BUSINESS_VERIFICATION or approved)
    )


def reserved_total(business):
    return DemoPayment.objects.filter(order__buyer=business, settled_minor__isnull=True).aggregate(
        total=Sum("reserved_minor", default=0),
    )["total"]


def lock_wallet(business):
    # Write first so SQLite serializes payment commands before they read the order or balance.
    if not DemoWallet.objects.filter(business=business).update(available_minor=F("available_minor")):
        raise BankingConflict("Complete simulated verification before using this wallet.")
    return DemoWallet.objects.get(business=business)


def require_verification(business, *, user=None, message="Complete business verification before using this wallet."):
    if settings.REQUIRE_BUSINESS_VERIFICATION and not has_verified_authority(business, user=user, lock=True):
        raise BankingConflict(message)


@transaction.atomic
def activate_wallet(membership):
    require_verification(membership.business, user=membership.user)
    DemoWallet.objects.get_or_create(business=membership.business)


@transaction.atomic
def start_top_up(*, membership, request_key, amount_minor):
    business = membership.business
    wallet = lock_wallet(business)
    require_verification(business, user=membership.user)
    top_up, _ = DemoTopUp.objects.get_or_create(
        wallet=wallet, request_key=request_key,
        defaults={"amount_minor": amount_minor, "status": DemoTopUp.Status.PENDING},
    )
    if top_up.amount_minor != amount_minor:
        raise BankingConflict("That top-up was already submitted with a different amount.")
    return top_up


@transaction.atomic
def finish_top_up(*, payment, membership):
    wallet = lock_wallet(membership.business)
    now = timezone.now()
    ready = DemoTopUp.objects.filter(
        pk=payment.pk, wallet=wallet, status=DemoTopUp.Status.PENDING, gateway_ready_at__lte=now,
    ).first()
    if ready is None:
        return
    ready.decided_at = now
    if ready.gateway_approved:
        require_verification(membership.business, user=membership.user)
        DemoWallet.objects.filter(pk=wallet.pk).update(available_minor=F("available_minor") + ready.amount_minor)
        ready.status = DemoTopUp.Status.PAID
        ready.confirmed_at = now
    else:
        ready.status = DemoTopUp.Status.DECLINED
    ready.save(update_fields=["status", "decided_at", "confirmed_at"])


def pending_payout_total(business):
    return DemoPayout.objects.filter(
        payment__order__supplier=business, status=DemoPayout.Status.PENDING,
    ).aggregate(total=Sum("payment__settled_minor", default=0))["total"]


@transaction.atomic
def request_payout(*, membership, payment, request_key):
    business = membership.business
    require_verification(business, user=membership.user)
    wallet = lock_wallet(business)
    if payment.payouts.filter(
        Q(request_key=request_key) | Q(status__in=(DemoPayout.Status.PENDING, DemoPayout.Status.DEPOSITED)),
    ).exists():
        return
    if wallet.available_minor < payment.settled_minor:
        raise BankingConflict("The wallet does not have enough available funds for this payout.")

    payment.payouts.create(request_key=request_key, requested_by=membership.user)
    DemoWallet.objects.filter(pk=wallet.pk).update(available_minor=F("available_minor") - payment.settled_minor)


@transaction.atomic
def finish_payout(*, membership, payout, outcome):
    business = membership.business
    if outcome == DemoPayout.Status.DEPOSITED:
        require_verification(business, user=membership.user)
    wallet = lock_wallet(business)
    updated = DemoPayout.objects.filter(
        pk=payout.pk, payment__order__supplier=business, status=DemoPayout.Status.PENDING,
    ).update(status=outcome, decided_at=timezone.now())
    if not updated:
        if DemoPayout.objects.filter(pk=payout.pk, payment__order__supplier=business, status=outcome).exists():
            return
        raise BankingConflict("This payout already has a result.")
    if outcome == DemoPayout.Status.FAILED:
        DemoWallet.objects.filter(pk=wallet.pk).update(available_minor=F("available_minor") + payout.payment.settled_minor)


@transaction.atomic
def reserve(*, order, membership):
    if not lock_accepted_order(order):
        raise BankingConflict("The supplier must accept the order before you can reserve funds.")
    if DisputeTicket.objects.filter(order=order, resolution__isnull=True).exists():
        raise BankingConflict("Open the dispute ticket for updates. Payment is paused during review.")
    wallet = lock_wallet(order.buyer)
    require_verification(order.buyer, user=membership.user)
    if DemoPayment.objects.filter(order=order).exists():
        return
    delivery = Delivery.objects.filter(order=order).exclude(status=Delivery.Status.DISPUTED).first()
    if delivery is None:
        raise BankingConflict("The order must be accepted and any recount resolved before reserving funds.")
    amount = delivery.reservation_minor
    if not amount:
        raise BankingConflict("Support closed this order with no payment due.")
    if wallet.available_minor < amount:
        raise BankingConflict("Add enough demo funds to cover the amount due.")
    DemoPayment.objects.create(order=order, reserved_minor=amount)
    DemoWallet.objects.filter(pk=wallet.pk).update(available_minor=F("available_minor") - amount)


@transaction.atomic
def settle(*, order, version, membership):
    if not lock_accepted_order(order):
        raise BankingConflict("The order must be accepted before you can approve payment.")
    if DisputeTicket.objects.filter(order=order, resolution__isnull=True).exists():
        raise BankingConflict("Open the dispute ticket for updates. Payment is paused during review.")
    wallet = lock_wallet(order.buyer)
    require_verification(order.buyer, user=membership.user)
    delivery = Delivery.objects.filter(
        order=order, status__in=(Delivery.Status.AGREED, Delivery.Status.RESOLVED), version=version,
    ).first()
    if delivery is None:
        raise BankingConflict("Check the latest agreed delivery count before approving payment.")
    payment = DemoPayment.objects.filter(order=order).first()
    if payment is None:
        raise BankingConflict("Reserve the order amount before approving payment.")
    if payment.settled_minor is not None:
        return

    settle_reservation(order=order, payment=payment, wallet=wallet, amount=delivery.agreed_minor)


def settle_reservation(*, order, payment, wallet, amount):
    if payment.settled_minor is not None:
        raise BankingConflict("This reservation has already settled.")
    if not 0 <= amount <= payment.reserved_minor:
        raise BankingConflict("The amount to pay must fit within the reservation.")
    if amount:
        require_verification(order.supplier, message="The supplier needs to complete business verification first.")
    if amount and not DemoWallet.objects.filter(business=order.supplier).update(
        available_minor=F("available_minor") + amount,
    ):
        raise BankingConflict("The supplier needs to complete simulated verification first.")
    DemoWallet.objects.filter(pk=wallet.pk).update(
        available_minor=F("available_minor") + payment.reserved_minor - amount,
    )
    payment.settled_minor = amount
    payment.settled_at = timezone.now()
    payment.save(update_fields=["settled_minor", "settled_at"])
