import re
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse

from .models import Business, Membership


class EmailAuthenticationTests(TestCase):
    password = "Demo-test-broad-pines-4"

    def test_signup_and_sign_in_by_email(self):
        signup = reverse("signup")
        fields = {
            "business_name": "Sample shop", "kind": "shop", "city": "Ifrane",
            "email": "Shop@example.invalid", "password1": self.password, "password2": self.password,
        }
        self.assertRedirects(self.client.post(signup, fields), reverse("workspace"))
        member = Membership.objects.get()
        self.assertEqual(member.user.email, "shop@example.invalid")
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("login"), {
            "identifier": "SHOP@EXAMPLE.INVALID", "password": self.password,
        }), reverse("workspace"))
        self.client.logout()
        duplicate = self.client.post(signup, {**fields, "email": "SHOP@example.invalid"})
        self.assertContains(duplicate, "An account already uses this email address.")
        self.assertEqual(Membership.objects.count(), 1)

    def test_legacy_username_login_preserves_next(self):
        user = get_user_model().objects.create_user("old-user", password=self.password)
        response = self.client.get(reverse("login"), {"next": "/directory/?q=milk"})
        self.assertContains(response, "Email address or username")
        self.assertNotContains(response, "Sign in with a username")
        self.assertRedirects(self.client.post(reverse("login"), {
            "identifier": user.username, "password": self.password, "next": "/directory/?q=milk",
        }), "/directory/?q=milk", fetch_redirect_response=False)

    def test_account_menu_sign_out_form_submits_with_csrf_protection(self):
        user = get_user_model().objects.create_user("shop-owner")
        business = Business.objects.create(name="Sample shop", city="Ifrane", kind=Business.Kind.SHOP)
        Membership.objects.create(user=user, business=business)
        logout = reverse("logout")
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        workspace = client.get(reverse("workspace")).content.decode()
        forms = re.findall(rf'<form action="{re.escape(logout)}" method="post"[^>]*>(.*?)</form>', workspace, re.DOTALL)
        self.assertEqual(len(forms), 1)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', forms[0])
        self.assertIsNotNone(token)
        self.assertEqual(client.post(logout).status_code, 403)
        response = client.post(logout, {"csrfmiddlewaretoken": token[1]})
        self.assertRedirects(response, reverse("home"))
        self.assertNotIn("_auth_user_id", client.session)

    def test_public_home_and_signed_in_workspace_have_separate_access(self):
        home = reverse("home")
        workspace = reverse("workspace")
        public = self.client.get(home)
        self.assertContains(public, "Pay for what arrives.")
        self.assertContains(public, f'href="{reverse("signup")}">Create account</a>')
        self.assertNotContains(public, "Recent orders")
        self.assertRedirects(self.client.get(workspace), f"{reverse('login')}?next={workspace}")

        user = get_user_model().objects.create_user("home-shop")
        business = Business.objects.create(name="Sample shop", city="Ifrane", kind=Business.Kind.SHOP)
        Membership.objects.create(user=user, business=business)
        self.client.force_login(user)
        self.assertRedirects(self.client.get(home), workspace)
        self.assertContains(self.client.get(workspace), "Recent orders")

    def test_ambiguous_email_does_not_sign_in_as_either_account(self):
        users = get_user_model().objects
        users.create_user("one", email="shop@example.invalid", password=self.password)
        users.create_user("two", email="Shop@example.invalid", password="Different-demo-secret")
        response = self.client.post(reverse("login"), {"identifier": "shop@example.invalid", "password": self.password})
        self.assertContains(response, "Check your email address or username and password, then try again.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_preview_uses_individual_signup_validators(self):
        endpoint = reverse("signup-password-checks")
        self.assertEqual(self.client.get(endpoint).status_code, 405)
        self.assertEqual(Client(enforce_csrf_checks=True).post(endpoint, {"password": "password"}).status_code, 403)
        common = self.client.post(endpoint, {"password": "password"})
        self.assertEqual(common.json(), {"rules": [True, True, False, True]})
        self.assertIn("no-store", common.headers["Cache-Control"])
        similar = self.client.post(endpoint, {
            "email": "broadpines@example.invalid", "password": "broadpines",
        })
        self.assertIs(similar.json()["rules"][0], False)
        numeric = self.client.post(endpoint, {"password": "123"})
        self.assertIs(numeric.json()["rules"][1], False)
        self.assertIs(numeric.json()["rules"][3], False)
        valid = self.client.post(endpoint, {"password": self.password})
        self.assertEqual(valid.json(), {"rules": [True, True, True, True]})
        self.assertFalse(get_user_model().objects.exists())

    def test_password_reset_changes_password_and_link_cannot_be_reused(self):
        email = "recovery@example.invalid"
        user = get_user_model().objects.create_user("recovery-test", email, self.password)
        login = self.client.get(reverse("login"))
        self.assertContains(login, f'href="{reverse("password_reset")}">Reset password')
        self.assertContains(login, f'href="{reverse("signup")}">Create an account')

        request = self.client.post(reverse("password_reset"), {"email": email})
        self.assertRedirects(request, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [email])
        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http"))
        reset_path = urlsplit(link).path
        form = self.client.get(reset_path)
        self.assertEqual(form.status_code, 302)
        self.assertTrue(form.url.endswith("/set-password/"))
        self.assertContains(self.client.get(form.url), "Choose a new password")

        new_password = "Pebble-street Lantern7!"
        saved = self.client.post(form.url, {"new_password1": new_password, "new_password2": new_password})
        self.assertRedirects(saved, reverse("password_reset_complete"))
        user.refresh_from_db()
        self.assertTrue(user.check_password(new_password))
        self.assertFalse(user.check_password(self.password))
        self.assertContains(self.client.get(reset_path), "This reset link has expired or already been used.")

    def test_password_reset_response_is_the_same_for_unknown_and_ambiguous_addresses(self):
        users = get_user_model().objects
        users.create_user("one", email="shop@example.invalid", password=self.password)
        users.create_user("two", email="Shop@example.invalid", password=self.password)
        for email in ("missing@example.invalid", "shop@example.invalid"):
            response = self.client.post(reverse("password_reset"), {"email": email})
            self.assertRedirects(response, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)
