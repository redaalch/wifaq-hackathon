from django import forms

from .handoffs import CODE_ALPHABET, CODE_LENGTH


class OrderRequestForm(forms.Form):
    request_key = forms.UUIDField(widget=forms.HiddenInput)
    quantity = forms.IntegerField(min_value=1, max_value=10000)


class OrderResponseForm(forms.Form):
    decision = forms.ChoiceField(choices=[("accepted", "Accept"), ("declined", "Decline")])


class DeliveryCountForm(forms.Form):
    version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)

    def __init__(self, *args, ordered_quantity, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity"] = forms.IntegerField(
            min_value=0, max_value=ordered_quantity, label="Accepted quantity",
        )


class DeliveryResponseForm(forms.Form):
    version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)
    decision = forms.ChoiceField(choices=[("agreed", "Confirm count"), ("disputed", "Request recount")])


class DeliveryHandoffForm(forms.Form):
    code = forms.CharField(
        label="Delivery code", max_length=20,
        widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters", "spellcheck": "false"}),
    )

    def clean_code(self):
        code = self.cleaned_data["code"].replace("-", "").replace(" ", "").upper()
        if len(code) != CODE_LENGTH or any(character not in CODE_ALPHABET for character in code):
            raise forms.ValidationError("Enter the 12 characters shown on the supplier’s delivery code.")
        return code
