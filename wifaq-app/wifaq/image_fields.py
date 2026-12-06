from io import BytesIO

from django import forms
from PIL import Image, ImageOps


class ResizedImageField(forms.FileField):
    def __init__(self, *, image_size, image_format, label):
        super().__init__(
            label=label, required=False, help_text="Use a JPG, PNG, or WebP up to 4 MB.",
            widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
        )
        self.image_size = image_size
        self.image_format = image_format

    def clean(self, data, initial=None):
        upload = super().clean(data, initial)
        if upload is None:
            return None
        if upload.size > 4 * 1024 * 1024:
            raise forms.ValidationError("Choose an image up to 4 MB.")
        try:
            with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as image:
                if image.width * image.height > 16_000_000 or getattr(image, "is_animated", False):
                    raise forms.ValidationError("Choose a still image up to 16 megapixels.")
                mode = "RGBA" if self.image_format == "WEBP" else "RGB"
                picture = ImageOps.exif_transpose(image).convert(mode)
                picture.thumbnail(self.image_size)
                picture.info.clear()
                output = BytesIO()
                picture.save(output, format=self.image_format, quality=85)
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("Choose a valid JPG, PNG, or WebP image.") from error
        return output.getvalue()
