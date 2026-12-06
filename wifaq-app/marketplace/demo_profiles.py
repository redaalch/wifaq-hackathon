from .models import SupplierProfile


DEMO_PROFILES = {
    "sup-atlas": (
        "Dairy wholesaler supplying milk, lben, butter, yogurt, and cheese to neighborhood shops.",
        ((5, "Our milk and yogurt arrived cold and the quantities matched."), (4, "Easy to arrange a morning delivery.")),
    ),
    "sup-middle": (
        "A wholesale grocer for grains, dry goods, and eggs in the Middle Atlas.",
        ((4, "The boxes were labeled clearly, which made counting quick."), (5, "The supplier confirmed the stock before dispatch.")),
    ),
    "sup-cedar": (
        "Case quantities of mineral water, sparkling water, and juice for shops and cafés.",
        ((5, "All cases arrived sealed and the driver called ahead."), (5, "The delivery matched our order.")),
    ),
    "sup-bakery": (
        "Packaged bread, toast bread, and shelf-stable bakery products for shop restocking.",
        ((5, "The packed bread arrived in good condition."), (4, "The supplier confirmed the box quantities before dispatch.")),
    ),
    "sup-pantry": (
        "A pantry wholesaler for olive oil, flour, sugar, and green tea.",
        ((4, "The oil cases arrived intact and were easy to check."), (4, "Helpful about available pack sizes.")),
    ),
    "sup-clean": (
        "Household cleaning supplies for shops, sold in boxes and cases.",
        ((5, "Bottles were secured and the order was complete."), (4, "The delivery window was clear.")),
    ),
}


def seed_demo_profile(supplier, record):
    key = record["id"]
    if record.get("fictional") is True and key in DEMO_PROFILES:
        SupplierProfile.objects.get_or_create(supplier=supplier, defaults={
            "about": DEMO_PROFILES[key][0],
            "delivery_area": ", ".join(record.get("delivery_zones", ())),
            "business_phone": "+212 5 XX XX XX XX",
            "business_email": f"{key.removeprefix('sup-')}-sales@example.invalid",
            "pickup_address": f"Demo pickup point, {supplier.city}",
            "demo_key": key,
        })
