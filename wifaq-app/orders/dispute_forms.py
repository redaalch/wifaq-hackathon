from django import forms
from django.conf import settings


class DisputeForm(forms.Form):
    reason = forms.CharField(
        label="What happened?", max_length=1000, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Name the items in question and say what you sent or received.",
    )


class DisputeMessageForm(forms.Form):
    message = forms.CharField(
        label="Message", max_length=1000, widget=forms.Textarea(attrs={"rows": 3}),
    )


class DisputeResolutionForm(forms.Form):
    reason = forms.CharField(
        label="Reason for the decision", max_length=1000, widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Explain the decision and the evidence you used. Both businesses can read this.",
    )

    def __init__(self, *args, ordered_quantity, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity"] = forms.IntegerField(
            label="Quantity accepted", min_value=0, max_value=ordered_quantity,
            help_text="Enter 0 if no items should be paid for.",
        )
        self.order_fields(["quantity", "reason"])


class DisputeVideoForm(forms.Form):
    video = forms.FileField(
        label="Video",
        widget=forms.ClearableFileInput(attrs={"accept": ".mp4,.mov,.webm"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.max_mb = 4 if settings.ON_VERCEL else 20
        self.fields["video"].help_text = f"MP4, MOV, or WebM, up to {self.max_mb} MB. Use staged footage for this demo."

    def clean_video(self):
        upload = self.cleaned_data["video"]
        extension = upload.name.rsplit(".", 1)[-1].lower()
        if upload.size > self.max_mb * 1024 * 1024:
            raise forms.ValidationError(f"Choose a video of {self.max_mb} MB or less.")
        header = upload.read(128)
        upload.seek(0)
        brand = header[8:12] if header[4:8] == b"ftyp" else b""
        mp4_brands = {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash"}
        if extension == "mp4" and brand in mp4_brands:
            return upload, extension
        if extension == "mov" and brand == b"qt  ":
            return upload, extension
        if extension == "webm" and header.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in header:
            return upload, extension
        raise forms.ValidationError("Choose an MP4, MOV, or WebM video.")
