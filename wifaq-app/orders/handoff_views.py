import segno
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from accounts.access import business_member

from . import handoffs
from .forms import DeliveryHandoffForm
from .views import get_order, render_order


@business_member
@require_POST
@sensitive_variables("code", "payload")
def issue_delivery_code(request, membership, pk):
    order = get_order(membership, pk)
    try:
        handoff, code = handoffs.issue_code(order, membership)
    except handoffs.HandoffConflict as conflict:
        return render_order(request, membership, get_order(membership, pk), str(conflict), status=409)
    payload = f"WIFAQ-HANDOFF:{order.pk}:{code}"
    return render(request, "orders/handoff_code.html", {
        "membership": membership,
        "order": order,
        "expires_at": handoff.expires_at,
        "qr_image": segno.make_qr(payload, error="m").png_data_uri(scale=8, border=4),
        "display_code": "-".join(code[index:index + 4] for index in range(0, len(code), 4)),
    })


@business_member
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("code")
def delivery_check_in(request, membership, pk):
    order = get_order(membership, pk)
    if membership.business_id != order.buyer_id:
        raise PermissionDenied

    delivery = getattr(order, "delivery", None)
    handoff = getattr(delivery, "handoff", None)
    if handoff and handoff.checked_in_at:
        return redirect("order", pk=order.pk)
    if not handoffs.is_open_for_check_in(order, delivery, disputed=getattr(order, "dispute", None) is not None):
        return render_order(request, membership, order, "This order is no longer open for delivery check-in.", status=409)

    form = DeliveryHandoffForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        if not form.is_valid():
            status = 400
        else:
            try:
                handoffs.check_in(order, membership, form.cleaned_data["code"])
            except handoffs.HandoffConflict as conflict:
                form.add_error("code", str(conflict))
                status = 409
            else:
                return redirect(reverse("order", args=[order.pk]) + "#delivery-quantity")
    return render(request, "orders/handoff_scan.html", {
        "membership": membership, "order": order, "form": form,
    }, status=status)
