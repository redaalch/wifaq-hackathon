from django.db.models import Exists, OuterRef

from accounts.models import Business

from .models import Listing, ListingPhoto


def visible_listings(business):
    listings = Listing.objects.filter(active=True, supplier__kind=Business.Kind.SUPPLIER).select_related("supplier").annotate(
        has_photo=Exists(ListingPhoto.objects.filter(listing_id=OuterRef("pk"))),
    )
    if business.kind == Business.Kind.SUPPLIER:
        return listings.filter(supplier=business)
    return listings
