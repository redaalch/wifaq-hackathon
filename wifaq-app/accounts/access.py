from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef
from django.views.decorators.cache import never_cache

from .models import BusinessLogo, MemberAvatar, Membership


def business_member(view):
    @wraps(view)
    @login_required
    @never_cache
    def with_business(request, *args, **kwargs):
        membership = Membership.objects.select_related("business").annotate(
            has_avatar=Exists(MemberAvatar.objects.filter(membership_id=OuterRef("pk"))),
            has_logo=Exists(BusinessLogo.objects.filter(business_id=OuterRef("business_id"))),
        ).filter(user=request.user).first()
        if membership is None:
            raise PermissionDenied
        return view(request, membership, *args, **kwargs)

    return with_business
