from io import BytesIO
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Business, BusinessVerification, Membership
from banking.models import DemoPayment, DemoWallet
from orders.models import Delivery, DisputeTicket, Order

from .models import Listing, ListingPhoto, SupplierAccessPayment, SupplierProfile, SupplierRating


@override_settings(DEBUG=True)
class SupplierProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.supplier = Business.objects.create(name="Atlas Dairy Supply", city="Azrou", kind=Business.Kind.SUPPLIER)
        cls.shop = Business.objects.create(name="Corner Shop", city="Ifrane", kind=Business.Kind.SHOP)
        cls.other = Business.objects.create(name="Other Shop", city="Ifrane", kind=Business.Kind.SHOP)
        users = get_user_model().objects
        cls.seller = users.create_user("profile-seller")
        cls.buyer = users.create_user("profile-buyer")
        cls.receiver = users.create_user("profile-receiver")
        cls.outsider = users.create_user("profile-outsider")
        for business, user, role in (
            (cls.supplier, cls.seller, Membership.Role.OWNER),
            (cls.shop, cls.buyer, Membership.Role.OWNER),
            (cls.shop, cls.receiver, Membership.Role.RECEIVER),
            (cls.other, cls.outsider, Membership.Role.OWNER),
        ):
            Membership.objects.create(business=business, user=user, role=role)
        cls.listing = Listing.objects.create(supplier=cls.supplier, name="Milk", unit="carton", unit_price_minor=6000)
        cls.order = Order.objects.create(
            buyer=cls.shop, supplier=cls.supplier, listing=cls.listing, request_key=uuid4(),
            status=Order.Status.ACCEPTED, item_name="Milk", unit="carton", unit_price_minor=6000, quantity=8,
        )
        Delivery.objects.create(order=cls.order, status=Delivery.Status.AGREED, accepted_quantity=8, version=1)
        now = timezone.now()
        SupplierAccessPayment.objects.create(
            business=cls.shop, amount_minor=14900, status=SupplierAccessPayment.Status.PAID,
            decided_at=now, access_until=now + timedelta(days=30),
        )

    def test_directory_shows_demo_examples_and_links_to_profile(self):
        SupplierProfile.objects.create(supplier=self.supplier, demo_key="sup-atlas", delivery_area="Azrou")
        self.client.force_login(self.buyer)
        profile_url = reverse("supplier-profile", args=[self.supplier.pk])
        page = self.client.get(reverse("directory"), {"view": "suppliers", "q": "Azrou"})
        self.assertContains(page, profile_url)
        self.assertContains(page, "Example rating")
        profile = self.client.get(profile_url)
        reviews_url = reverse("supplier-reviews", args=[self.supplier.pk])
        self.assertContains(profile, "Fictional examples")
        self.assertContains(profile, f'href="{reviews_url}">See all reviews</a>')
        self.assertContains(self.client.get(reviews_url), "Fictional examples")
        self.assertContains(self.client.get(reverse("listing", args=[self.listing.pk])), profile_url)

    def test_supplier_reviews_show_all_eligible_reviews_in_pages(self):
        for index in range(11):
            order = Order.objects.create(
                buyer=self.shop, supplier=self.supplier, listing=self.listing, request_key=uuid4(),
                status=Order.Status.ACCEPTED, item_name="Milk", unit="carton", unit_price_minor=6000, quantity=1,
            )
            Delivery.objects.create(order=order, status=Delivery.Status.AGREED, accepted_quantity=1)
            DemoPayment.objects.create(order=order, reserved_minor=6000, settled_minor=6000)
            SupplierRating.objects.create(order=order, score=5, comment=f"Confirmed delivery {index:02d}")
        SupplierRating.objects.create(order=self.order, score=1, comment="Unsettled delivery review")

        self.client.force_login(self.buyer)
        profile_url = reverse("supplier-profile", args=[self.supplier.pk])
        reviews_url = reverse("supplier-reviews", args=[self.supplier.pk])
        profile = self.client.get(profile_url, {"city": "Azrou"})
        self.assertContains(profile, f'href="{reviews_url}?city=Azrou">See all reviews</a>')
        self.assertEqual(len(profile.context["reviews"]), 3)

        first = self.client.get(reviews_url, {"city": "Azrou"})
        self.assertContains(first, "Page 1 of 2")
        self.assertContains(first, "Confirmed delivery 10")
        self.assertContains(first, 'href="?page=2&amp;city=Azrou"')
        self.assertNotContains(first, "Unsettled delivery review")
        self.assertNotContains(first, "Confirmed delivery 00")
        last = self.client.get(reviews_url, {"city": "Azrou", "page": 2})
        self.assertContains(last, "Confirmed delivery 00")
        self.assertContains(last, f'href="{profile_url}?city=Azrou"', count=2)

    def test_supplier_reviews_follow_profile_visibility(self):
        another = Business.objects.create(name="Another supplier", city="Ifrane", kind=Business.Kind.SUPPLIER)
        reviews_url = reverse("supplier-reviews", args=[self.supplier.pk])
        self.assertEqual(self.client.get(reviews_url).status_code, 302)
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(reviews_url), "Shop owners can leave a review after payment settles.")
        self.assertEqual(self.client.get(reverse("supplier-reviews", args=[another.pk])).status_code, 404)

    def test_business_contacts_are_only_shared_when_the_supplier_enters_them(self):
        self.seller.email = "private-seller@example.invalid"
        self.seller.save(update_fields=["email"])
        profile_url = reverse("supplier-profile", args=[self.supplier.pk])
        edit_url = reverse("edit-supplier-profile")
        self.client.force_login(self.seller)
        values = {
            "business_phone": "+1 (202) 555-0117",
            "business_email": "samples+sales@example.invalid",
            "pickup_address": "Demo pickup point\nAzrou",
        }
        self.assertRedirects(self.client.post(edit_url, values), profile_url)

        self.client.logout()
        self.assertRedirects(self.client.get(profile_url), f"/login/?next={profile_url}")
        self.client.force_login(self.outsider)
        self.assertRedirects(self.client.get(profile_url), reverse("supplier-membership"))
        self.client.force_login(self.buyer)
        page = self.client.get(profile_url)
        self.assertContains(page, 'href="tel:+12025550117"')
        self.assertContains(page, 'href="mailto:samples%2Bsales@example.invalid"')
        self.assertContains(page, "Demo pickup point<br>Azrou")
        self.assertNotContains(page, self.seller.email)
        self.assertEqual(self.client.post(edit_url, values).status_code, 403)

        self.client.force_login(self.seller)
        self.assertContains(self.client.get(edit_url), values["business_email"])
        self.assertEqual(self.client.post(edit_url, {"business_phone": "abc-12"}).status_code, 400)
        self.assertRedirects(self.client.post(edit_url, {"about": "Dairy supplier"}), profile_url)
        self.client.force_login(self.buyer)
        self.assertNotContains(self.client.get(profile_url), "Business contact")

    def test_product_filters_combine_with_search_and_survive_a_listing_visit(self):
        other_supplier = Business.objects.create(name="Cedar Supply", city="Ifrane", kind=Business.Kind.SUPPLIER)
        cheaper = Listing.objects.create(
            supplier=self.supplier, name="Fresh Milk", unit="carton", unit_price_minor=4250,
        )
        Listing.objects.bulk_create([
            Listing(supplier=self.supplier, name="Milk Sachet", unit="pack", unit_price_minor=4250),
            Listing(supplier=self.supplier, name="Milk Crate", unit="carton", unit_price_minor=6100),
            Listing(supplier=other_supplier, name="Milk", unit="carton", unit_price_minor=6000),
            Listing(supplier=self.supplier, name="Inactive Milk", unit="carton", unit_price_minor=6000, active=False),
        ])
        self.client.force_login(self.buyer)
        directory = reverse("directory")
        filters = {
            "q": "Milk", "supplier": str(self.supplier.pk), "city": "Azrou", "unit": "carton",
            "min_price": "42.50", "max_price": "60", "sort": "price_desc",
        }
        page = self.client.get(directory, filters)
        self.assertEqual(page.context["listings"], [self.listing, cheaper])
        self.assertContains(page, f'href="{directory}?q=Milk">Clear filters')
        listing_url = reverse("listing", args=[self.listing.pk])
        link = f'{listing_url}?{page.context["product_query"]}'
        self.assertContains(page, link.replace("&", "&amp;"))
        detail = self.client.get(link)
        back_url = detail.context["product_directory_url"]
        self.assertEqual(parse_qs(urlsplit(back_url).query), {key: [value] for key, value in filters.items()})
        self.assertContains(detail, f'href="{back_url.replace("&", "&amp;")}"', count=2)

        page = self.client.get(directory, {"city": "Ifrane", "unit": "carton"})
        self.assertEqual([listing.supplier_id for listing in page.context["listings"]], [other_supplier.pk])
        page = self.client.get(directory, {"max_price": "0"})
        self.assertEqual(page.context["listings"], [])
        page = self.client.get(directory, {"min_price": "60", "max_price": "42.50"})
        self.assertIn("max_price", page.context["filter_form"].errors)
        self.assertEqual(len(page.context["listings"]), 5)

    def test_supplier_filters_are_limited_to_their_own_products(self):
        other_supplier = Business.objects.create(name="Cedar Supply", city="Ifrane", kind=Business.Kind.SUPPLIER)
        Listing.objects.create(supplier=other_supplier, name="Water", unit="case", unit_price_minor=3200)
        self.client.force_login(self.seller)
        page = self.client.get(reverse("directory"), {"supplier": other_supplier.pk, "sort": "price_asc"})
        self.assertEqual(page.context["listings"], [self.listing])
        self.assertNotIn("supplier", page.context["filter_form"].fields)
        self.assertEqual(page.context["filter_form"].fields["unit"].choices, [("", "All units"), ("carton", "carton")])
        home = self.client.get(reverse("workspace"))
        self.assertEqual(list(home.context["featured_listings"]), [self.listing])
        self.assertContains(home, "Add a listing")

    def test_shop_workspace_filters_stock_by_selling_unit(self):
        butter = Listing.objects.create(supplier=self.supplier, name="Butter", unit="pack", unit_price_minor=2900)
        Listing.objects.create(
            supplier=self.supplier, name="Inactive water", unit="case", unit_price_minor=2000, active=False,
        )
        workspace = reverse("workspace")
        self.client.force_login(self.buyer)
        home = self.client.get(workspace, {"unit": "pack"})
        self.assertEqual(home.context["stock_units"], ["carton", "pack"])
        self.assertEqual(home.context["stock_unit"], "pack")
        self.assertEqual(list(home.context["featured_listings"]), [butter])
        self.assertContains(home, 'class="shop-product-action">Order</span>')
        self.assertContains(home, reverse("listing", args=[butter.pk]))
        self.assertContains(home, 'type="submit" name="view" value="products"')
        self.assertContains(home, 'type="submit" name="view" value="suppliers"')
        self.assertContains(home, "Membership active")
        self.assertNotContains(home, 'class="panel shop-next"')
        self.assertNotContains(home, "Browse suppliers")
        self.client.force_login(self.receiver)
        home = self.client.get(workspace)
        self.assertContains(home, 'class="shop-product-action">View product</span>')
        self.assertNotContains(home, "Business shortcuts")

    def test_shop_workspace_highlights_counts_the_shop_can_act_on(self):
        workspace = reverse("workspace")
        delivery_page = reverse("order", args=[self.order.pk]) + "#delivery-quantity"
        delivery = Delivery.objects.filter(order=self.order)
        for user in (self.buyer, self.receiver):
            with self.subTest(user=user):
                self.client.force_login(user)
                delivery.update(status=Delivery.Status.DISPUTED)
                home = self.client.get(workspace)
                self.assertContains(home, f'href="{delivery_page}"')
                self.assertContains(home, "Review count")
                delivery.update(status=Delivery.Status.PROPOSED)
                self.assertNotContains(self.client.get(workspace), f'href="{delivery_page}"')

    @override_settings(DEMO_BANKING=True, REQUIRE_BUSINESS_VERIFICATION=True)
    def test_shop_workspace_links_to_top_up_when_owner_can_fund(self):
        DemoWallet.objects.create(business=self.shop)
        self.client.force_login(self.buyer)
        workspace = reverse("workspace")
        self.assertNotContains(self.client.get(workspace), "Add demo funds")
        BusinessVerification.objects.create(
            business=self.shop, applicant=self.buyer, route=BusinessVerification.Route.RC,
            legal_name=self.shop.name, status=BusinessVerification.Status.VERIFIED,
            registration_reference="DEMO-RC", authority_reference="DEMO-OWNER",
        )
        link = "/banking/#top-up-heading"
        self.assertContains(self.client.get(workspace), f'href="{link}"')
        self.client.force_login(self.receiver)
        self.assertNotContains(self.client.get(workspace), f'href="{link}"')
        self.assertFalse(SupplierRating.objects.exists())

    def test_supplier_filters_use_current_verification_and_completed_order_ratings(self):
        BusinessVerification.objects.create(
            business=self.supplier, applicant=self.seller, route=BusinessVerification.Route.RC,
            legal_name=self.supplier.name, status=BusinessVerification.Status.VERIFIED,
            registration_reference="DEMO-REGISTRY", authority_reference="DEMO-AUTHORITY",
        )
        DemoPayment.objects.create(order=self.order, reserved_minor=48000, settled_minor=48000)
        SupplierRating.objects.create(order=self.order, score=5)
        Listing.objects.create(supplier=self.supplier, name="Butter", unit="pack", unit_price_minor=2600)
        sample = Business.objects.create(name="Cedar Beverage Supply", city="Azrou", kind=Business.Kind.SUPPLIER)
        SupplierProfile.objects.create(supplier=sample, demo_key="sup-cedar")
        Listing.objects.create(supplier=sample, name="Water", unit="case", unit_price_minor=3200)

        self.client.force_login(self.buyer)
        directory = reverse("directory")
        response = self.client.get(directory, {"view": "suppliers", "city": "Azrou", "min_rating": "5", "sort": "rating"})
        suppliers = response.context["suppliers"]
        self.assertEqual([supplier.pk for supplier in suppliers], [self.supplier.pk])
        self.assertEqual(suppliers[0].rating_count, 1)
        self.assertContains(response, '<option value="5" selected>5.0</option>', html=True)
        response = self.client.get(directory, {"view": "suppliers", "verified": "on"})
        self.assertEqual([supplier.pk for supplier in response.context["suppliers"]], [self.supplier.pk])
        response = self.client.get(directory, {"view": "suppliers", "sort": "reviews"})
        self.assertEqual([supplier.pk for supplier in response.context["suppliers"]], [self.supplier.pk, sample.pk])
        profile = self.client.get(reverse("supplier-profile", args=[self.supplier.pk]), {"view": "suppliers", "city": "Azrou"})
        self.assertEqual(profile.context["supplier_directory_url"], f"{directory}?view=suppliers&city=Azrou")

    def test_owner_can_update_profile_and_store_a_normalized_photo(self):
        edit = reverse("edit-supplier-profile")
        photo_url = reverse("supplier-photo", args=[self.supplier.pk])
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(edit, {"about": "Changed"}).status_code, 403)
        self.client.force_login(self.seller)
        self.assertEqual(self.client.post(edit, {
            "photo": SimpleUploadedFile("photo.png", b"not an image", "image/png"),
        }).status_code, 400)
        photo = BytesIO()
        Image.new("RGB", (1200, 800), "green").save(photo, "PNG")
        self.assertRedirects(self.client.post(edit, {
            "about": "Fresh dairy for shops.", "delivery_area": "Ifrane",
            "photo": SimpleUploadedFile("photo.png", photo.getvalue(), "image/png"),
        }), reverse("supplier-profile", args=[self.supplier.pk]))
        self.client.force_login(self.buyer)
        response = self.client.get(photo_url)
        self.assertEqual(response.headers["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(response.content)) as normalized:
            self.assertEqual(normalized.format, "JPEG")
            self.assertEqual(normalized.size, (960, 640))
        self.client.logout()
        self.assertEqual(self.client.get(photo_url).status_code, 302)
        self.client.force_login(self.seller)
        self.client.post(edit, {"about": "Updated", "remove_photo": "on"})
        self.assertEqual(self.client.get(photo_url).status_code, 404)

    def test_supplier_can_publish_listing_with_normalized_photo(self):
        create_url = reverse("create-listing")
        data = {"name": "Fresh yogurt", "unit": "pack", "unit_price": "23.50"}
        self.client.force_login(self.seller)
        self.assertContains(self.client.get(create_url), "multipart/form-data")
        self.assertContains(self.client.post(create_url, {
            **data, "photo": SimpleUploadedFile("invalid.jpg", b"invalid image"),
        }), "Choose a valid JPG, PNG, or WebP image.")
        self.assertFalse(Listing.objects.filter(name=data["name"]).exists())

        photo = BytesIO()
        Image.new("RGB", (1200, 800), "green").save(photo, "PNG")
        result = self.client.post(create_url, {
            **data, "photo": SimpleUploadedFile("product.png", photo.getvalue()),
        })
        listing = Listing.objects.get(name=data["name"], supplier=self.supplier)
        detail = reverse("listing", args=[listing.pk])
        photo_url = reverse("listing-photo", args=[listing.pk])
        self.assertRedirects(result, detail)
        self.assertContains(self.client.get(detail), photo_url)
        self.assertTrue(ListingPhoto.objects.filter(listing=listing).exists())

        self.client.force_login(self.buyer)
        self.assertContains(self.client.get(reverse("directory"), {"q": listing.name}), photo_url)
        self.assertContains(self.client.get(reverse("supplier-profile", args=[self.supplier.pk])), photo_url)
        response = self.client.get(photo_url)
        self.assertEqual(response.headers["Content-Type"], "image/jpeg")
        with Image.open(BytesIO(response.content)) as normalized:
            self.assertEqual((normalized.format, normalized.size), ("JPEG", (960, 640)))

        self.client.force_login(self.outsider)
        self.assertRedirects(self.client.get(photo_url), reverse("supplier-membership"))

    def test_only_buying_owner_can_rate_once_after_settlement(self):
        rate = reverse("rate-supplier", args=[self.order.pk])
        fields = {"score": "5", "comment": "The delivery matched our order."}
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(rate, fields).status_code, 409)
        payment = DemoPayment.objects.create(order=self.order, reserved_minor=48000, settled_minor=0)
        self.assertEqual(self.client.post(rate, fields).status_code, 409)
        DemoPayment.objects.filter(pk=payment.pk).update(settled_minor=48000)
        for user, status in ((self.receiver, 403), (self.seller, 403), (self.outsider, 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.post(rate, fields).status_code, status)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(rate, {**fields, "score": "6"}).status_code, 400)
        receipt = reverse("order", args=[self.order.pk])
        self.assertRedirects(self.client.post(rate, fields), receipt)
        self.assertRedirects(self.client.post(rate, {"score": "1"}), receipt)
        self.assertEqual(SupplierRating.objects.get(order=self.order).score, 5)
        SupplierProfile.objects.create(supplier=self.supplier, demo_key="sup-atlas")
        profile = self.client.get(reverse("supplier-profile", args=[self.supplier.pk]))
        self.assertContains(profile, "5.0/5")
        self.assertContains(profile, "The delivery matched our order.")
        self.assertNotContains(profile, "Example rating")

    def test_disputed_order_does_not_count_for_reviews(self):
        DemoPayment.objects.create(order=self.order, reserved_minor=48000, settled_minor=48000)
        DisputeTicket.objects.create(order=self.order, opened_side=Business.Kind.SHOP, delivery_version=1)
        self.client.force_login(self.buyer)
        self.assertEqual(self.client.post(reverse("rate-supplier", args=[self.order.pk]), {"score": "5"}).status_code, 409)
        self.assertFalse(SupplierRating.objects.exists())
