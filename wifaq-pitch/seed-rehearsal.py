import os
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import transaction
from django.urls import reverse

from accounts.models import BusinessVerification
from accounts.verification import decide_case, submit_case
from orders.management.commands.load_demo_data import fixture_uuid
from orders.models import DisputeMessage, DisputeTicket, Order


port = os.environ["WIFAQ_PITCH_PORT"]
host = f"http://127.0.0.1:{port}"
fixture = Path.cwd().parent / "wifaq-pitch/jury-fixture.json"
user_model = get_user_model()

with transaction.atomic():
    output = StringIO()
    call_command("load_demo_data", fixture, stdout=output, no_color=True)
    password = next(line.removeprefix("Local demo password: ") for line in output.getvalue().splitlines()
                    if line.startswith("Local demo password: "))

    reviewer = user_model.objects.create_user("pitch_reviewer", "reviewer-pitch@example.invalid", password)
    reviewer.user_permissions.add(
        Permission.objects.get(content_type__app_label="orders", codename="review_dispute"),
        Permission.objects.get(content_type__app_label="accounts", codename="review_business_verification"),
    )

    for username, route, cih_offer in (
        ("shop_ifrane_demo", BusinessVerification.Route.CIH, True),
        ("sup_atlas_demo", BusinessVerification.Route.RC, False),
        ("cedar_pitch_demo", BusinessVerification.Route.RC, False),
    ):
        owner = user_model.objects.get(username=username)
        case = submit_case(owner.membership, {
            "route": route, "legal_name": owner.membership.business.name,
            "registration_number": "" if cih_offer else f"DEMO-RC-{owner.pk}",
            "registration_court": "" if cih_offer else "Ifrane (demo)",
        })
        decide_case(case, reviewer, {
            "decision": BusinessVerification.Status.VERIFIED,
            "registration_reference": f"DEMO-BUSINESS-{owner.pk}",
            "authority_reference": f"DEMO-AUTHORITY-{owner.pk}",
            "cih_offer_confirmed": cih_offer,
            "note": "Fictional checks for the Wifaq pitch rehearsal.",
        })

    disputed = Order.objects.get(pk=fixture_uuid("WF-D15C0001"))
    shop = user_model.objects.get(username="cedar_pitch_demo")
    supplier = user_model.objects.get(username="sup_atlas_demo")
    ticket = DisputeTicket.objects.create(
        order=disputed, opened_by=shop, opened_side="shop", reviewer=reviewer,
        reason="Our receiver counted eight cartons after opening. The dispatch slip lists ten. Please check seal DEMO-S17.",
        delivery_version=disputed.delivery.version, reported_quantity=disputed.delivery.accepted_quantity,
    )
    for actor, sender, message in (
        (supplier, DisputeMessage.Sender.SUPPLIER, "Our packing record lists ten cartons under seal DEMO-S17."),
        (shop, DisputeMessage.Sender.SHOP, "Our opening count was eight cartons. The seal label also reads DEMO-S17."),
        (reviewer, DisputeMessage.Sender.SUPPORT, "Please attach the packing and opening clips for this seal. The 600 DH demo reserve remains in place during review."),
    ):
        DisputeMessage.objects.create(ticket=ticket, author=actor, sender=sender, body=message)

main = fixture_uuid("WF-76697289")
print(f"\nFictional stage data • database {os.environ['WIFAQ_DB_PATH']}")
print(f"Local-only password for all rehearsal players: {password}")
print(f"Mira — shop-ifrane@example.invalid — {host}{reverse('supplier-membership')}")
print(f"Reda — sup-atlas@example.invalid — {host}{reverse('order', args=[main])}")
print(f"Nour — reviewer-pitch@example.invalid — {host}{reverse('support-dispute', args=[ticket.pk])}")
print(f"After membership, Mira opens {host}{reverse('order', args=[main])}")
