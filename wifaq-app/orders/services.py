from django.db import transaction
from django.db.models import F, Q

from accounts.models import Business
from marketplace.models import Listing

from .models import Delivery, DeliveryEvent, DisputeTicket, Order


class OrderConflict(Exception):
    pass


def orders_for_business(business):
    return (
        Order.objects.filter(Q(buyer=business) | Q(supplier=business))
        .select_related("buyer", "supplier", "delivery")
    )


def lock_accepted_order(order):
    # An update takes a write lock on SQLite and locks this order on databases with row locking.
    return Order.objects.filter(pk=order.pk, status=Order.Status.ACCEPTED).update(status=F("status"))


def create_order(*, buyer, listing_id, quantity, request_key):
    if buyer.kind != Business.Kind.SHOP:
        raise OrderConflict("This listing is unavailable for this business.")
    order = Order.objects.filter(buyer=buyer, request_key=request_key).first()
    if order is None:
        listing = Listing.objects.select_related("supplier").get(
            pk=listing_id, active=True, supplier__kind=Business.Kind.SUPPLIER,
        )
        order, _ = Order.objects.get_or_create(
            buyer=buyer,
            request_key=request_key,
            defaults={
                "supplier": listing.supplier, "listing": listing, "quantity": quantity,
                "item_name": listing.name, "unit": listing.unit, "unit_price_minor": listing.unit_price_minor,
            },
        )
    if order.listing_id != listing_id or order.quantity != quantity:
        raise OrderConflict("This request was already sent with different order details.")
    return order


@transaction.atomic
def decide_order(*, order, supplier, decision):
    if decision not in (Order.Status.ACCEPTED, Order.Status.DECLINED):
        raise OrderConflict("Choose accept or decline.")
    updated = Order.objects.filter(pk=order.pk, supplier=supplier, status=Order.Status.REQUESTED).update(
        status=decision,
    )
    if not updated:
        if not Order.objects.filter(pk=order.pk, supplier=supplier, status=decision).exists():
            raise OrderConflict("The order has already been answered.")
        return
    if decision == Order.Status.ACCEPTED:
        Delivery.objects.create(order=order)


@transaction.atomic
def record_count(*, order, membership, quantity, version):
    if not 0 <= quantity <= order.quantity:
        raise OrderConflict("Enter a count within the quantity on the order.")
    lock_delivery_for_count(order)
    updated = Delivery.objects.filter(
        order=order, order__buyer=membership.business, order__status=Order.Status.ACCEPTED, version=version,
        status__in=(Delivery.Status.AWAITING, Delivery.Status.PROPOSED, Delivery.Status.DISPUTED),
    ).update(accepted_quantity=quantity, version=version + 1, status=Delivery.Status.PROPOSED)
    if not updated:
        raise OrderConflict("The delivery has changed. Review the latest count before submitting.")
    DeliveryEvent.objects.create(
        delivery=order.delivery, actor=membership.user, kind=DeliveryEvent.Kind.REPORTED,
        version=version + 1, quantity=quantity,
    )


@transaction.atomic
def decide_count(*, order, membership, decision, version):
    if decision not in (Delivery.Status.AGREED, Delivery.Status.DISPUTED):
        raise OrderConflict("Choose confirm count or request recount.")
    if not membership.is_owner:
        raise OrderConflict("An owner must answer the delivery count.")
    lock_delivery_for_count(order)
    updated = Delivery.objects.filter(
        order=order, order__supplier=membership.business, order__status=Order.Status.ACCEPTED,
        version=version, status=Delivery.Status.PROPOSED,
    ).update(status=decision)
    if not updated:
        if not Delivery.objects.filter(
            order=order, order__supplier=membership.business, version=version, status=decision,
        ).exists():
            raise OrderConflict("The delivery has changed. Review the latest count before responding.")
        return
    delivery = Delivery.objects.get(order=order)
    DeliveryEvent.objects.create(
        delivery=delivery, actor=membership.user,
        kind=(DeliveryEvent.Kind.CONFIRMED if decision == Delivery.Status.AGREED else DeliveryEvent.Kind.RECOUNT),
        version=version, quantity=delivery.accepted_quantity,
    )


def lock_delivery_for_count(order):
    if not lock_accepted_order(order):
        raise OrderConflict("The order is no longer open for a delivery count.")
    if DisputeTicket.objects.filter(order=order).exists():
        raise OrderConflict("Open the dispute ticket for the delivery count.")
