from decimal import Decimal

from django import forms


class TopUpForm(forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput)
    amount = forms.DecimalField(
        min_value=Decimal("0.01"), max_digits=12, decimal_places=2,
        label="Amount (DH)", widget=forms.NumberInput(attrs={"inputmode": "decimal"}),
    )


class ApprovalForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class PayoutRequestForm(forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput)


class PayoutResultForm(forms.Form):
    payout = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
