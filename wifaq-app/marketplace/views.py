import uuid
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

from accounts.access import business_member
from accounts.models import Business, BusinessLogo
from orders.forms import OrderRequestForm

from .forms import ListingForm, ProductFilterForm, SupplierFilterForm, SupplierProfileForm
from .listings import visible_listings
from .models import ListingPhoto, SupplierProfile
from .subscriptions import supplier_access_required
from .suppliers import add_example_ratings, filter_suppliers, supplier_order_reviews, supplier_summaries, visible_suppliers


def filter_listings(listings, query, filters):
    if query:
        listings = listings.filter(Q(name__icontains=query) | Q(supplier__name__icontains=query))
    for field, lookup in (("supplier", "supplier_id"), ("city", "supplier__city"), ("unit", "unit")):
        if field in filters:
            listings = listings.filter(**{lookup: filters[field]})
    for bound, lookup in (("min_price", "unit_price_minor__gte"), ("max_price", "unit_price_minor__lte")):
        if bound in filters:
            listings = listings.filter(**{lookup: int(filters[bound] * 100)})
    sorting = {"price_asc": ("unit_price_minor",), "price_desc": ("-unit_price_minor",)}
    return listings.order_by(*sorting.get(filters.get("sort"), ()), "name", "pk")


def supplier_directory_query(params):
    return urlencode({name: params[name][:120] for name in ("q", *SupplierFilterForm.base_fields) if params.get(name)})


@business_member
@supplier_access_required
def directory(request, membership):
    query = request.GET.get("q", "").strip()[:120]
    is_shop = membership.business.kind == Business.Kind.SHOP
    show_suppliers = is_shop and request.GET.get("view") == "suppliers"
    context = {
        "membership": membership,
        "query": query,
        "show_suppliers": show_suppliers,
    }
    if show_suppliers:
        available = supplier_summaries(visible_suppliers(membership.business)).filter(has_stock=True)
        cities = available.exclude(city="").order_by("city").values_list("city", flat=True).distinct()
        filter_form = SupplierFilterForm(request.GET, cities=cities)
        filter_form.is_valid()
        active_filters = {name: value for name, value in filter_form.cleaned_data.items() if value}
        results = filter_suppliers(available, query, active_filters)[:101]
        suppliers = list(results)
        context.update(
            suppliers=[add_example_ratings(supplier) for supplier in suppliers[:100]],
            has_more_suppliers=len(suppliers) > 100,
            filter_form=filter_form,
            active_filters=active_filters,
            supplier_profile_query=urlencode({**active_filters, **({"q": query} if query else {})}),
        )
    else:
        listings = visible_listings(membership.business)
        filter_form = ProductFilterForm(request.GET, listings=listings, show_supplier_filters=is_shop)
        filter_form.is_valid()
        active_filters = {name: value for name, value in filter_form.cleaned_data.items() if value not in (None, "")}
        results = list(filter_listings(listings, query, active_filters)[:101])
        context.update(
            listings=results[:100],
            has_more_listings=len(results) > 100,
            filter_form=filter_form,
            active_filters=active_filters,
            product_query=urlencode({**active_filters, **({"q": query} if query else {})}),
        )
    return render(request, "marketplace/directory.html", context)


@business_member
@require_safe
@supplier_access_required
def supplier_profile(request, membership, pk):
    supplier = add_example_ratings(get_object_or_404(supplier_summaries(visible_suppliers(membership.business)), pk=pk))
    supplier_query = supplier_directory_query(request.GET)
    directory_url = reverse("directory")
    if membership.business.kind == Business.Kind.SHOP:
        directory_url += "?view=suppliers"
        if supplier_query:
            directory_url += f"&{supplier_query}"
    return render(request, "marketplace/supplier_profile.html", {
        "membership": membership,
        "supplier": supplier,
        "profile": getattr(supplier, "supplier_profile", None),
        "listings": visible_listings(membership.business).filter(supplier=supplier)[:100],
        "reviews": supplier_order_reviews(supplier)[:3],
        "supplier_directory_url": directory_url,
        "supplier_query": supplier_query,
        "can_edit_profile": membership.is_owner and membership.business_id == supplier.pk,
    })


@business_member
@require_safe
@supplier_access_required
def supplier_reviews(request, membership, pk):
    supplier = add_example_ratings(get_object_or_404(supplier_summaries(visible_suppliers(membership.business)), pk=pk))
    supplier_query = supplier_directory_query(request.GET)
    profile_url = reverse("supplier-profile", args=[supplier.pk])
    if supplier_query:
        profile_url += f"?{supplier_query}"
    review_page = Paginator(supplier_order_reviews(supplier), 10).get_page(request.GET.get("page"))
    return render(request, "marketplace/supplier_reviews.html", {
        "membership": membership,
        "supplier": supplier,
        "supplier_query": supplier_query,
        "supplier_profile_url": profile_url,
        "review_page": review_page,
    })


@business_member
@require_safe
@supplier_access_required
def supplier_photo(request, membership, pk):
    photo = get_object_or_404(
        SupplierProfile.objects.filter(supplier__in=visible_suppliers(membership.business), photo__isnull=False),
        supplier_id=pk,
    ).photo
    return HttpResponse(photo, content_type="image/jpeg")


@business_member
@require_safe
@supplier_access_required
def supplier_logo(request, membership, pk):
    logo = get_object_or_404(BusinessLogo, business__in=visible_suppliers(membership.business), business_id=pk)
    return HttpResponse(logo.image, content_type="image/webp")


@business_member
@require_http_methods(["GET", "POST"])
def edit_supplier_profile(request, membership):
    if not membership.is_owner or membership.business.kind != Business.Kind.SUPPLIER:
        raise PermissionDenied
    supplier = membership.business
    profile = SupplierProfile.objects.filter(supplier=supplier).defer("photo").first()
    has_photo = SupplierProfile.objects.filter(supplier=supplier, photo__isnull=False).exists()
    form = SupplierProfileForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        profile=profile,
        has_photo=has_photo,
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        changes = {field: data[field] for field in form.profile_fields}
        if data["photo"] is not None or data.get("remove_photo"):
            changes["photo"] = data["photo"]
        SupplierProfile.objects.update_or_create(supplier=supplier, defaults=changes)
        return redirect("supplier-profile", pk=supplier.pk)
    supplier.has_photo = has_photo
    return render(request, "marketplace/edit_supplier_profile.html", {
        "membership": membership, "supplier": supplier, "profile": profile, "form": form,
    }, status=400 if request.method == "POST" else 200)


@business_member
@supplier_access_required
def listing_detail(request, membership, pk):
    listing = get_object_or_404(visible_listings(membership.business), pk=pk)
    form = OrderRequestForm(initial={"request_key": uuid.uuid4(), "quantity": 1})
    directory_query = urlencode({
        name: request.GET[name][:120]
        for name in ("q", *ProductFilterForm.base_fields) if request.GET.get(name)
    })
    directory_url = reverse("directory")
    if directory_query:
        directory_url += f"?{directory_query}"
    return render(request, "marketplace/listing.html", {
        "membership": membership, "listing": listing, "form": form,
        "product_directory_url": directory_url,
    })


@business_member
@require_safe
@supplier_access_required
def listing_photo(request, membership, pk):
    visible = visible_listings(membership.business).filter(pk=pk)
    photo = get_object_or_404(ListingPhoto, listing__in=visible)
    return HttpResponse(photo.image, content_type="image/jpeg")


@business_member
@require_http_methods(["GET", "POST"])
def create_listing(request, membership):
    if not membership.is_owner or membership.business.kind != Business.Kind.SUPPLIER:
        raise PermissionDenied
    form = ListingForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
    )
    if request.method == "POST" and form.is_valid():
        listing = form.create_listing(membership.business)
        return redirect("listing", pk=listing.pk)
    return render(request, "marketplace/create.html", {"membership": membership, "form": form})
