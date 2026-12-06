import re
import uuid

from django.conf import settings
from django.db import models

from accounts.models import Business
from wifaq.demo_checkout import CheckoutStatus, PaymentMethod


def dialable_phone(phone):
    number = re.sub(r"[ .()-]", "", phone)
    return number if re.fullmatch(r"\+?[0-9]{6,15}", number) else ""


class Listing(models.Model):
    supplier = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="listings")
    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=35)
    unit_price_minor = models.PositiveIntegerField()
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(unit_price_minor__gt=0), name="listing_positive_price"),
        ]


class ListingPhoto(models.Model):
    listing = models.OneToOneField(Listing, on_delete=models.CASCADE)
    image = models.BinaryField()


class SupplierProfile(models.Model):
    supplier = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="supplier_profile")
    about = models.CharField(max_length=600, blank=True)
    delivery_area = models.CharField(max_length=150, blank=True)
    business_phone = models.CharField(max_length=32, blank=True)
    business_email = models.EmailField(blank=True)
    pickup_address = models.CharField(max_length=200, blank=True)
    photo = models.BinaryField(null=True, blank=True, editable=False)
    demo_key = models.CharField(max_length=20, blank=True, editable=False)

    @property
    def dialable_phone(self):
        return dialable_phone(self.business_phone)


class SupplierRating(models.Model):
    order = models.OneToOneField("orders.Order", on_delete=models.PROTECT, related_name="supplier_rating")
    score = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(score__range=(1, 5)), name="supplier_rating_score_range"),
        ]


class SupplierAccessPayment(models.Model):
    Status = CheckoutStatus
    Method = PaymentMethod

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="supplier_access_payments")
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    amount_minor = models.PositiveIntegerField()
    cih_discount = models.BooleanField(default=False)
    method = models.CharField(max_length=9, choices=Method.choices, blank=True)
    gateway_ready_at = models.DateTimeField(null=True, blank=True)
    gateway_approved = models.BooleanField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    access_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["business"], condition=models.Q(status="pending"), name="one_pending_supplier_access_payment",
            ),
            models.CheckConstraint(condition=models.Q(amount_minor__gt=0), name="supplier_access_payment_positive"),
            models.CheckConstraint(
                condition=(
                    models.Q(gateway_ready_at__isnull=True, gateway_approved__isnull=True)
                    | models.Q(method__in=["card", "fatourati"], gateway_ready_at__isnull=False,
                               gateway_approved__isnull=False)
                ),
                name="supplier_access_gateway_outcome",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="pending", decided_at__isnull=True, access_until__isnull=True)
                    | models.Q(status="declined", decided_at__isnull=False, access_until__isnull=True)
                    | models.Q(status="paid", decided_at__isnull=False, access_until__isnull=False,
                               access_until__gt=models.F("decided_at"))
                ),
                name="supplier_access_payment_outcome",
            ),
        ]

    @property
    def reference(self):
        return f"MEM-{self.id.hex[:12].upper()}"

    @property
    def demo_fatourati_code(self):
        return f"DEMO-{self.id.hex[-8:].upper()}"
