from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from wifaq.demo_checkout import CheckoutStatus, PaymentMethod


class DemoWallet(models.Model):
    business = models.OneToOneField("accounts.Business", on_delete=models.PROTECT)
    available_minor = models.PositiveBigIntegerField(default=0)
    verified_at = models.DateTimeField(auto_now_add=True)


class DemoTopUp(models.Model):
    Status = CheckoutStatus
    Method = PaymentMethod

    wallet = models.ForeignKey(DemoWallet, on_delete=models.PROTECT)
    request_key = models.UUIDField()
    amount_minor = models.PositiveBigIntegerField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    method = models.CharField(max_length=9, choices=Method.choices, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PAID)
    gateway_ready_at = models.DateTimeField(null=True, blank=True)
    gateway_approved = models.BooleanField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["wallet", "request_key"], name="demo_topup_wallet_key"),
            models.CheckConstraint(
                condition=Q(gateway_ready_at__isnull=True, gateway_approved__isnull=True)
                | Q(method__in=["card", "fatourati"], gateway_ready_at__isnull=False, gateway_approved__isnull=False),
                name="demo_topup_gateway_outcome",
            ),
            models.CheckConstraint(
                condition=Q(status="paid") | Q(status__in=["pending", "declined"], confirmed_at__isnull=True),
                name="demo_topup_confirmed_only_when_paid",
            ),
        ]

    @property
    def reference(self):
        return f"TOP-{self.pk:08d}"

    @property
    def demo_fatourati_code(self):
        return f"DEMO-{self.request_key.hex[-8:].upper()}"

    @property
    def activity_at(self):
        if self.status == self.Status.PENDING:
            return self.created_at
        return self.confirmed_at or self.decided_at


class DemoPayment(models.Model):
    order = models.OneToOneField("orders.Order", on_delete=models.PROTECT, related_name="demo_payment")
    reserved_minor = models.PositiveBigIntegerField()
    settled_minor = models.PositiveBigIntegerField(null=True)
    settled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(settled_minor__lte=F("reserved_minor")), name="demo_payment_within_reserve",
            ),
        ]

    @property
    def reference(self):
        return f"SIM-{self.pk:08d}"

    @property
    def returned_minor(self):
        return self.reserved_minor - self.settled_minor


class DemoPayout(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Payout pending"
        DEPOSITED = "deposited", "Deposited in simulation"
        FAILED = "failed", "Payout failed"

    payment = models.ForeignKey(DemoPayment, on_delete=models.PROTECT, related_name="payouts")
    request_key = models.UUIDField()
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.PENDING)
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pk"]
        constraints = [
            models.UniqueConstraint(fields=["payment", "request_key"], name="demo_payout_payment_key"),
            models.UniqueConstraint(fields=["payment"], condition=Q(status__in=["pending", "deposited"]),
                                    name="demo_payout_one_active_per_payment"),
            models.CheckConstraint(
                condition=Q(status="pending", decided_at__isnull=True)
                | Q(status__in=["deposited", "failed"], decided_at__isnull=False),
                name="demo_payout_decision_time",
            ),
        ]

    @property
    def reference(self):
        return f"OUT-{self.pk:08d}"
