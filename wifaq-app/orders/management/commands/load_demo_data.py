import json
import re
from collections import Counter
from operator import itemgetter
from pathlib import Path
from secrets import token_urlsafe
from uuid import NAMESPACE_URL, UUID, uuid5

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, connection, transaction
from django.utils.dateparse import parse_datetime

from accounts.models import Business, Membership
from banking.models import DemoPayment, DemoTopUp, DemoWallet
from marketplace.demo_profiles import seed_demo_profile
from marketplace.models import Listing
from orders.models import Delivery, DeliveryEvent, Order


def fixture_uuid(reference):
    if re.fullmatch(r"WF-[0-9A-F]{8}", reference):
        return UUID(hex=reference[3:] + uuid5(NAMESPACE_URL, reference).hex[8:])
    return uuid5(NAMESPACE_URL, f"wifaq-demo:{reference}")


class Command(BaseCommand):
    help = "Load a Wifaq demo dataset or add just its catalogue to a local SQLite database."

    def add_arguments(self, parser):
        parser.add_argument("fixture", type=Path)
        parser.add_argument("--catalog-only", action="store_true", help="Add fictional suppliers and their listings.")

    def handle(self, *args, **options):
        catalog_only = options["catalog_only"]
        if not settings.DEBUG or connection.vendor != "sqlite":
            raise CommandError("Run this command with a local development SQLite database.")
        if not catalog_only:
            if not settings.DEMO_BANKING:
                raise CommandError("Enable local simulated banking before importing wallets and payments.")
            if Path(connection.settings_dict["NAME"]).resolve() == settings.BASE_DIR / "wifaq.sqlite3":
                raise CommandError("Set WIFAQ_DB_PATH to a separate demo database before importing.")
        try:
            data = json.loads(options["fixture"].read_text())
            meta = data["meta"]
            if meta["simulated"] is not True or (meta["currency"], meta["money_unit"], meta["schema_version"]) != (
                "MAD", "centimes", 1,
            ):
                raise ValueError("Expected a simulated Wifaq dataset in MAD centimes.")
            with transaction.atomic():
                if catalog_only:
                    suppliers, listings = self.load_catalog(data)
                else:
                    if Business.objects.exists() or get_user_model().objects.exists():
                        raise ValueError("This database already has accounts or businesses. Choose a new database.")
                    password = token_urlsafe(14)
                    self.load(data, password)
        except (OSError, KeyError, TypeError, ValueError, IntegrityError, Business.MultipleObjectsReturned) as error:
            raise CommandError(f"Import failed. {error}") from error
        if catalog_only:
            self.stdout.write(self.style.SUCCESS(f"Added {suppliers} fictional suppliers and {listings} catalogue listings."))
            return
        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(data['businesses'])} businesses, {len(data['listings'])} listings, "
            f"and {len(data['orders'])} orders."
        ))
        self.stdout.write(f"Demo sign-in emails: {', '.join(row['email'] for row in data['users'])}")
        self.stdout.write(f"Local demo password: {password}")

    def load_catalog(self, data):
        suppliers = {}
        suppliers_added = listings_added = 0
        for row in data["businesses"]:
            if row["business_type"] != Business.Kind.SUPPLIER:
                continue
            if row["fictional"] is not True:
                raise ValueError("Only fictional suppliers belong in the demo catalogue.")
            supplier, created = Business.objects.get_or_create(
                kind=Business.Kind.SUPPLIER, name=row["name"], city=row["city"],
            )
            suppliers[row["id"]] = supplier
            suppliers_added += created
            seed_demo_profile(supplier, row)

        for row in data["listings"]:
            _, created = Listing.objects.get_or_create(
                supplier=suppliers[row["supplier_id"]], name=row["product_name"], unit=row["unit"],
                defaults={"unit_price_minor": row["unit_price_centimes"], "active": row["active"]},
            )
            listings_added += created
        return suppliers_added, listings_added

    def load(self, data, password):
        businesses = {
            row["id"]: Business.objects.create(name=row["name"], kind=row["business_type"], city=row["city"])
            for row in data["businesses"]
        }
        for row in data["businesses"]:
            if row["business_type"] == Business.Kind.SUPPLIER:
                seed_demo_profile(businesses[row["id"]], row)
        users = {}
        roles = {
            "shop_owner": Membership.Role.OWNER, "supplier": Membership.Role.OWNER,
            "shop_receiver": Membership.Role.RECEIVER,
        }
        for row in data["users"]:
            user = get_user_model().objects.create_user(row["username"], row["email"], password, is_active=row["active"])
            Membership.objects.create(user=user, business=businesses[row["business_id"]], role=roles[row["role"]])
            users[row["id"]] = user

        listings = {
            row["id"]: Listing.objects.create(
                supplier=businesses[row["supplier_id"]], name=row["product_name"], unit=row["unit"],
                unit_price_minor=row["unit_price_centimes"], active=row["active"],
            )
            for row in data["listings"]
        }
        orders, deliveries = {}, {}
        delivery_states = {
            "awaiting_shop_count": Delivery.Status.AWAITING, "proposed": Delivery.Status.PROPOSED,
            "disputed": Delivery.Status.DISPUTED, "agreed": Delivery.Status.AGREED,
        }
        for row in data["orders"]:
            reference = row["id"]
            order = Order.objects.create(
                id=fixture_uuid(reference), request_key=fixture_uuid(f"request:{reference}"),
                buyer=businesses[row["shop_id"]], supplier=businesses[row["supplier_id"]],
                listing=listings[row["listing_id"]], item_name=row["product_name"], unit=row["unit"],
                quantity=row["quantity_ordered"], unit_price_minor=row["unit_price_centimes"], status=row["status"],
            )
            Order.objects.filter(pk=order.pk).update(created_at=parse_datetime(row["created_at"]))
            orders[reference] = order
            if order.status == Order.Status.ACCEPTED:
                deliveries[reference] = Delivery.objects.create(
                    order=order, status=delivery_states[row["delivery_status"]], version=row["delivery_version"],
                    accepted_quantity=row["accepted_quantity"],
                )

        event_types = {
            "shop_reported_count": DeliveryEvent.Kind.REPORTED,
            "supplier_confirmed_count": DeliveryEvent.Kind.CONFIRMED,
            "supplier_requested_recount": DeliveryEvent.Kind.RECOUNT,
        }
        for row in data["delivery_events"]:
            event = DeliveryEvent.objects.create(
                delivery=deliveries[row["order_id"]], actor=users[row["actor_id"]],
                kind=event_types[row["type"]], version=row["version"], quantity=row["quantity"],
            )
            DeliveryEvent.objects.filter(pk=event.pk).update(created_at=parse_datetime(row["created_at"]))

        self.load_wallets(data, businesses, orders, deliveries)

    def load_wallets(self, data, businesses, orders, deliveries):
        verified = {
            row["id"] for row in data["businesses"] if row["verification_status"] == "verified_in_simulation"
        }
        settlements = {row["order_id"]: row for row in sorted(data["settlements"], key=itemgetter("provider_reference"))}
        active_reserves = Counter()
        reserves = {row["order_id"]: row for row in data["reservations"]}
        for order_id, settlement in settlements.items():
            row = reserves.pop(order_id)
            order = orders[order_id]
            reserved = row["initial_amount_centimes"]
            settled = settlement["amount_centimes"]
            reference = settlement["provider_reference"]
            payment_id = int(reference[4:]) if re.fullmatch(r"SIM-[0-9]{8}", reference) else None
            if (
                reserved != order.total_minor or settled != deliveries[order_id].agreed_minor
                or row["remaining_amount_centimes"] != 0
                or settlement["released_to_shop_centimes"] != reserved - settled
            ):
                raise ValueError(f"Settlement does not match {order_id}.")
            DemoPayment.objects.create(
                pk=payment_id, order=order, reserved_minor=reserved, settled_minor=settled,
                settled_at=parse_datetime(settlement["confirmed_at"]) if settlement.get("confirmed_at") else None,
            )
        for row in reserves.values():
            order_id = row["order_id"]
            order = orders[order_id]
            reserved = row["initial_amount_centimes"]
            if row["status"] != "reserved" or row["remaining_amount_centimes"] != reserved or reserved != order.total_minor:
                raise ValueError(f"Unsupported reservation state for {order_id}.")
            active_reserves[row["wallet_id"]] += reserved
            DemoPayment.objects.create(order=order, reserved_minor=reserved)

        wallets = {}
        for row in data["wallets"]:
            if active_reserves[row["id"]] != row["reserved_centimes"]:
                raise ValueError(f"Active reservations do not match wallet {row['id']}.")
            if row["business_id"] in verified:
                wallets[row["id"]] = DemoWallet.objects.create(
                    business=businesses[row["business_id"]], available_minor=row["available_centimes"],
                )
            elif row["available_centimes"] or row["reserved_centimes"]:
                raise ValueError("A wallet with funds must be verified in the simulation.")
        for row in data["topups"]:
            if row["status"] == "confirmed":
                DemoTopUp.objects.create(
                    wallet=wallets[row["wallet_id"]], request_key=fixture_uuid(row["id"]),
                    amount_minor=row["amount_centimes"],
                    confirmed_at=parse_datetime(row["confirmed_at"]) if row.get("confirmed_at") else None,
                )
