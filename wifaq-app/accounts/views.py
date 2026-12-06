from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import get_default_password_validators, password_validators_help_texts
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from banking.models import DemoWallet
from banking.services import can_fund_shop_wallet
from marketplace.listings import visible_listings
from marketplace.subscriptions import active_supplier_access
from orders.models import Delivery, Order
from orders.services import orders_for_business

from .access import business_member
from .forms import SignupForm
from .help_views import help_context
from .models import Business
from .verification import has_verified_authority


@never_cache
@require_safe
def home(request):
    if request.user.is_authenticated:
        return redirect("workspace")
    return render(request, "accounts/home.html", {"home_help": help_context()})


@never_cache
@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def signup(request):
    if request.user.is_authenticated:
        return redirect("workspace")
    form = SignupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.create_account()
        if user is not None:
            login(request, user)
            return redirect("workspace")
    return render(request, "accounts/signup.html", {
        "form": form, "password_rules": password_validators_help_texts(),
    })


@never_cache
@require_POST
@sensitive_post_parameters("password", "email")
@sensitive_variables("password")
def signup_password_checks(request):
    password = request.POST.get("password", "")
    if not password or len(password) > 4096:
        return JsonResponse({"rules": []}, status=400)

    email = request.POST.get("email", "").strip().lower()
    user = get_user_model()(email=email[:254])
    rules = []
    for validator in get_default_password_validators():
        try:
            validator.validate(password, user)
        except ValidationError:
            rules.append(False)
        else:
            rules.append(True)
    return JsonResponse({"rules": rules})


@business_member
def workspace(request, membership):
    business = membership.business
    orders = orders_for_business(business)
    is_supplier = business.kind == Business.Kind.SUPPLIER
    supplier_access = None if is_supplier else active_supplier_access(business)
    catalog_available = is_supplier or supplier_access is not None
    listings = visible_listings(business) if catalog_available else ()
    stock_units, stock_unit = [], ""
    if catalog_available and not is_supplier:
        stock_units = list(
            listings.exclude(unit="").values("unit").annotate(listing_count=Count("pk"))
            .order_by("-listing_count", "unit").values_list("unit", flat=True)[:3]
        )
        selected_unit = request.GET.get("unit")
        if selected_unit in stock_units:
            stock_unit = selected_unit
            listings = listings.filter(unit=stock_unit)

    context = {
        "membership": membership,
        "home_help": help_context(membership, request.user.first_name),
        "order_count": orders.count(),
        "recent_orders": orders[:5],
        "catalog_available": catalog_available,
        "featured_listings": listings[:4],
        "stock_units": stock_units,
        "stock_unit": stock_unit,
    }
    if is_supplier:
        return render(request, "accounts/workspace.html", context)

    delivery_to_check = orders.filter(
        buyer=business, status=Order.Status.ACCEPTED,
        delivery__status__in=(Delivery.Status.AWAITING, Delivery.Status.DISPUTED),
        dispute__isnull=True, demo_payment__settled_minor__isnull=True,
    ).first()
    can_add_demo_funds = False
    if settings.DEMO_BANKING and membership.is_owner:
        wallet_exists = DemoWallet.objects.filter(business=business).exists()
        approved = wallet_exists and settings.REQUIRE_BUSINESS_VERIFICATION and has_verified_authority(
            business, user=membership.user,
        )
        can_add_demo_funds = can_fund_shop_wallet(membership, wallet_exists=wallet_exists, approved=approved)
    return render(request, "accounts/shop_workspace.html", {
        **context,
        "supplier_access": supplier_access,
        "delivery_to_check": delivery_to_check,
        "can_add_demo_funds": can_add_demo_funds,
    })
