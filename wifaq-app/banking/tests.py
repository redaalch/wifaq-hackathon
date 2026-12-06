from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Business, Membership
from marketplace.models import Listing
from orders.models import Delivery, Order

from .models import DemoPayment, DemoPayout, DemoTopUp, DemoWallet


class DemoBankingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.shop = Business.objects.create(name="Corner Shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.supplier = Business.objects.create(name="Dairy Supply", city="Azrou", kind=Business.Kind.SUPPLIER)
        cls.other = Business.objects.create(name="Other Shop", city="Azrou", kind=Business.Kind.SHOP)
        users = get_user_model().objects
        cls.buyer = users.create_user("buyer")
        cls.seller = users.create_user("seller")
        cls.receiver = users.create_user("receiver")
        cls.outsider = users.create_user("outsider")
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
        Delivery.objects.create(order=cls.order)

    def order_url(self, name):
        return reverse(name, args=[self.order.pk])

    def fund_buyer(self):
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(reverse("banking")), "Verification needed")
        self.assertRedirects(self.client.post(reverse("banking-verify")), reverse("banking"))
        data = {"request_key": uuid4(), "amount": "600.00"}
        response = self.client.post(reverse("banking"), data)
        payment = DemoTopUp.objects.get()
        checkout = reverse("top-up-checkout", args=[payment.pk])
        self.assertRedirects(response, checkout)
        for _ in range(2):
            self.assertRedirects(self.client.post(reverse("banking"), data), checkout)
        self.assertEqual(DemoTopUp.objects.count(), 1)
        self.assertIsNone(payment.confirmed_at)
        self.assertEqual(DemoWallet.objects.get(business=self.shop).available_minor, 0)
        handoff = reverse("top-up-handoff", args=[payment.pk])
        gateway = reverse("top-up-gateway", args=[payment.pk])
        self.assertRedirects(self.client.post(checkout, {"method": "card"}), handoff)
        self.assertContains(self.client.get(handoff), "Redirecting to the payment gateway")
        self.assertContains(self.client.get(gateway), "4242 4242 4242 4242")
        self.assertNotContains(self.client.get(gateway), 'name="card_number"')
        self.assertRedirects(self.client.post(gateway, {"action": "approve", "method": "card"}), gateway)
        self.assertContains(self.client.get(gateway), "Processing your payment")
        self.assertRedirects(self.client.post(gateway, {"action": "check"}), gateway)
        self.assertEqual(DemoWallet.objects.get(business=self.shop).available_minor, 0)
        DemoTopUp.objects.filter(pk=payment.pk).update(gateway_ready_at=timezone.now())
        for _ in range(2):
            self.assertRedirects(self.client.post(gateway, {"action": "check"}), checkout)
        self.assertIsNotNone(DemoTopUp.objects.get().confirmed_at)
        self.assertEqual(DemoWallet.objects.get(business=self.shop).available_minor, 60000)
        self.assertEqual(self.client.post(reverse("banking"), {**data, "amount": "800"}).status_code, 409)

    def agree_count(self, quantity):
        Delivery.objects.filter(order=self.order).update(
            version=1, status=Delivery.Status.AGREED, accepted_quantity=quantity,
        )

    def test_settlement_moves_only_the_agreed_amount_and_retries_keep_one_payment(self):
        self.fund_buyer()
        for _ in range(2):
            self.assertRedirects(self.client.post(self.order_url("payment-reserve")), self.order_url("order"))
        self.assertContains(self.client.get(reverse("banking")), "600.00 DH")
        self.agree_count(8)
        self.assertEqual(self.client.post(self.order_url("payment-approve"), {"version": 1}).status_code, 409)
        self.client.force_login(self.seller)
        self.client.post(reverse("banking-verify"))
        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(self.order_url("order")), "Approve 480.00 DH")
        self.assertEqual(self.client.post(self.order_url("payment-approve"), {"version": 2}).status_code, 409)
        for _ in range(2):
            self.assertRedirects(
                self.client.post(self.order_url("payment-approve"), {"version": 1}), self.order_url("order"),
            )
        payment = DemoPayment.objects.get(order=self.order)
        self.assertEqual((payment.settled_minor, payment.returned_minor), (48000, 12000))
        self.assertIsNotNone(payment.settled_at)
        self.assertEqual(DemoWallet.objects.get(business=self.shop).available_minor, 12000)
        self.assertEqual(DemoWallet.objects.get(business=self.supplier).available_minor, 48000)
        billing = reverse("billing")
        self.assertContains(self.client.get(billing), "−480.00 DH")
        self.assertContains(self.client.get(billing, {"type": "top-ups"}), "+600.00 DH")
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(self.order_url("order")), payment.reference)
        self.assertContains(self.client.get(billing), "+480.00 DH")
        self.client.force_login(self.outsider)
        self.assertNotContains(self.client.get(billing), payment.reference)

    def test_recount_cannot_pay_and_zero_count_releases_without_a_payment(self):
        self.fund_buyer()
        self.client.post(self.order_url("payment-reserve"))
        Delivery.objects.filter(order=self.order).update(
            version=1, status=Delivery.Status.DISPUTED, accepted_quantity=8,
        )
        self.assertEqual(self.client.post(self.order_url("payment-approve"), {"version": 1}).status_code, 409)
        self.assertIsNone(DemoPayment.objects.get(order=self.order).settled_minor)
        self.agree_count(0)
        self.assertRedirects(
            self.client.post(self.order_url("payment-approve"), {"version": 1}), self.order_url("order"),
        )
        self.assertEqual(DemoWallet.objects.get(business=self.shop).available_minor, 60000)
        order_page = self.client.get(self.order_url("order"))
        self.assertContains(order_page, "Returned to shop")
        self.assertNotContains(order_page, "Paid in simulation")

    def test_only_buying_owner_can_reserve_or_approve_and_posts_require_csrf(self):
        for user, status in ((self.receiver, 403), (self.seller, 403), (self.outsider, 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.post(self.order_url("payment-reserve")).status_code, status)
            self.assertEqual(self.client.post(self.order_url("payment-approve"), {"version": 1}).status_code, status)
        self.client.force_login(self.receiver)
        self.assertEqual(self.client.get(reverse("banking")).status_code, 403)
        self.assertEqual(self.client.get(reverse("billing")).status_code, 403)
        self.assertEqual(self.client.post(reverse("banking-verify")).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.buyer)
        self.assertEqual(client.post(reverse("banking-verify")).status_code, 403)
        self.assertEqual(client.post(self.order_url("payment-reserve")).status_code, 403)
        self.assertFalse(DemoPayment.objects.exists())

    def test_declined_fatourati_top_up_never_credits_wallet_and_is_owner_scoped(self):
        wallet = DemoWallet.objects.create(business=self.shop, available_minor=700)
        self.client.force_login(self.buyer)
        self.client.post(reverse("banking"), {"request_key": uuid4(), "amount": "400"})
        payment = DemoTopUp.objects.get()
        checkout = reverse("top-up-checkout", args=[payment.pk])
        gateway = reverse("top-up-gateway", args=[payment.pk])
        self.client.post(checkout, {"method": "fatourati"})
        self.assertContains(self.client.get(gateway), payment.demo_fatourati_code)
        for user, status in ((self.receiver, 403), (self.seller, 403), (self.outsider, 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(checkout).status_code, status)
            self.assertEqual(self.client.post(gateway, {"action": "decline", "method": "fatourati"}).status_code, status)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(gateway, {"action": "approve", "method": "card"}).status_code, 400)
        self.client.post(gateway, {"action": "decline", "method": "fatourati"})
        DemoTopUp.objects.filter(pk=payment.pk).update(gateway_ready_at=timezone.now())
        self.assertRedirects(self.client.post(gateway, {"action": "check"}), checkout)
        self.assertContains(self.client.get(checkout), "Payment declined")
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_minor, 700)
        self.assertIsNone(DemoTopUp.objects.get().confirmed_at)
        billing = self.client.get(reverse("billing"), {"type": "top-ups"})
        self.assertContains(billing, "Payment declined")
        self.assertNotContains(billing, "+400.00 DH")

    def test_supplier_payout_tracks_attempts_and_reconciles_to_order(self):
        wallet = DemoWallet.objects.create(business=self.supplier, available_minor=48000)
        payment = DemoPayment.objects.create(
            order=self.order, reserved_minor=60000, settled_minor=48000, settled_at=timezone.now(),
        )
        page = self.order_url("supplier-payout")
        for user in (self.receiver, self.buyer):
            self.client.force_login(user)
            self.assertEqual(self.client.get(page).status_code, 403)
        other_supplier = Business.objects.create(name="Other Supplier", city="Azrou", kind=Business.Kind.SUPPLIER)
        Membership.objects.filter(user=self.outsider).update(business=other_supplier)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(page).status_code, 404)
        self.assertEqual(self.client.post(page, {"action": "request", "request_key": uuid4()}).status_code, 404)
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(page), payment.reference)
        self.assertContains(self.client.get(page), self.order.reference)
        self.assertContains(self.client.get(self.order_url("order")), "View supplier payout")
        data = {"action": "request", "request_key": uuid4()}
        for _ in range(2):
            self.assertRedirects(self.client.post(page, data), page)
        payout = payment.payouts.get()
        self.assertContains(self.client.get(page), "Payout pending")
        self.assertContains(self.client.get(reverse("banking")), "Pending payouts")
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_minor, 0)
        for _ in range(2):
            self.assertRedirects(self.client.post(page, {"action": "failed", "payout": payout.pk}), page)
        self.assertRedirects(self.client.post(page, data), page)
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_minor, 48000)
        self.assertEqual(payment.payouts.count(), 1)
        self.assertContains(self.client.get(page), "Retry payout")
        self.assertRedirects(self.client.post(page, {**data, "request_key": uuid4()}), page)
        retry = payment.payouts.get(status=DemoPayout.Status.PENDING)
        self.assertNotEqual(retry.reference, payout.reference)
        for _ in range(2):
            self.assertRedirects(self.client.post(page, {"action": "deposited", "payout": retry.pk}), page)
        self.assertEqual(self.client.post(page, {"action": "failed", "payout": retry.pk}).status_code, 409)
        self.assertRedirects(self.client.post(page, {**data, "request_key": uuid4()}), page)
        wallet.refresh_from_db()
        self.assertEqual(wallet.available_minor, 0)
        self.assertEqual(payment.payouts.count(), 2)
        billing = self.client.get(reverse("billing"))
        for value in (self.order.reference, payment.reference, retry.reference, "Deposited in simulation"):
            self.assertContains(billing, value)
        self.assertContains(self.client.get(page), payout.reference)
