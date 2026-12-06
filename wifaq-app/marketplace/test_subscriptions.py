from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Business, BusinessVerification, Membership
from banking.models import DemoWallet
from orders.models import Order

from .models import Listing, SupplierAccessPayment


@override_settings(DEBUG=True)
class SupplierMembershipTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.shop = Business.objects.create(name="Test shop", kind=Business.Kind.SHOP, city="Ifrane")
        cls.other_shop = Business.objects.create(name="Other shop", kind=Business.Kind.SHOP, city="Ifrane")
        cls.supplier = Business.objects.create(name="Test supplier", kind=Business.Kind.SUPPLIER, city="Azrou")
        users = get_user_model().objects
        cls.owner = users.create_user("membership-owner")
        cls.receiver = users.create_user("membership-receiver")
        cls.outsider = users.create_user("membership-outsider")
        cls.seller = users.create_user("membership-seller")
        for user, business, role in (
            (cls.owner, cls.shop, Membership.Role.OWNER),
            (cls.receiver, cls.shop, Membership.Role.RECEIVER),
            (cls.outsider, cls.other_shop, Membership.Role.OWNER),
            (cls.seller, cls.supplier, Membership.Role.OWNER),
        ):
            Membership.objects.create(user=user, business=business, role=role)
        cls.listing = Listing.objects.create(supplier=cls.supplier, name="Milk", unit="carton", unit_price_minor=6000)

    def test_supplier_catalog_and_direct_routes_require_a_paid_membership(self):
        self.client.force_login(self.owner)
        membership_url = reverse("supplier-membership")
        home = self.client.get(reverse("workspace"))
        self.assertContains(home, "Activate membership", count=1)
        self.assertContains(home, f'href="{membership_url}"', count=1)
        self.assertNotContains(home, 'id="workspace-search"')
        self.assertNotContains(home, reverse("listing", args=[self.listing.pk]))
        for url in (
            reverse("directory") + "?view=suppliers",
            reverse("listing", args=[self.listing.pk]),
            reverse("supplier-profile", args=[self.supplier.pk]),
            reverse("supplier-reviews", args=[self.supplier.pk]),
            reverse("supplier-photo", args=[self.supplier.pk]),
        ):
            self.assertRedirects(self.client.get(url), membership_url, fetch_redirect_response=False)
        request_order = reverse("request-order", args=[self.listing.pk])
        self.assertRedirects(self.client.post(
            request_order, {"quantity": 1, "request_key": uuid4()},
        ), membership_url, fetch_redirect_response=False)
        self.assertFalse(Order.objects.exists())
        self.assertNotContains(self.client.get(membership_url), self.supplier.name)
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(reverse("directory")), "My listings")

    def test_decline_retry_and_confirmation_grant_access_once_for_the_whole_shop(self):
        wallet = DemoWallet.objects.create(business=self.shop, available_minor=75000)
        membership_url = reverse("supplier-membership")
        directory = reverse("directory")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(membership_url), "149.00 DH")
        first = self.client.post(membership_url).url
        self.assertEqual(self.client.post(membership_url).url, first)
        self.assertRedirects(self.client.get(directory), membership_url, fetch_redirect_response=False)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(first).status_code, 404)
        first_payment = SupplierAccessPayment.objects.get(business=self.shop, status=SupplierAccessPayment.Status.PENDING)
        first_handoff = reverse("supplier-membership-handoff", args=[first_payment.pk])
        first_gateway = reverse("supplier-membership-gateway", args=[first_payment.pk])
        self.assertEqual(self.client.get(first_gateway).status_code, 404)
        self.client.force_login(self.receiver)
        self.assertEqual(self.client.post(membership_url).status_code, 403)
        self.assertEqual(self.client.post(first_gateway, {"action": "approve", "method": "card"}).status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(first, {"result": "paid"}).status_code, 400)
        self.assertRedirects(self.client.get(first_gateway), first)
        self.assertRedirects(self.client.post(first, {"method": "fatourati"}), first_handoff)
        self.assertContains(self.client.get(first_handoff), "Redirecting to the payment gateway")
        self.assertContains(self.client.get(first_gateway), "Test Fatourati code")
        self.assertEqual(self.client.post(first_gateway, {"action": "approve", "method": "card"}).status_code, 400)
        self.assertRedirects(self.client.post(first_gateway, {"action": "decline", "method": "fatourati"}), first_gateway)
        self.assertContains(self.client.get(first_gateway), "Processing your payment")
        self.assertRedirects(self.client.get(first), first_gateway)
        self.assertRedirects(self.client.post(first_gateway, {"action": "check"}), first_gateway)
        self.assertEqual(SupplierAccessPayment.objects.get(pk=first_payment.pk).status, SupplierAccessPayment.Status.PENDING)
        SupplierAccessPayment.objects.filter(pk=first_payment.pk).update(gateway_ready_at=timezone.now())
        self.assertRedirects(self.client.post(first_gateway, {"action": "approve", "method": "fatourati"}), first_gateway)
        self.assertRedirects(self.client.post(first_gateway, {"action": "check"}), first)
        self.assertContains(self.client.get(first), "Payment declined")
        self.assertRedirects(self.client.get(directory), membership_url, fetch_redirect_response=False)
        second = self.client.post(membership_url).url
        self.assertNotEqual(first, second)
        second_payment = SupplierAccessPayment.objects.get(business=self.shop, status=SupplierAccessPayment.Status.PENDING)
        second_handoff = reverse("supplier-membership-handoff", args=[second_payment.pk])
        second_gateway = reverse("supplier-membership-gateway", args=[second_payment.pk])
        self.assertRedirects(self.client.post(second, {"method": "card"}), second_handoff)
        gateway = self.client.get(second_gateway)
        self.assertContains(gateway, "4242 4242 4242 4242")
        self.assertContains(gateway, "4000 0000 0000 0002")
        self.assertNotContains(gateway, 'name="card_number"')
        started_at = timezone.now()
        with patch("marketplace.subscriptions.timezone.now", return_value=started_at):
            self.assertRedirects(self.client.post(second_gateway, {"action": "approve", "method": "card"}), second_gateway)
        second_payment.refresh_from_db()
        self.assertEqual(second_payment.gateway_ready_at - started_at, timedelta(seconds=2))
        self.assertRedirects(self.client.get(directory), membership_url, fetch_redirect_response=False)
        SupplierAccessPayment.objects.filter(pk=second_payment.pk).update(gateway_ready_at=timezone.now())
        self.assertRedirects(self.client.post(second_gateway, {"action": "check"}), second)
        payment = SupplierAccessPayment.objects.get(status=SupplierAccessPayment.Status.PAID)
        self.assertEqual(payment.access_until - payment.decided_at, timedelta(days=30))
        access_until = payment.access_until
        self.assertRedirects(self.client.post(second_gateway, {"action": "check"}), second)
        self.assertRedirects(self.client.post(membership_url), membership_url, fetch_redirect_response=False)
        payment.refresh_from_db()
        wallet.refresh_from_db()
        self.assertEqual(payment.access_until, access_until)
        self.assertEqual(wallet.available_minor, 75000)
        self.assertEqual(self.client.get(directory).status_code, 200)
        self.client.force_login(self.receiver)
        self.assertContains(self.client.get(directory), "Milk")
        home = self.client.get(reverse("workspace"))
        self.assertContains(home, 'id="workspace-search"')
        self.assertContains(home, reverse("listing", args=[self.listing.pk]))
        self.assertNotContains(home, "Demo wallet")
        self.client.force_login(self.outsider)
        self.assertRedirects(self.client.get(directory), membership_url, fetch_redirect_response=False)

    def test_expired_access_locks_discovery_while_order_history_remains_available(self):
        now = timezone.now()
        SupplierAccessPayment.objects.create(
            business=self.shop, amount_minor=14900, status=SupplierAccessPayment.Status.PAID,
            decided_at=now - timedelta(days=31), access_until=now - timedelta(days=1),
        )
        order = Order.objects.create(
            buyer=self.shop, supplier=self.supplier, listing=self.listing, request_key=uuid4(),
            item_name=self.listing.name, unit=self.listing.unit, unit_price_minor=self.listing.unit_price_minor, quantity=1,
        )
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("order", args=[order.pk])), "Milk")
        self.assertRedirects(self.client.get(reverse("directory")), reverse("supplier-membership"))
        self.assertEqual(self.client.post(reverse("supplier-membership")).status_code, 302)
        self.assertEqual(SupplierAccessPayment.objects.filter(status=SupplierAccessPayment.Status.PENDING).count(), 1)

    def test_cih_discount_is_quoted_and_locked_from_verified_eligibility(self):
        BusinessVerification.objects.create(
            business=self.shop, applicant=self.owner, route=BusinessVerification.Route.CIH,
            legal_name=self.shop.name, registration_reference="DEMO-RC", authority_reference="DEMO-AUTHORITY",
            status=BusinessVerification.Status.VERIFIED, cih_offer_confirmed=True,
        )
        self.client.force_login(self.owner)
        membership_url = reverse("supplier-membership")
        self.assertContains(self.client.get(membership_url), "126.65 DH")
        checkout = self.client.post(membership_url).url
        self.assertContains(self.client.get(checkout), "126.65 DH")
        BusinessVerification.objects.filter(business=self.shop).update(status=BusinessVerification.Status.REVOKED)
        self.assertContains(self.client.get(checkout), "126.65 DH")

    @override_settings(DEBUG=False)
    def test_demo_payment_grants_access_only_in_the_demo_environment(self):
        now = timezone.now()
        SupplierAccessPayment.objects.create(
            business=self.shop, amount_minor=14900, status=SupplierAccessPayment.Status.PAID,
            decided_at=now, access_until=now + timedelta(days=30),
        )
        self.client.force_login(self.owner)
        membership_url = reverse("supplier-membership")
        self.assertRedirects(
            self.client.get(reverse("directory"), secure=True), membership_url, fetch_redirect_response=False,
        )
        self.assertEqual(self.client.post(membership_url, secure=True).status_code, 403)
