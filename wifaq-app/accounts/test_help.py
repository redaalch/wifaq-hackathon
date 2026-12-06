from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Business, HelpQuota, Membership


class HelpAssistantTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("help-owner")
        cls.business = Business.objects.create(name="Demo Shop", kind=Business.Kind.SHOP)
        Membership.objects.create(user=cls.user, business=cls.business, role=Membership.Role.OWNER)

    def ask(self, **data):
        return self.client.post(reverse("help-assistant"), data, HTTP_ACCEPT="application/json")

    @override_settings(GEMINI_API_KEY="")
    def test_signed_in_help_and_builtin_answers_work_without_key(self):
        url = reverse("help-assistant")
        self.assertRedirects(self.client.get(url), f"/login/?next={url}")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("workspace")), "Open Wifaq Help")
        self.assertContains(self.client.get(url), "Wallet top-ups")
        answer = self.ask(question="How do I scan the QR?").json()
        self.assertEqual(answer["source"], "guide")
        self.assertIn("expires after 15 minutes", answer["answer"])
        self.assertContains(self.client.post(url, {"topic": "dispute"}), "Report a discrepancy")
        self.assertFalse(HelpQuota.objects.exists())

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("accounts.help_views.gemini_answer")
    def test_public_home_launcher_uses_the_guide_without_gemini(self, gemini):
        browser = Client(enforce_csrf_checks=True)
        home = browser.get(reverse("home"))
        self.assertContains(home, "Open Wifaq Help")
        self.assertContains(home, 'name="csrfmiddlewaretoken"')
        headers = {"HTTP_X_CSRFTOKEN": browser.cookies["csrftoken"].value}
        response = browser.post(reverse("guest-help"), {"topic": "settlement"}, **headers)
        self.assertEqual(response.json()["source"], "guide")
        self.assertIn("remainder returns to the shop wallet", response.json()["answer"])
        self.assertEqual(browser.post(reverse("guest-help"), {"question": ""}, **headers).status_code, 400)
        gemini.assert_not_called()
        self.assertFalse(HelpQuota.objects.exists())

    @override_settings(GEMINI_API_KEY="test-key")
    @patch("accounts.help_views.gemini_answer", return_value="Open the order and read its receipt.")
    def test_provider_receives_only_question_and_uses_persistent_quota(self, gemini):
        self.client.force_login(self.user)
        self.assertEqual(self.ask(question="Contact person@example.invalid").status_code, 400)
        self.assertEqual(self.ask(question="x" * 501).status_code, 400)
        self.assertEqual(self.ask(topic="dispute").json()["source"], "guide")
        gemini.assert_not_called()
        question = "Where can I read the receipt?"
        response = self.ask(question=question)
        self.assertEqual(response.json()["source"], "gemini")
        self.assertEqual(gemini.call_args.args[0], question)
        self.assertEqual(gemini.call_args.args[1].user_id, self.user.pk)
        self.assertEqual(HelpQuota.objects.get(pk="all").requests, 1)
        HelpQuota.objects.filter(pk=f"user-{self.user.pk}").update(day=timezone.localdate(), requests=12)
        self.assertEqual(self.ask(question=question).json()["source"], "guide")
        self.assertEqual(gemini.call_count, 1)
        self.assertEqual(HelpQuota.objects.get(pk="all").requests, 1)
