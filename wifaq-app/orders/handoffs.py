from datetime import timedelta
from secrets import choice, compare_digest

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables

from .models import Delivery, DeliveryHandoff, DisputeTicket, Order
from .services import lock_accepted_order


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 12
CODE_LIFETIME = timedelta(minutes=15)


class HandoffConflict(Exception):
    pass


def is_open_for_check_in(order, delivery, *, disputed):
    return (
        order.status == Order.Status.ACCEPTED and delivery is not None
        and delivery.status == Delivery.Status.AWAITING and not disputed
    )


def lock_delivery_for_check_in(order):
    if not lock_accepted_order(order):
        raise HandoffConflict("This order is no longer open for delivery check-in.")
    delivery = Delivery.objects.select_for_update().filter(order=order).first()
    if not is_open_for_check_in(order, delivery, disputed=DisputeTicket.objects.filter(order=order).exists()):
        raise HandoffConflict("This order is no longer open for delivery check-in.")
    return delivery


@sensitive_variables("code")
def code_digest(order, code):
    return salted_hmac("wifaq.delivery-handoff.v1", f"{order.pk}:{code}", algorithm="sha256").hexdigest()


@transaction.atomic
@sensitive_variables("code")
def issue_code(order, membership):
    if not membership.is_owner or membership.business_id != order.supplier_id:
        raise PermissionDenied
    delivery = lock_delivery_for_check_in(order)
    if DeliveryHandoff.objects.filter(delivery=delivery, checked_in_at__isnull=False).exists():
        raise HandoffConflict("The shop has already checked in.")

    code = "".join(choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    now = timezone.now()
    handoff, _ = DeliveryHandoff.objects.update_or_create(
        delivery=delivery,
        defaults={
            "code_digest": code_digest(order, code), "issued_by": membership.user,
            "issued_at": now, "expires_at": now + CODE_LIFETIME,
        },
    )
    return handoff, code


@transaction.atomic
@sensitive_variables("code")
def check_in(order, membership, code):
    if membership.business_id != order.buyer_id:
        raise PermissionDenied
    delivery = lock_delivery_for_check_in(order)
    handoff = DeliveryHandoff.objects.filter(delivery=delivery).first()
    now = timezone.now()
    if handoff is None:
        raise HandoffConflict("Ask the supplier for a fresh delivery code.")
    if handoff.checked_in_at is not None:
        raise HandoffConflict("This delivery check-in is already recorded.")
    if handoff.expires_at <= now:
        raise HandoffConflict("Ask the supplier for a fresh delivery code.")
    if not compare_digest(handoff.code_digest, code_digest(order, code)):
        raise HandoffConflict("Use the latest code from the supplier for this order.")

    handoff.checked_in_at = now
    handoff.checked_in_by = membership.user
    handoff.save(update_fields=["checked_in_at", "checked_in_by"])
