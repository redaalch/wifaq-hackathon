from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from banking.models import DemoPayment, DemoWallet
from marketplace.models import Listing
from orders.models import Delivery, Order

from .models import Business, BusinessVerification, Membership


@override_settings(REQUIRE_BUSINESS_VERIFICATION=True)
class BusinessVerificationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user("verification-shop")
        cls.supplier_owner = users.create_user("verification-supplier")
        cls.receiver = users.create_user("verification-receiver")
        cls.reviewer = users.create_user("verification-reviewer")
        permission = Permission.objects.get(content_type__app_label="accounts", codename="review_business_verification")
        cls.reviewer.user_permissions.add(permission)
        cls.shop = Business.objects.create(name="Sample shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.supplier = Business.objects.create(name="Sample dairy", city="Azrou", kind=Business.Kind.SUPPLIER)
        Membership.objects.create(user=cls.owner, business=cls.shop)
        Membership.objects.create(user=cls.receiver, business=cls.shop, role=Membership.Role.RECEIVER)
        Membership.objects.create(user=cls.supplier_owner, business=cls.supplier)

    def apply(self, user, route="rc", **fields):
        self.client.force_login(user)
        url = f"{reverse('business-verification')}?route={route}"
        return self.client.post(url, {"legal_name": "Fictional business", **fields})

    def review(self, case, **fields):
        self.client.force_login(self.reviewer)
        return self.client.post(reverse("review-verification", args=[case.pk]), fields)

    def approve(self, case, **fields):
        return self.review(case, decision="verified", registration_reference="DEMO-REGISTRY-1",
                           authority_reference="DEMO-AUTHORITY-1", **fields)

    def test_registration_fields_follow_selected_route_and_owner_cannot_set_outcome(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("business-verification"), {"route": "cih"})
        self.assertContains(response, 'action="?route=cih"')
        self.assertNotContains(response, 'name="registration_number"')
        self.assertEqual(self.apply(self.owner, registration_number="FIC-1").status_code, 400)
        self.assertEqual(self.apply(
            self.owner, registration_number="FIC-1", registration_court="Ifrane", ice="123",
        ).status_code, 400)
        self.assertRedirects(self.apply(
            self.owner, route="rnae", registration_number="FIC-RNAE-1",
            status="verified", cih_offer_confirmed=True,
        ), reverse("business-verification"))
        case = self.shop.verification_cases.get()
        self.assertEqual(case.status, BusinessVerification.Status.PENDING)
        self.assertEqual(case.registration_court, "")
        self.assertFalse(case.cih_offer_confirmed)
        self.assertRedirects(self.apply(self.owner, route="cih"), reverse("business-verification"))
        self.assertEqual(self.shop.verification_cases.count(), 1)

    def test_case_is_private_and_only_an_independent_reviewer_can_decide(self):
        self.assertRedirects(self.apply(self.owner, route="cih"), reverse("business-verification"))
        case = self.shop.verification_cases.get()
        review_url = reverse("review-verification", args=[case.pk])
        self.assertEqual(self.client.get(review_url).status_code, 403)
        self.client.force_login(self.supplier_owner)
        self.assertNotContains(self.client.get(reverse("business-verification")), case.reference)
        self.client.force_login(self.receiver)
        self.assertEqual(self.client.get(reverse("business-verification")).status_code, 403)
        permission = Permission.objects.get(content_type__app_label="accounts", codename="review_business_verification")
        self.receiver.user_permissions.add(permission)
        self.client.force_login(self.receiver)
        self.assertEqual(self.client.get(review_url).status_code, 404)
        self.assertEqual(self.review(case, decision="verified", registration_reference="DEMO-REGISTRY").status_code, 400)
        case.refresh_from_db()
        self.assertEqual(case.status, BusinessVerification.Status.PENDING)

    def test_owner_can_withdraw_a_pending_cih_request_and_submit_registry_details(self):
        self.assertRedirects(self.apply(self.owner, route="cih"), reverse("business-verification"))
        case = self.shop.verification_cases.get()
        withdraw = reverse("withdraw-verification", args=[case.pk])
        self.client.force_login(self.supplier_owner)
        self.assertEqual(self.client.post(withdraw).status_code, 404)
        self.client.force_login(self.owner)
        self.assertRedirects(self.client.post(withdraw), reverse("business-verification"))
        case.refresh_from_db()
        self.assertEqual(case.status, BusinessVerification.Status.CANCELED)
        self.assertRedirects(self.apply(
            self.owner, registration_number="FIC-2", registration_court="Ifrane",
        ), reverse("business-verification"))
        self.assertEqual(self.shop.verification_cases.count(), 2)

    def test_requested_document_stays_private_and_approval_needs_two_checks(self):
        self.apply(self.owner, registration_number="FIC-RC-1", registration_court="Ifrane")
        case = self.shop.verification_cases.get()
        url = reverse("request-verification-document", args=[case.pk])
        self.assertEqual(self.client.post(url, {"supporting-kind": "registration"}).status_code, 403)

        self.client.force_login(self.reviewer)
        self.assertRedirects(self.client.post(url, {"supporting-kind": "registration"}),
                             reverse("review-verification", args=[case.pk]))
        self.assertEqual(self.client.post(url, {"supporting-kind": "authority"}).status_code, 409)
        document = case.document_requests.get()
        upload = reverse("upload-verification-document", args=[document.pk])
        download = reverse("download-verification-document", args=[document.pk])
        self.assertEqual(self.client.get(download).status_code, 404)

        self.client.force_login(self.supplier_owner)
        self.assertEqual(self.client.post(upload).status_code, 404)
        self.client.force_login(self.receiver)
        self.assertEqual(self.client.post(upload).status_code, 403)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("business-verification")), "RC extract or registration certificate")
        bad_file = SimpleUploadedFile("sample.pdf", b"This is a text file.")
        self.assertContains(self.client.post(upload, {"document": bad_file}), "Choose a PDF document.", status_code=400)
        pdf = b"%PDF-1.4\n% fictional document\n%%EOF\n"
        self.assertRedirects(self.client.post(upload, {"document": SimpleUploadedFile("sample.pdf", pdf)}),
                             reverse("business-verification"))
        self.assertEqual(self.client.post(upload).status_code, 404)
        self.assertEqual(self.client.get(download).status_code, 403)
        case.refresh_from_db()
        self.assertEqual(case.status, BusinessVerification.Status.PENDING)

        self.client.force_login(self.reviewer)
        response = self.client.get(download)
        self.assertEqual(response.content, pdf)
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.review(case, decision="verified", registration_reference="DEMO-REGISTRY").status_code, 400)
        self.assertEqual(self.approve(case).status_code, 302)

    def test_cih_uses_partner_confirmation_and_rnae_can_request_a_certificate(self):
        self.apply(self.owner, route="cih")
        self.apply(self.supplier_owner, route="rnae", registration_number="FIC-RNAE-2")
        cih = self.shop.verification_cases.get()
        rnae = self.supplier.verification_cases.get()
        self.client.force_login(self.reviewer)
        data = {"supporting-kind": "registration"}
        self.assertEqual(self.client.post(reverse("request-verification-document", args=[cih.pk]), data).status_code, 404)
        self.assertRedirects(self.client.post(reverse("request-verification-document", args=[rnae.pk]), data),
                             reverse("review-verification", args=[rnae.pk]))
        document = rnae.document_requests.get()
        self.assertEqual(document.label, "Auto-entrepreneur registration certificate")
        self.client.force_login(self.supplier_owner)
        self.assertRedirects(self.client.post(reverse("withdraw-verification", args=[rnae.pk])),
                             reverse("business-verification"))
        self.assertEqual(self.client.post(reverse("upload-verification-document", args=[document.pk])).status_code, 404)

    def test_changes_and_revocation_are_recorded_and_lock_the_demo_wallet(self):
        self.assertRedirects(self.apply(self.owner, route="cih"), reverse("business-verification"))
        first = self.shop.verification_cases.get()
        self.assertEqual(self.review(first, decision="changes", note="Confirm the registered legal name.").status_code, 302)
        self.assertRedirects(self.apply(self.owner, route="cih"), reverse("business-verification"))
        case = self.shop.verification_cases.first()
        self.assertNotEqual(first.pk, case.pk)
        self.assertRedirects(self.client.post(reverse("banking-verify")), reverse("business-verification"))
        self.assertFalse(DemoWallet.objects.exists())
        self.assertEqual(self.approve(case, cih_offer_confirmed="on").status_code, 302)
        self.client.force_login(self.owner)
        verification = self.client.get(reverse("business-verification"))
        self.assertContains(verification, "126.65 DH")
        self.assertRedirects(self.client.post(reverse("banking-verify")), reverse("banking"))
        self.assertTrue(DemoWallet.objects.filter(business=self.shop).exists())
        self.assertEqual(self.review(case, decision="revoked", note="The authority record expired.").status_code, 302)
        case.refresh_from_db()
        self.assertEqual(case.reviewed_by, self.reviewer)
        self.assertEqual(case.revoked_by, self.reviewer)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("banking"), {"amount": "1", "request_key": uuid4()}).status_code, 403)
        self.assertNotContains(self.client.get(reverse("business-verification")), "126.65 DH")

    def test_reserving_and_settling_require_current_authority(self):
        DemoWallet.objects.create(business=self.shop, available_minor=60000)
        DemoWallet.objects.create(business=self.supplier)
        listing = Listing.objects.create(supplier=self.supplier, name="Milk", unit="carton", unit_price_minor=6000)
        order = Order.objects.create(
            request_key=uuid4(), buyer=self.shop, supplier=self.supplier, listing=listing, quantity=10,
            item_name="Milk", unit="carton", unit_price_minor=6000, status=Order.Status.ACCEPTED,
        )
        Delivery.objects.create(order=order, status=Delivery.Status.AGREED, version=1, accepted_quantity=8)
        reserve = reverse("payment-reserve", args=[order.pk])
        approve = reverse("payment-approve", args=[order.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reserve).status_code, 409)
        self.assertFalse(DemoPayment.objects.exists())
        self.apply(self.owner, registration_number="FIC-1", registration_court="Ifrane")
        self.approve(self.shop.verification_cases.get())
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reserve).status_code, 302)
        self.assertEqual(self.client.post(approve, {"version": 1}).status_code, 409)
        self.apply(self.supplier_owner, route="rnae", registration_number="FIC-RNAE-2")
        self.approve(self.supplier.verification_cases.get())
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(approve, {"version": 1}).status_code, 302)
        self.assertEqual(DemoPayment.objects.get(order=order).settled_minor, 48000)
