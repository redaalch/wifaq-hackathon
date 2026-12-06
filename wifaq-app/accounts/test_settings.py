from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from .models import Business, Membership


class AccountSettingsTests(TestCase):
    password = "Demo-original-lime-70"

    @classmethod
    def setUpTestData(cls):
        cls.business = Business.objects.create(name="Sample shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.owner = get_user_model().objects.create_user("settings-owner", password=cls.password)
        cls.receiver = get_user_model().objects.create_user("settings-receiver")
        Membership.objects.create(user=cls.owner, business=cls.business)
        Membership.objects.create(user=cls.receiver, business=cls.business, role=Membership.Role.RECEIVER)

    def test_owner_updates_logo_and_receiver_manages_only_their_profile(self):
        settings_url = reverse("account-settings")
        avatar_url = reverse("account-image", args=["avatar"])
        logo_url = reverse("account-image", args=["logo"])
        self.assertRedirects(self.client.get(settings_url), f"{reverse('login')}?next={settings_url}")
        picture = BytesIO()
        Image.new("RGBA", (900, 450), (50, 75, 90, 60)).save(picture, "PNG")
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post(settings_url, {
            "section": "business", "business-name": "Corner Shop", "business-city": "Azrou",
            "business-image": SimpleUploadedFile("logo.png", picture.getvalue()),
        }), f"{settings_url}?saved=business#business-settings")
        self.business.refresh_from_db()
        self.assertEqual((self.business.name, self.business.city), ("Corner Shop", "Azrou"))
        response = self.client.get(logo_url)
        self.assertEqual(response.headers["Content-Type"], "image/webp")
        with Image.open(BytesIO(response.content)) as logo:
            self.assertEqual((logo.size, logo.mode), ((512, 256), "RGBA"))

        self.client.force_login(self.receiver)
        self.assertEqual(self.client.post(settings_url, {"section": "business"}).status_code, 403)
        self.assertContains(self.client.get(settings_url), "Your profile")
        self.assertNotContains(self.client.get(settings_url), "Save business details")
        fields = {"section": "profile", "profile-first_name": "Noor", "profile-last_name": "Example"}
        self.assertEqual(self.client.post(settings_url, {
            **fields, "profile-image": SimpleUploadedFile("photo.png", b"invalid"),
        }).status_code, 400)
        self.receiver.refresh_from_db()
        self.assertEqual(self.receiver.first_name, "")
        self.assertRedirects(self.client.post(settings_url, {
            **fields, "profile-image": SimpleUploadedFile("photo.png", picture.getvalue()),
        }), f"{settings_url}?saved=profile#profile-settings")
        self.assertEqual(self.client.get(avatar_url).status_code, 200)
        self.receiver.refresh_from_db()
        self.assertEqual(self.receiver.get_full_name(), "Noor Example")
        self.assertRedirects(self.client.post(settings_url, {
            **fields, "profile-remove_image": "on",
        }), f"{settings_url}?saved=profile#profile-settings")
        self.assertEqual(self.client.get(avatar_url).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(avatar_url).status_code, 404)

    def test_password_change_requires_current_password_and_rotates_sessions(self):
        settings_url = reverse("account-settings")
        self.client.force_login(self.owner)
        other_session = Client()
        other_session.force_login(self.owner)
        self.assertContains(self.client.get(settings_url), 'name="username" autocomplete="username" value="settings-owner" hidden')
        new_password = "Demo-replacement-violet-35"
        fields = {"section": "security", "security-new_password1": new_password, "security-new_password2": new_password}
        self.assertEqual(self.client.post(settings_url, {
            **fields, "security-old_password": "Wrong-password",
        }).status_code, 400)
        self.assertRedirects(self.client.post(settings_url, {
            **fields, "security-old_password": self.password,
        }), f"{settings_url}?saved=security#security-settings")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(new_password))
        self.assertEqual(self.client.get(settings_url).status_code, 200)
        self.assertRedirects(other_session.get(settings_url), f"{reverse('login')}?next={settings_url}")
