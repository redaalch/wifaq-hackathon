from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth.password_validation import password_validators_help_texts
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from .access import business_member
from .models import BusinessLogo, MemberAvatar
from .settings_forms import BusinessSettingsForm, ProfileSettingsForm


@transaction.atomic
def save_details(form, image_model, **owner):
    form.save(commit=False).save(update_fields=form.Meta.fields)
    if form.cleaned_data["image"] is not None:
        image_model.objects.update_or_create(**owner, defaults={"image": form.cleaned_data["image"]})
    elif form.cleaned_data.get("remove_image"):
        image_model.objects.filter(**owner).delete()


@business_member
@sensitive_post_parameters("security-old_password", "security-new_password1", "security-new_password2")
@require_http_methods(["GET", "POST"])
def account_settings(request, membership):
    section = request.POST.get("section") if request.method == "POST" else None
    if request.method == "POST" and section not in ("profile", "business", "security"):
        return HttpResponseBadRequest("Choose a settings section.")
    if section == "business" and not membership.is_owner:
        raise PermissionDenied

    profile_form = ProfileSettingsForm(
        request.POST if section == "profile" else None,
        request.FILES if section == "profile" else None,
        instance=request.user, prefix="profile", has_image=membership.has_avatar,
    )
    business_form = None
    if membership.is_owner:
        business_form = BusinessSettingsForm(
            request.POST if section == "business" else None,
            request.FILES if section == "business" else None,
            instance=membership.business, prefix="business", has_image=membership.has_logo,
        )
    password_form = PasswordChangeForm(
        request.user, request.POST if section == "security" else None, prefix="security",
    )
    password_form.fields["old_password"].label = "Current password"
    if section == "profile" and profile_form.is_valid():
        save_details(profile_form, MemberAvatar, membership=membership)
        return redirect(f"{reverse('account-settings')}?saved=profile#profile-settings")
    if section == "business" and business_form.is_valid():
        save_details(business_form, BusinessLogo, business=membership.business)
        return redirect(f"{reverse('account-settings')}?saved=business#business-settings")
    if section == "security" and password_form.is_valid():
        update_session_auth_hash(request, password_form.save())
        return redirect(f"{reverse('account-settings')}?saved=security#security-settings")

    return render(request, "accounts/settings.html", {
        "membership": membership, "profile_form": profile_form, "business_form": business_form,
        "password_form": password_form, "password_rules": password_validators_help_texts(),
        "saved": request.GET.get("saved") if request.method == "GET" else None,
    }, status=400 if section else 200)


@business_member
@require_safe
def account_image(request, membership, kind):
    if kind == "avatar":
        images = MemberAvatar.objects.filter(membership=membership)
    elif kind == "logo":
        images = BusinessLogo.objects.filter(business=membership.business)
    else:
        raise Http404
    image = images.values_list("image", flat=True).first()
    if image is None:
        raise Http404
    return HttpResponse(image, content_type="image/webp")
