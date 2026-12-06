from hashlib import sha256

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import BaseUserCreationForm, PasswordResetForm
from django.contrib.auth.hashers import make_password
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.views.decorators.debug import sensitive_variables

from .models import Business, Membership


class SignInForm(forms.Form):
    identifier = forms.CharField(
        label="Email address or username", max_length=254,
        widget=forms.TextInput(attrs={"autocomplete": "username", "autocapitalize": "none", "spellcheck": "false"}),
    )
    password = forms.CharField(strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def __init__(self, request=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user_cache = None

    @sensitive_variables("password")
    def clean(self):
        data = super().clean()
        identifier, password = data.get("identifier"), data.get("password")
        if identifier and password:
            accounts = get_user_model().objects.filter(
                Q(email__iexact=identifier.lower()) | Q(username=identifier),
            )
            usernames = list(accounts.values_list("username", flat=True)[:2])
            if len(usernames) == 1:
                self.user_cache = authenticate(self.request, username=usernames[0], password=password)
            else:
                # Keep a password hash check for unknown or ambiguous addresses.
                make_password(password)
            if self.user_cache is None:
                raise forms.ValidationError(
                    "Check your email address or username and password, then try again.", code="invalid_login",
                )
        return data

    def get_user(self):
        return self.user_cache


class AccountPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        if get_user_model().objects.filter(email__iexact=email).count() == 1:
            return super().get_users(email)
        return ()


class SignupForm(BaseUserCreationForm):
    duplicate_email = "An account already uses this email address."
    business_name = forms.CharField(max_length=120)
    city = forms.CharField(max_length=80)
    kind = forms.ChoiceField(
        choices=Business.Kind.choices, initial=Business.Kind.SHOP, label="Business type",
        widget=forms.RadioSelect,
    )
    email = forms.EmailField(
        label="Email address", max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )

    class Meta(BaseUserCreationForm.Meta):
        fields = ("email",)

    field_order = ["business_name", "kind", "city", "email", "password1", "password2"]

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if get_user_model().objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            raise forms.ValidationError(self.duplicate_email)
        return email

    def create_account(self):
        user = self.save(commit=False)
        # Reuse the existing unique username column to serialize sign-ups for the same address.
        user.username = "wifaq-" + sha256(user.email.encode()).hexdigest()
        try:
            with transaction.atomic():
                user.save()
                business = Business.objects.create(
                    name=self.cleaned_data["business_name"],
                    city=self.cleaned_data["city"],
                    kind=self.cleaned_data["kind"],
                )
                Membership.objects.create(user=user, business=business)
        except IntegrityError:
            if not get_user_model().objects.filter(username=user.username, email__iexact=user.email).exists():
                raise
            self.add_error("email", self.duplicate_email)
            return None
        return user
