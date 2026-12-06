import uuid
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Business, Membership
from marketplace.models import Listing, SupplierAccessPayment

from .models import Delivery, DeliveryEvent, DeliveryHandoff, Order


@override_settings(DEBUG=True)
class SharedOrderTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.shop = Business.objects.create(name="Ifrane Corner Shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.supplier = Business.objects.create(name="Atlas Dairy Supply", city="Azrou", kind=Business.Kind.SUPPLIER)
        cls.other = Business.objects.create(name="Other Shop", city="Ifrane", kind=Business.Kind.SHOP)
        for username, business, role in (
            ("owner", cls.shop, Membership.Role.OWNER),
            ("seller", cls.supplier, Membership.Role.OWNER),
            ("other", cls.other, Membership.Role.OWNER),
            ("receiver", cls.shop, Membership.Role.RECEIVER),
        ):
            Membership.objects.create(user=user_model.objects.create_user(username), business=business, role=role)
        cls.listing = Listing.objects.create(supplier=cls.supplier, name="Milk", unit="carton", unit_price_minor=6000)
        now = timezone.now()
        SupplierAccessPayment.objects.create(
            business=cls.shop, amount_minor=14900, status=SupplierAccessPayment.Status.PAID,
            decided_at=now, access_until=now + timedelta(days=30),
        )

    def as_user(self, name):
        self.client.force_login(get_user_model().objects.get(username=name))

    def place_order(self):
        self.as_user("owner")
        request_data = {"request_key": str(uuid.uuid4()), "quantity": 10}
        request_path = reverse("request-order", args=[self.listing.pk])
        result = self.client.post(request_path, request_data)
        self.assertEqual(result.status_code, 302)
        order = Order.objects.get()
        duplicate = self.client.post(request_path, request_data)
        self.assertRedirects(duplicate, result.url, fetch_redirect_response=False)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(self.client.post(request_path, {**request_data, "quantity": 9}).status_code, 409)
        return order

    def accept_order(self, order):
        self.as_user("seller")
        path = reverse("order-response", args=[order.pk])
        for _ in range(2):
            self.assertEqual(self.client.post(path, {"decision": "accepted"}).status_code, 302)
        self.assertEqual(Delivery.objects.filter(order=order).count(), 1)

    def test_two_businesses_can_agree_on_partial_delivery(self):
        order = self.place_order()
        Listing.objects.filter(pk=self.listing.pk).update(unit_price_minor=7000)
        self.accept_order(order)
        report = reverse("delivery-report", args=[order.pk])
        response = reverse("delivery-response", args=[order.pk])
        detail = reverse("order", args=[order.pk])

        self.as_user("receiver")
        self.assertEqual(self.client.post(report, {"quantity": 11, "version": 0}).status_code, 400)
        self.assertEqual(self.client.post(report, {"quantity": 10, "version": 0}).status_code, 302)
        self.assertEqual(self.client.post(report, {"quantity": 8, "version": 1}).status_code, 302)

        self.as_user("seller")
        self.assertEqual(self.client.post(response, {"decision": "agreed", "version": 1}).status_code, 409)
        self.assertEqual(self.client.post(response, {"decision": "agreed", "version": 2}).status_code, 302)
        self.assertContains(self.client.get(detail), "480.00 DH")
        self.assertContains(self.client.get(detail), "Count agreed")
        order.refresh_from_db()
        self.assertEqual(order.delivery.outstanding, 2)
        self.assertEqual(order.delivery.agreed_minor, 48000)

        self.as_user("owner")
        self.assertContains(self.client.get(detail), "480.00 DH")
        self.assertEqual(self.client.post(report, {"quantity": 9, "version": 2}).status_code, 409)

    def test_supplier_qr_records_one_shop_check_in_before_the_count(self):
        order = self.place_order()
        issue = reverse("delivery-qr", args=[order.pk])
        scan = reverse("delivery-check-in", args=[order.pk])
        detail = reverse("order", args=[order.pk])
        self.as_user("seller")
        self.assertEqual(self.client.post(issue).status_code, 409)

        self.accept_order(order)
        self.assertEqual(self.client.get(issue).status_code, 405)
        self.assertContains(self.client.get(detail), "Generate delivery QR")
        generated = self.client.post(issue)
        self.assertContains(generated, "data:image/png;base64,")
        self.assertIn("no-store", generated.headers["Cache-Control"])
        code = generated.context["display_code"]
        handoff = DeliveryHandoff.objects.get(delivery__order=order)
        self.assertNotEqual(handoff.code_digest, code.replace("-", ""))
        self.assertEqual(handoff.issued_by.username, "seller")

        self.as_user("receiver")
        self.assertContains(self.client.get(scan), "Delivery check-in")
        self.assertRedirects(self.client.post(scan, {"code": code.lower()}), detail + "#delivery-quantity")
        handoff.refresh_from_db()
        self.assertEqual(handoff.checked_in_by.username, "receiver")
        checked_in_at = handoff.checked_in_at
        self.assertIsNotNone(checked_in_at)
        delivery = Delivery.objects.get(order=order)
        self.assertEqual((delivery.status, delivery.version, delivery.accepted_quantity), (Delivery.Status.AWAITING, 0, None))
        self.assertRedirects(self.client.post(scan, {"code": code}), detail)
        handoff.refresh_from_db()
        self.assertEqual(handoff.checked_in_at, checked_in_at)

        self.as_user("seller")
        self.assertContains(self.client.get(detail), "Shop checked in")
        self.assertEqual(self.client.post(issue).status_code, 409)

    def test_handoff_replacement_and_expiry_preserve_order_access(self):
        order = self.place_order()
        self.accept_order(order)
        issue = reverse("delivery-qr", args=[order.pk])
        scan = reverse("delivery-check-in", args=[order.pk])
        original = self.client.post(issue).context["display_code"]
        replacement = self.client.post(issue).context["display_code"]
        self.assertNotEqual(original, replacement)
        self.assertEqual(self.client.get(scan).status_code, 403)

        self.as_user("other")
        self.assertEqual(self.client.get(scan).status_code, 404)
        self.assertEqual(self.client.post(issue).status_code, 404)
        self.as_user("owner")
        self.assertEqual(self.client.post(issue).status_code, 403)
        self.assertContains(self.client.post(scan, {"code": original}), "Use the latest code", status_code=409)
        handoff = DeliveryHandoff.objects.get(delivery__order=order)
        handoff.expires_at = timezone.now() - timedelta(seconds=1)
        handoff.save(update_fields=["expires_at"])
        self.assertContains(self.client.post(scan, {"code": replacement}), "Ask the supplier for a fresh", status_code=409)
        handoff.refresh_from_db()
        self.assertIsNone(handoff.checked_in_at)

    def test_only_the_right_participant_can_read_or_change_the_order(self):
        order = self.place_order()
        detail = reverse("order", args=[order.pk])
        answer = reverse("order-response", args=[order.pk])
        report = reverse("delivery-report", args=[order.pk])
        respond = reverse("delivery-response", args=[order.pk])
        self.assertEqual(self.client.post(answer, {"decision": "accepted"}).status_code, 403)
        self.as_user("other")
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.post(answer, {"decision": "accepted"}).status_code, 404)
        self.assertEqual(self.client.post(report, {"version": 0, "quantity": 8}).status_code, 404)
        self.as_user("receiver")
        self.assertEqual(self.client.post(reverse("request-order", args=[self.listing.pk]),
                                         {"request_key": uuid.uuid4(), "quantity": 10}).status_code, 403)
        self.assertEqual(self.client.post(respond, {"version": 1, "decision": "agreed"}).status_code, 403)
        self.as_user("seller")
        self.assertEqual(self.client.post(report, {"version": 0, "quantity": 8}).status_code, 403)

    def test_recount_requires_a_new_version_and_confirmation(self):
        order = self.place_order()
        self.accept_order(order)
        report = reverse("delivery-report", args=[order.pk])
        respond = reverse("delivery-response", args=[order.pk])
        self.as_user("owner")
        self.client.post(report, {"version": 0, "quantity": 10})
        self.as_user("seller")
        self.assertEqual(self.client.post(respond, {"version": 1, "decision": "disputed"}).status_code, 302)
        self.assertEqual(Delivery.objects.get(order=order).status, Delivery.Status.DISPUTED)
        self.as_user("owner")
        self.assertEqual(self.client.post(report, {"version": 1, "quantity": 8}).status_code, 302)
        self.as_user("seller")
        self.assertEqual(self.client.post(respond, {"version": 2, "decision": "agreed"}).status_code, 302)
        self.assertEqual(Delivery.objects.get(order=order).agreed_minor, 48000)
        self.assertEqual(self.client.post(respond, {"version": 2, "decision": "agreed"}).status_code, 302)
        entries = list(DeliveryEvent.objects.filter(delivery__order=order).values_list(
            "version", "kind", "quantity", "actor__username",
        ))
        self.assertEqual(entries, [
            (1, "reported", 10, "owner"), (1, "recount", 10, "seller"),
            (2, "reported", 8, "owner"), (2, "confirmed", 8, "seller"),
        ])
        response = self.client.get(reverse("order", args=[order.pk]))
        self.assertContains(response, "Delivery history")
        self.assertContains(response, "Supplier requested recount")
        self.assertContains(response, "480.00 DH")

    def test_order_retry_works_after_listing_is_inactive(self):
        order = self.place_order()
        Listing.objects.filter(pk=self.listing.pk).update(active=False)
        url = reverse("request-order", args=[self.listing.pk])
        retry = self.client.post(url, {"request_key": order.request_key, "quantity": order.quantity})
        self.assertRedirects(retry, reverse("order", args=[order.pk]), fetch_redirect_response=False)
        self.assertEqual(self.client.post(url, {"request_key": order.request_key, "quantity": 9}).status_code, 409)
        self.assertEqual(self.client.post(url, {"request_key": uuid.uuid4(), "quantity": 10}).status_code, 404)
        self.assertEqual(Order.objects.count(), 1)

    def test_participant_responses_are_not_cacheable(self):
        order = self.place_order()
        for url in [reverse("order", args=[order.pk]), reverse("workspace"), reverse("directory")]:
            cache_control = self.client.get(url).headers["Cache-Control"]
            self.assertIn("no-store", cache_control)
            self.assertIn("private", cache_control)

    def test_authenticated_state_changes_require_csrf(self):
        browser = Client(enforce_csrf_checks=True)
        browser.force_login(get_user_model().objects.get(username="owner"))
        response = browser.post(reverse("request-order", args=[self.listing.pk]),
                                {"request_key": uuid.uuid4(), "quantity": 10})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Order.objects.exists())
