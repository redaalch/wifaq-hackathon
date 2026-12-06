from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Business, Membership
from banking.models import DemoPayment, DemoWallet
from marketplace.models import Listing

from .models import Delivery, DeliveryEvent, DisputeEvidence, DisputeResolution, DisputeTicket, Order


class DisputeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.shop = Business.objects.create(name="Corner Shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.supplier = Business.objects.create(name="Atlas Dairy", city="Azrou", kind=Business.Kind.SUPPLIER)
        cls.other = Business.objects.create(name="Another Shop", city="Azrou", kind=Business.Kind.SHOP)
        users = get_user_model().objects
        cls.buyer = users.create_user("buyer")
        cls.seller = users.create_user("seller")
        cls.receiver = users.create_user("receiver")
        cls.outsider = users.create_user("outsider")
        cls.reviewer = users.create_user("reviewer", is_staff=True)
        cls.another_reviewer = users.create_user("another-reviewer", is_staff=True)
        permission = Permission.objects.get(content_type__app_label="orders", codename="review_dispute")
        cls.reviewer.user_permissions.add(permission)
        cls.another_reviewer.user_permissions.add(permission)
        for user, business, role in (
            (cls.buyer, cls.shop, Membership.Role.OWNER),
            (cls.seller, cls.supplier, Membership.Role.OWNER),
            (cls.receiver, cls.shop, Membership.Role.RECEIVER),
            (cls.outsider, cls.other, Membership.Role.OWNER),
        ):
            Membership.objects.create(user=user, business=business, role=role)
        listing = Listing.objects.create(supplier=cls.supplier, name="Milk", unit="carton", unit_price_minor=6000)
        cls.order = Order.objects.create(
            request_key=uuid4(), buyer=cls.shop, supplier=cls.supplier, listing=listing,
            quantity=10, item_name="Milk", unit="carton", unit_price_minor=6000, status=Order.Status.ACCEPTED,
        )
        Delivery.objects.create(order=cls.order, accepted_quantity=8, version=1, status=Delivery.Status.AGREED)

    def order_url(self, name, *args):
        return reverse(name, args=[self.order.pk, *args])

    def open_ticket(self, opener=None):
        self.client.force_login(opener or self.buyer)
        target = self.order_url("order-dispute")
        self.assertRedirects(self.client.post(target, {"reason": "Two cartons were missing."}), target)
        return DisputeTicket.objects.get(order=self.order)

    def upload(self, data=b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp41"):
        return self.client.post(self.order_url("dispute-upload"), {
            "video": SimpleUploadedFile("sample.mp4", data, content_type="video/mp4"),
        })

    def test_both_businesses_share_one_ticket_and_see_each_others_updates(self):
        ticket = self.open_ticket(self.seller)
        self.assertEqual(ticket.opened_side, Business.Kind.SUPPLIER)
        self.assertEqual((ticket.reported_quantity, ticket.delivery_version), (8, 1))
        target = self.order_url("order-dispute")
        self.client.force_login(self.receiver)
        self.assertRedirects(self.client.post(target, {"reason": "Second ticket attempt."}), target)
        self.assertEqual(DisputeTicket.objects.count(), 1)
        self.assertContains(self.client.get(target), ticket.reason)
        self.assertRedirects(self.client.post(self.order_url("dispute-reply"), {"message": "Seal was intact."}), target)
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(target), "Seal was intact.")

    def test_only_submitting_business_and_assigned_reviewer_can_download(self):
        ticket = self.open_ticket()
        self.assertEqual(self.upload(b"<svg onload='alert(1)'></svg>").status_code, 400)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(DisputeEvidence.objects.count(), 1)
        shop_video = self.order_url("dispute-video", "shop")
        response = self.client.get(shop_video)
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.client.force_login(self.seller)
        self.assertEqual(self.client.get(shop_video).status_code, 404)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(DisputeEvidence.objects.count(), 2)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(shop_video).status_code, 404)
        self.assertEqual(self.upload().status_code, 404)
        self.assertEqual(self.client.get(self.order_url("order-dispute")).status_code, 404)
        self.assertEqual(self.client.post(self.order_url("dispute-reply"), {"message": "Text"}).status_code, 404)

        support_video = reverse("support-dispute-video", args=[ticket.pk, "shop"])
        claim = reverse("support-claim-dispute", args=[ticket.pk])
        self.assertEqual(self.client.post(claim).status_code, 403)
        self.client.force_login(self.reviewer)
        self.assertEqual(self.client.get(support_video).status_code, 404)
        self.assertEqual(self.client.post(claim).status_code, 302)
        self.assertEqual(self.client.get(support_video).status_code, 200)
        self.client.force_login(self.another_reviewer)
        self.assertEqual(self.client.get(support_video).status_code, 404)
        self.assertEqual(self.client.post(claim).status_code, 404)

    def test_support_reply_is_shared_and_cannot_unpause_payment(self):
        DemoWallet.objects.create(business=self.shop)
        DemoWallet.objects.create(business=self.supplier)
        payment = DemoPayment.objects.create(order=self.order, reserved_minor=60000)
        ticket = self.open_ticket()
        self.client.force_login(self.reviewer)
        self.client.post(reverse("support-claim-dispute", args=[ticket.pk]))
        self.assertEqual(self.client.post(reverse("support-dispute", args=[ticket.pk]), {
            "message": "Please check the invoice and share the revised count.",
        }).status_code, 302)
        for user in (self.buyer, self.seller):
            self.client.force_login(user)
            self.assertContains(self.client.get(self.order_url("order-dispute")), "Please check the invoice")
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.order_url("order")), "Payment is paused")
        self.assertNotContains(self.client.get(self.order_url("order")), "Approve 480.00 DH")
        self.assertEqual(self.client.post(self.order_url("payment-approve"), {"version": 1}).status_code, 409)
        payment.refresh_from_db()
        self.assertIsNone(payment.settled_minor)
        self.assertEqual(DemoWallet.objects.get(business=self.supplier).available_minor, 0)

    def test_a_settled_order_cannot_be_disputed_in_this_flow(self):
        DemoPayment.objects.create(order=self.order, reserved_minor=60000, settled_minor=48000)
        self.client.force_login(self.buyer)
        target = self.order_url("order-dispute")
        self.assertNotContains(self.client.get(self.order_url("order")), "Report a discrepancy")
        self.assertEqual(self.client.get(target).status_code, 404)
        self.assertEqual(self.client.post(target, {"reason": "Late report"}).status_code, 409)
        self.assertFalse(DisputeTicket.objects.exists())

    def test_open_ticket_blocks_a_new_reserve_and_marking_cases_requires_csrf(self):
        DemoWallet.objects.create(business=self.shop, available_minor=60000)
        ticket = self.open_ticket()
        self.assertEqual(self.client.post(self.order_url("payment-reserve")).status_code, 409)
        self.assertFalse(DemoPayment.objects.exists())
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.reviewer)
        self.assertEqual(csrf_client.post(reverse("support-claim-dispute", args=[ticket.pk])).status_code, 403)
        csrf_client.force_login(self.buyer)
        self.assertEqual(csrf_client.post(self.order_url("dispute-upload")).status_code, 403)

    def claim_as_reviewer(self, ticket):
        self.client.force_login(self.reviewer)
        support_url = reverse("support-dispute", args=[ticket.pk])
        self.assertRedirects(self.client.post(reverse("support-claim-dispute", args=[ticket.pk])), support_url)
        return reverse("support-resolve-dispute", args=[ticket.pk]), support_url

    def test_review_and_confirm_split_the_reservation_once(self):
        buyer_wallet = DemoWallet.objects.create(business=self.shop)
        supplier_wallet = DemoWallet.objects.create(business=self.supplier)
        payment = DemoPayment.objects.create(order=self.order, reserved_minor=60000)
        ticket = self.open_ticket()
        decision_url, support_url = self.claim_as_reviewer(ticket)
        decision = {"quantity": 8, "reason": "The evidence supports eight cartons."}

        preview = self.client.post(decision_url, {**decision, "action": "review"})
        self.assertContains(preview, "Confirm support decision")
        self.assertContains(preview, "480.00 DH")
        self.assertContains(preview, "120.00 DH")
        payment.refresh_from_db()
        self.assertIsNone(payment.settled_minor)
        self.assertFalse(DisputeResolution.objects.exists())
        edit = self.client.post(decision_url, {**decision, "action": "edit"})
        self.assertContains(edit, "Review decision")
        self.assertContains(edit, decision["reason"])

        for _ in range(2):
            self.assertRedirects(self.client.post(decision_url, {**decision, "action": "confirm"}), support_url)
        self.assertContains(
            self.client.post(decision_url, {**decision, "quantity": 10, "action": "confirm"}),
            "This ticket already has a decision.", status_code=409,
        )
        payment.refresh_from_db()
        buyer_wallet.refresh_from_db()
        supplier_wallet.refresh_from_db()
        self.assertEqual((payment.settled_minor, payment.returned_minor), (48000, 12000))
        self.assertEqual((buyer_wallet.available_minor, supplier_wallet.available_minor), (12000, 48000))
        resolution = DisputeResolution.objects.get(ticket=ticket)
        self.assertEqual((resolution.reviewer_id, resolution.payment_id), (self.reviewer.pk, payment.pk))
        event = DeliveryEvent.objects.get(delivery__order=self.order, kind=DeliveryEvent.Kind.RESOLVED)
        self.assertEqual((event.quantity, event.version), (8, 2))

        for user in (self.buyer, self.seller):
            self.client.force_login(user)
            resolved_ticket = self.client.get(self.order_url("order-dispute"))
            self.assertContains(resolved_ticket, decision["reason"])
            self.assertContains(resolved_ticket, payment.reference)
            self.assertNotContains(resolved_ticket, "Send message")
            order = self.client.get(self.order_url("order"))
            self.assertContains(order, "Support accepted 8 of 10.")
            self.assertNotContains(order, "Payment is paused")
            self.assertContains(self.client.get(reverse("billing")), payment.reference)
        self.client.force_login(self.buyer)
        self.client.post(self.order_url("dispute-reply"), {"message": "Late reply."})
        self.upload()
        self.assertFalse(ticket.messages.exists())
        self.assertFalse(ticket.evidence.exists())

    def test_zero_accepted_returns_the_full_reservation_without_supplier_wallet(self):
        wallet = DemoWallet.objects.create(business=self.shop)
        payment = DemoPayment.objects.create(order=self.order, reserved_minor=60000)
        decision_url, support_url = self.claim_as_reviewer(self.open_ticket())
        self.assertRedirects(self.client.post(decision_url, {
            "quantity": 0, "reason": "The delivery was rejected in full.", "action": "confirm",
        }), support_url)
        wallet.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual((payment.settled_minor, wallet.available_minor), (0, 60000))
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.order_url("order")), "no payment due")
        self.assertContains(self.client.get(self.order_url("order")), payment.reference)

    def test_case_without_reserve_closes_and_owner_can_later_pay_accepted_amount(self):
        DemoWallet.objects.create(business=self.shop, available_minor=48000)
        DemoWallet.objects.create(business=self.supplier)
        ticket = self.open_ticket()
        decision_url, support_url = self.claim_as_reviewer(ticket)
        self.assertRedirects(self.client.post(decision_url, {
            "quantity": 8, "reason": "Eight were delivered. The order had no reservation.", "action": "confirm",
        }), support_url)
        self.assertIsNone(DisputeResolution.objects.get(ticket=ticket).payment_id)
        self.assertFalse(DemoPayment.objects.exists())
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.order_url("order")), "Reserve 480.00 DH")
        self.assertRedirects(self.client.post(self.order_url("payment-reserve")), self.order_url("order"))
        self.assertRedirects(self.client.post(self.order_url("payment-approve"), {"version": 2}), self.order_url("order"))
        payment = DemoPayment.objects.get(order=self.order)
        self.assertEqual((payment.reserved_minor, payment.settled_minor, payment.returned_minor), (48000, 48000, 0))

    def test_missing_supplier_wallet_keeps_funds_reserved_until_decision_can_complete(self):
        buyer_wallet = DemoWallet.objects.create(business=self.shop)
        payment = DemoPayment.objects.create(order=self.order, reserved_minor=60000)
        ticket = self.open_ticket()
        decision_url, support_url = self.claim_as_reviewer(ticket)
        decision = {"quantity": 10, "reason": "All ten items were delivered.", "action": "confirm"}
        self.assertContains(self.client.post(decision_url, decision), "supplier needs", status_code=409)
        payment.refresh_from_db()
        buyer_wallet.refresh_from_db()
        self.assertIsNone(payment.settled_minor)
        self.assertEqual(buyer_wallet.available_minor, 0)
        self.assertFalse(DisputeResolution.objects.filter(ticket=ticket).exists())
        self.assertFalse(DeliveryEvent.objects.filter(delivery__order=self.order).exists())
        supplier_wallet = DemoWallet.objects.create(business=self.supplier)
        self.assertRedirects(self.client.post(decision_url, decision), support_url)
        supplier_wallet.refresh_from_db()
        self.assertEqual(supplier_wallet.available_minor, 60000)

    def test_only_assigned_independent_reviewer_can_confirm_a_valid_count(self):
        Delivery.objects.filter(order=self.order).update(status=Delivery.Status.PROPOSED)
        ticket = self.open_ticket()
        decision_url, _ = self.claim_as_reviewer(ticket)
        decision = {"quantity": 8, "reason": "Eight were delivered.", "action": "confirm"}
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.reviewer)
        self.assertEqual(csrf_client.post(decision_url, decision).status_code, 403)
        self.assertEqual(self.client.get(decision_url).status_code, 405)
        self.assertEqual(self.client.post(decision_url, {**decision, "quantity": 11}).status_code, 400)
        self.assertEqual(self.client.post(decision_url, {**decision, "reason": " "}).status_code, 400)
        self.client.force_login(self.another_reviewer)
        self.assertEqual(self.client.post(decision_url, decision).status_code, 404)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(decision_url, decision).status_code, 403)
        self.assertEqual(self.client.post(self.order_url("delivery-report"), {"quantity": 10, "version": 1}).status_code, 409)
        self.client.force_login(self.seller)
        self.assertEqual(self.client.post(self.order_url("delivery-response"), {"decision": "agreed", "version": 1}).status_code, 409)
        Membership.objects.create(user=self.reviewer, business=self.shop, role=Membership.Role.OWNER)
        self.client.force_login(self.reviewer)
        self.assertEqual(self.client.post(decision_url, decision).status_code, 404)
        self.assertFalse(DisputeResolution.objects.exists())
