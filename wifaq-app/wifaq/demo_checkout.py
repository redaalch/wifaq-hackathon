from datetime import timedelta
from math import ceil

from django.db import models
from django.utils import timezone


class PaymentMethod(models.TextChoices):
    CARD = "card", "Bank card"
    FATOURATI = "fatourati", "Fatourati code"


class CheckoutStatus(models.TextChoices):
    PENDING = "pending", "Awaiting payment"
    PAID = "paid", "Payment confirmed"
    DECLINED = "declined", "Payment declined"


def awaiting_submission(payment):
    return type(payment).objects.filter(
        pk=payment.pk, status=CheckoutStatus.PENDING, gateway_ready_at__isnull=True,
    )


def select_method(payment, method):
    awaiting_submission(payment).update(method=method)


def submit_result(payment, method, *, approved):
    awaiting_submission(payment).filter(method=method).update(
        gateway_approved=approved, gateway_ready_at=timezone.now() + timedelta(seconds=2),
    )


def processing_delay_ms(payment):
    if payment.gateway_ready_at:
        return max(0, ceil((payment.gateway_ready_at - timezone.now()).total_seconds() * 1000)) + 100
    return None
