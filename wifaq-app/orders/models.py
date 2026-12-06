import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from accounts.models import Business
from marketplace.models import Listing


class Order(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Awaiting supplier"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField(editable=False)
    buyer = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="purchases")
    supplier = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="sales")
    listing = models.ForeignKey(Listing, on_delete=models.PROTECT)
    item_name = models.CharField(max_length=120)
    unit = models.CharField(max_length=35)
    unit_price_minor = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["buyer", "request_key"], name="order_buyer_request_key"),
            models.CheckConstraint(condition=~Q(buyer=F("supplier")), name="order_distinct_businesses"),
            models.CheckConstraint(condition=Q(quantity__gte=1, quantity__lte=10000), name="order_valid_quantity"),
            models.CheckConstraint(condition=Q(unit_price_minor__gt=0), name="order_positive_price"),
        ]

    @property
    def total_minor(self):
        return self.quantity * self.unit_price_minor

    @property
    def reference(self):
        return f"WF-{self.id.hex[:8].upper()}"


class Delivery(models.Model):
    class Status(models.TextChoices):
        AWAITING = "awaiting", "Awaiting shop count"
        PROPOSED = "proposed", "Awaiting supplier confirmation"
        DISPUTED = "disputed", "Recount requested"
        AGREED = "agreed", "Count agreed"
        RESOLVED = "resolved", "Count set by support"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="delivery")
    accepted_quantity = models.PositiveIntegerField(null=True)
    version = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.AWAITING)

    @property
    def agreed_minor(self):
        return self.accepted_quantity * self.order.unit_price_minor

    @property
    def outstanding(self):
        return self.order.quantity - self.accepted_quantity

    @property
    def count_final(self):
        return self.status in (self.Status.AGREED, self.Status.RESOLVED)

    @property
    def reservation_minor(self):
        if self.status == self.Status.RESOLVED:
            return self.agreed_minor
        return self.order.total_minor


class DeliveryHandoff(models.Model):
    delivery = models.OneToOneField(Delivery, on_delete=models.CASCADE, related_name="handoff")
    code_digest = models.CharField(max_length=64, editable=False)
    issued_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    checked_in_at = models.DateTimeField(null=True, blank=True)
    checked_in_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")


class DeliveryEvent(models.Model):
    class Kind(models.TextChoices):
        REPORTED = "reported", "Shop reported count"
        CONFIRMED = "confirmed", "Supplier confirmed count"
        RECOUNT = "recount", "Supplier requested recount"
        RESOLVED = "resolved", "Support set the count"

    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    version = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["delivery", "version", "kind"], name="delivery_version_event"),
        ]


class DisputeTicket(models.Model):
    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="dispute")
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    opened_side = models.CharField(max_length=8, choices=Business.Kind.choices)
    reason = models.TextField(max_length=1000)
    delivery_version = models.PositiveIntegerField()
    reported_quantity = models.PositiveIntegerField(null=True)
    opened_at = models.DateTimeField(auto_now_add=True)
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="assigned_disputes",
    )

    class Meta:
        ordering = ["-opened_at", "pk"]
        permissions = [("review_dispute", "Can review delivery disputes")]

    @property
    def reference(self):
        return f"DS-{self.order.reference.removeprefix('WF-')}"

    @property
    def status_label(self):
        if not self.is_open:
            return "Resolved"
        return "Under review" if self.reviewer_id else "Awaiting review"

    @property
    def is_open(self):
        return not hasattr(self, "resolution")


class DisputeResolution(models.Model):
    ticket = models.OneToOneField(DisputeTicket, on_delete=models.PROTECT, related_name="resolution")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    accepted_quantity = models.PositiveIntegerField()
    reason = models.TextField(max_length=1000)
    payment = models.OneToOneField("banking.DemoPayment", on_delete=models.PROTECT, null=True, blank=True)
    resolved_at = models.DateTimeField(auto_now_add=True)


class DisputeMessage(models.Model):
    class Sender(models.TextChoices):
        SHOP = Business.Kind.SHOP, "Shop"
        SUPPLIER = Business.Kind.SUPPLIER, "Supplier"
        SUPPORT = "support", "Wifaq support"

    ticket = models.ForeignKey(DisputeTicket, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    sender = models.CharField(max_length=8, choices=Sender.choices)
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]


class DisputeEvidence(models.Model):
    ticket = models.ForeignKey(DisputeTicket, on_delete=models.CASCADE, related_name="evidence")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    side = models.CharField(max_length=8, choices=Business.Kind.choices)
    extension = models.CharField(max_length=4)
    content = models.BinaryField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ticket", "side"], name="one_dispute_video_per_side"),
        ]

    @property
    def filename(self):
        label = "packing-and-sealing" if self.side == Business.Kind.SUPPLIER else "opening-and-count"
        return f"{label}.{self.extension}"
