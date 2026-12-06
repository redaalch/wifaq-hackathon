from django.db import transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q

from accounts.models import Business, BusinessLogo
from accounts.verification import verified_authority_cases
from orders.models import Delivery, Order
from orders.services import lock_accepted_order

from .demo_profiles import DEMO_PROFILES
from .models import Listing, SupplierRating


def completed_order_filter(prefix=""):
    return Q(**{
        f"{prefix}status": Order.Status.ACCEPTED,
        f"{prefix}demo_payment__settled_minor__gt": 0,
        f"{prefix}delivery__status": Delivery.Status.AGREED,
        f"{prefix}dispute__isnull": True,
    })


def supplier_order_reviews(supplier):
    return SupplierRating.objects.filter(completed_order_filter("order__"), order__supplier=supplier)


def visible_suppliers(business):
    suppliers = Business.objects.filter(kind=Business.Kind.SUPPLIER)
    return suppliers.filter(pk=business.pk) if business.kind == Business.Kind.SUPPLIER else suppliers


def supplier_summaries(suppliers):
    completed = completed_order_filter("sales__")
    return suppliers.select_related("supplier_profile").defer("supplier_profile__photo").annotate(
        has_photo=Q(supplier_profile__photo__isnull=False),
        has_logo=Exists(BusinessLogo.objects.filter(business_id=OuterRef("pk"))),
        is_verified=Exists(verified_authority_cases().filter(business_id=OuterRef("pk"))),
        has_stock=Exists(Listing.objects.filter(supplier_id=OuterRef("pk"), active=True)),
        completed_count=Count("sales", filter=completed),
        rating_count=Count("sales__supplier_rating", filter=completed),
        rating_average=Avg("sales__supplier_rating__score", filter=completed),
    )


def filter_suppliers(suppliers, query, filters):
    if query:
        suppliers = suppliers.filter(Q(name__icontains=query) | Q(city__icontains=query))
    if filters.get("city"):
        suppliers = suppliers.filter(city__iexact=filters["city"])
    if filters.get("verified"):
        suppliers = suppliers.filter(is_verified=True)
    if filters.get("min_rating"):
        suppliers = suppliers.filter(rating_average__gte=float(filters["min_rating"]))

    sorting = {
        "rating": (F("rating_average").desc(nulls_last=True), "-rating_count"),
        "reviews": ("-rating_count",),
    }
    return suppliers.order_by(*sorting.get(filters.get("sort"), ()), "name", "pk")


def add_example_ratings(supplier):
    profile = getattr(supplier, "supplier_profile", None)
    example = DEMO_PROFILES.get(profile.demo_key) if profile else None
    supplier.example_reviews = example[1] if example else ()
    if example:
        supplier.example_average = sum(score for score, _ in supplier.example_reviews) / len(supplier.example_reviews)
    return supplier


@transaction.atomic
def leave_supplier_rating(order, fields):
    if not lock_accepted_order(order) or not Order.objects.filter(completed_order_filter(), pk=order.pk).exists():
        return False
    SupplierRating.objects.get_or_create(order=order, defaults=fields)
    return True
