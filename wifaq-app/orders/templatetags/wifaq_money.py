from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def dh_amount(centimes):
    return f"{Decimal(centimes).scaleb(-2):,.2f}"


@register.filter
def dh(centimes):
    return f"{dh_amount(centimes)} DH"
