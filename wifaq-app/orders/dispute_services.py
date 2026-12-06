from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q

from accounts.models import Membership
from banking.models import DemoPayment
from banking.services import lock_wallet, require_verification, settle_reservation

from .models import Delivery, DeliveryEvent, DisputeResolution, DisputeTicket
from .services import OrderConflict, lock_accepted_order


def reviewable_tickets(reviewer):
    businesses = Membership.objects.filter(user=reviewer).values("business_id")
    return DisputeTicket.objects.exclude(Q(order__buyer__in=businesses) | Q(order__supplier__in=businesses))


def lock_open_ticket(ticket):
    return lock_accepted_order(ticket.order) and not DisputeResolution.objects.filter(ticket=ticket).exists()


def resolve_dispute(*, ticket, reviewer, quantity, reason):
    if not settings.DEMO_BANKING or not reviewer.has_perm("orders.review_dispute"):
        raise PermissionDenied

    order = ticket.order
    with transaction.atomic():
        if not lock_accepted_order(order):
            raise OrderConflict("The order is no longer open for a decision.")
        assigned = reviewable_tickets(reviewer).filter(pk=ticket.pk, reviewer=reviewer).select_related("resolution")
        ticket = assigned.first()
        if ticket is None:
            raise PermissionDenied
        if not ticket.is_open:
            resolution = ticket.resolution
            if (resolution.accepted_quantity, resolution.reason) == (quantity, reason):
                return resolution
            raise OrderConflict("This ticket already has a decision.")
        if not 0 <= quantity <= order.quantity:
            raise OrderConflict("Enter a count within the quantity on the order.")

        delivery = Delivery.objects.get(order=order)
        payment = DemoPayment.objects.filter(order=order).first()
        if payment is not None:
            wallet = lock_wallet(order.buyer)
            amount = quantity * order.unit_price_minor
            if amount:
                require_verification(order.buyer)
            settle_reservation(order=order, payment=payment, wallet=wallet, amount=amount)

        delivery.accepted_quantity = quantity
        delivery.status = Delivery.Status.RESOLVED
        delivery.version += 1
        delivery.save(update_fields=["accepted_quantity", "status", "version"])
        DeliveryEvent.objects.create(
            delivery=delivery, actor=reviewer, kind=DeliveryEvent.Kind.RESOLVED,
            version=delivery.version, quantity=quantity,
        )
        return DisputeResolution.objects.create(
            ticket=ticket, reviewer=reviewer, accepted_quantity=quantity, reason=reason, payment=payment,
        )
