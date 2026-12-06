from decimal import Decimal

from django import forms
from django.db import transaction

from wifaq.image_fields import ResizedImageField

from .models import Listing, ListingPhoto, dialable_phone


class ListingForm(forms.ModelForm):
    unit_price = forms.DecimalField(label="Unit price in DH", min_value=Decimal("0.01"), max_digits=9, decimal_places=2)
    photo = ResizedImageField(image_size=(960, 720), image_format="JPEG", label="Product photo (optional)")

    class Meta:
        model = Listing
        fields = ["name", "unit", "unit_price", "photo"]
        labels = {"name": "Product name", "unit": "Unit"}
        help_texts = {"unit": "For example, carton, box, or kilogram."}

    @transaction.atomic
    def create_listing(self, supplier):
        listing = self.save(commit=False)
        listing.supplier = supplier
        listing.unit_price_minor = int(self.cleaned_data["unit_price"] * 100)
        listing.save()
        if self.cleaned_data["photo"] is not None:
            ListingPhoto.objects.create(listing=listing, image=self.cleaned_data["photo"])
        return listing


class SupplierProfileForm(forms.Form):
    profile_fields = ("about", "delivery_area", "business_phone", "business_email", "pickup_address")
    about = forms.CharField(max_length=600, required=False, widget=forms.Textarea(attrs={"rows": 4}))
    delivery_area = forms.CharField(max_length=150, required=False, help_text="List the towns or areas you serve.")
    business_phone = forms.CharField(
        max_length=32, required=False, label="Business phone",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"}),
    )
    business_email = forms.EmailField(
        max_length=254, required=False, label="Business email", widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    pickup_address = forms.CharField(
        max_length=200, required=False, label="Business or pickup address",
        widget=forms.Textarea(attrs={"rows": 2, "autocomplete": "street-address"}),
    )
    photo = ResizedImageField(image_size=(960, 720), image_format="JPEG", label="Business photo")
    remove_photo = forms.BooleanField(label="Remove the uploaded photo", required=False)

    def __init__(self, *args, profile=None, has_photo=False, **kwargs):
        if profile is not None:
            kwargs["initial"] = {field: getattr(profile, field) for field in self.profile_fields}
        super().__init__(*args, **kwargs)
        self.profile = profile
        if not has_photo:
            del self.fields["remove_photo"]

    def clean_business_phone(self):
        phone = self.cleaned_data["business_phone"]
        if self.profile and self.profile.demo_key and phone == self.profile.business_phone:
            return phone
        if phone and not dialable_phone(phone):
            raise forms.ValidationError("Enter a phone number with 6 to 15 digits.")
        return phone

    def clean(self):
        data = super().clean()
        if data.get("photo") is not None and data.get("remove_photo"):
            self.add_error("remove_photo", "Choose either a new photo or removal.")
        return data


class SupplierRatingForm(forms.Form):
    score = forms.TypedChoiceField(
        label="Rating", coerce=int,
        choices=[("", "Choose a rating")] + [(score, f"{score} out of 5") for score in range(5, 0, -1)],
    )
    comment = forms.CharField(
        required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 4}),
        help_text="Describe the order or delivery. Leave out contact details, prices, and order references.",
    )


class SupplierFilterForm(forms.Form):
    city = forms.ChoiceField(label="Based in", required=False)
    min_rating = forms.ChoiceField(
        label="Minimum order rating", required=False,
        choices=[("", "Any rating"), ("4", "4.0 or higher"), ("4.5", "4.5 or higher"), ("5", "5.0")],
        help_text="Uses reviews from settled orders.",
    )
    sort = forms.ChoiceField(
        label="Sort by", required=False,
        choices=[("", "Name (A–Z)"), ("rating", "Highest order rating"), ("reviews", "Most order reviews")],
    )
    verified = forms.BooleanField(label="Verified businesses only", required=False)

    def __init__(self, *args, cities, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["city"].choices = [("", "All cities"), *((city, city) for city in cities)]


class ProductFilterForm(forms.Form):
    supplier = forms.TypedChoiceField(required=False, coerce=int, empty_value=None)
    city = forms.ChoiceField(label="Supplier city", required=False)
    unit = forms.ChoiceField(label="Selling unit", required=False)
    sort = forms.ChoiceField(
        label="Sort by", required=False,
        choices=[("", "Name (A–Z)"), ("price_asc", "Lowest unit price"), ("price_desc", "Highest unit price")],
    )
    min_price = forms.DecimalField(
        label="Min. unit price (DH)", min_value=0, max_digits=9, decimal_places=2, required=False,
    )
    max_price = forms.DecimalField(
        label="Max. unit price (DH)", min_value=0, max_digits=9, decimal_places=2, required=False,
    )

    def __init__(self, *args, listings, show_supplier_filters, **kwargs):
        super().__init__(*args, **kwargs)
        units = listings.exclude(unit="").order_by("unit").values_list("unit", flat=True).distinct()
        self.fields["unit"].choices = [("", "All units"), *((unit, unit) for unit in units)]
        if show_supplier_filters:
            suppliers = listings.order_by("supplier__name", "supplier_id").values_list("supplier_id", "supplier__name").distinct()
            cities = listings.exclude(supplier__city="").order_by("supplier__city").values_list("supplier__city", flat=True).distinct()
            self.fields["supplier"].choices = [("", "All suppliers"), *suppliers]
            self.fields["city"].choices = [("", "All cities"), *((city, city) for city in cities)]
        else:
            del self.fields["supplier"]
            del self.fields["city"]

    def clean(self):
        data = super().clean()
        minimum, maximum = data.get("min_price"), data.get("max_price")
        if minimum is not None and maximum is not None and maximum < minimum:
            self.add_error("max_price", "Enter a maximum price at or above the minimum.")
            data.pop("min_price", None)
        return data
