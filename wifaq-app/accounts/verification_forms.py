from django import forms
from django.conf import settings

from .models import BusinessVerification, VerificationDocumentRequest


class VerificationApplicationForm(forms.Form):
    legal_name = forms.CharField(max_length=120, help_text="Use the name on the business record.")
    registration_number = forms.CharField(max_length=48)
    registration_court = forms.CharField(max_length=80, label="Registration court")
    ice = forms.RegexField(
        r"^[0-9]{15}$", max_length=15, required=False, label="ICE (optional)",
        error_messages={"invalid": "Enter the 15 digits of the business ICE."},
        widget=forms.TextInput(attrs={"inputmode": "numeric"}),
    )

    def __init__(self, *args, route, **kwargs):
        super().__init__(*args, **kwargs)
        if route == BusinessVerification.Route.RC:
            self.fields["registration_number"].label = "Trade register number (RC)"
        else:
            del self.fields["registration_court"]
            del self.fields["ice"]
            if route == BusinessVerification.Route.RNAE:
                self.fields["registration_number"].label = "Auto-entrepreneur registration number (RNAE)"
            else:
                del self.fields["registration_number"]


class VerificationReviewForm(forms.Form):
    decision = forms.ChoiceField()
    registration_reference = forms.CharField(max_length=100, required=False)
    authority_reference = forms.CharField(max_length=100, required=False, label="Authority check reference")
    cih_offer_confirmed = forms.BooleanField(required=False, label="CIH confirmed eligibility for the membership discount")
    note = forms.CharField(
        max_length=300, required=False, label="Message to the business",
        help_text="Leave out personal identifiers and confidential details.",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, case, **kwargs):
        super().__init__(*args, **kwargs)
        status = BusinessVerification.Status
        self.fields["decision"].choices = (
            [(status.REVOKED, "Withdraw verification")] if case.status == status.VERIFIED else [
                ("", "Choose an outcome"), (status.VERIFIED, "Confirm business and authority"),
                (status.CHANGES, "Request changes"),
            ]
        )
        if case.route == BusinessVerification.Route.CIH:
            self.fields["registration_reference"].label = "CIH business confirmation reference"
            self.fields["authority_reference"].label = "CIH authority confirmation reference"
        else:
            del self.fields["cih_offer_confirmed"]
        if case.status == status.VERIFIED:
            del self.fields["registration_reference"]
            del self.fields["authority_reference"]
            self.fields.pop("cih_offer_confirmed", None)
            self.fields["note"].required = True

    def clean(self):
        data = super().clean()
        if data.get("decision") == BusinessVerification.Status.VERIFIED:
            for field in ("registration_reference", "authority_reference"):
                if not data.get(field) and field not in self.errors:
                    self.add_error(field, "Enter the reference from the independent check.")
        elif data.get("decision") == BusinessVerification.Status.CHANGES and not data.get("note"):
            self.add_error("note", "Tell the business what needs to change.")
        data.setdefault("cih_offer_confirmed", False)
        return data


class VerificationDocumentRequestForm(forms.Form):
    kind = forms.ChoiceField(label="Proof needed", choices=[("", "Choose a document"), *VerificationDocumentRequest.Kind.choices])
    note = forms.CharField(
        required=False, max_length=300, label="Instructions (optional)",
        help_text="Specify the missing detail, such as the applicant’s authority to approve payments.",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class VerificationDocumentUploadForm(forms.Form):
    document = forms.FileField(
        label="Supporting document", widget=forms.ClearableFileInput(attrs={"accept": ".pdf,application/pdf"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_mb = 4 if settings.ON_VERCEL else 5
        self.fields["document"].help_text = f"Fictional PDF, up to {self.max_mb} MB."

    def clean_document(self):
        upload = self.cleaned_data["document"]
        if upload.size > self.max_mb * 1024 * 1024:
            raise forms.ValidationError(f"Choose a PDF of {self.max_mb} MB or less.")
        content = upload.read()
        if not (upload.name.lower().endswith(".pdf") and content.startswith(b"%PDF-")
                and content.rstrip().endswith(b"%%EOF")):
            raise forms.ValidationError("Choose a PDF document.")
        return content
