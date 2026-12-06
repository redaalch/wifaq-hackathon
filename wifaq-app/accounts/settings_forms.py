from django import forms
from django.contrib.auth import get_user_model

from wifaq.image_fields import ResizedImageField

from .models import Business


class SettingsDetailsForm(forms.ModelForm):
    remove_image = forms.BooleanField(required=False, label="Remove the uploaded image")

    def __init__(self, *args, has_image=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not has_image:
            del self.fields["remove_image"]

    def clean(self):
        data = super().clean()
        if data.get("image") is not None and data.get("remove_image"):
            self.add_error("remove_image", "Choose either a new image or removal.")
        return data


class ProfileSettingsForm(SettingsDetailsForm):
    image = ResizedImageField(image_size=(384, 384), image_format="WEBP", label="Profile photo")
    field_order = ["first_name", "last_name", "image", "remove_image"]

    class Meta:
        model = get_user_model()
        fields = ("first_name", "last_name")
        widgets = {
            "first_name": forms.TextInput(attrs={"autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "family-name"}),
        }


class BusinessSettingsForm(SettingsDetailsForm):
    image = ResizedImageField(image_size=(512, 512), image_format="WEBP", label="Business logo")
    field_order = ["name", "city", "image", "remove_image"]

    class Meta:
        model = Business
        fields = ("name", "city")
        labels = {"name": "Business display name"}
        widgets = {
            "name": forms.TextInput(attrs={"autocomplete": "organization"}),
            "city": forms.TextInput(attrs={"autocomplete": "address-level2"}),
        }
