"""
Selectors for testimonies and miracles - simple helpers that return QuerySets or model instances
"""
from typing import Optional
from django.db.models import Q
from django.utils import timezone

from authentication.permissions import has_role_type
from base.utils.exceptions import NotFoundError
from testimonies.filters import TestimonyFilter, MiracleFilter
from testimonies.models import Testimony, Miracle
from testimonies.constants import ReviewStatus, SubmissionVisibility


def _is_privileged_lister(user) -> bool:
    return (
        user.is_superuser
        or has_role_type("admin", user=user)
        or has_role_type("superadmin", user=user)
        or has_role_type("staff", user=user)
        or has_role_type("executive", user=user)
    )


def _hide_others_personal(qs, user):
    if _is_privileged_lister(user):
        return qs.filter(Q(is_personal=False) | Q(user=user))
    return qs.filter(user=user)


def testimonies_list(user, filters: Optional[dict] = None):
    qs = Testimony.objects.select_related('soul', 'user', 'mission').all().order_by('-updated_at', '-created_at')
    qs = _hide_others_personal(qs, user)
    if not filters:
        return qs

    return TestimonyFilter(filters, queryset=qs).qs


def featured_testimonies_list(limit: int = 5):
    """
    Get testimonies that have been selected by admins for featuring.
    These are non-private testimonies that are:
    - is_selected=True (admin selected)
    - review_status='approved' (approved for publication)
    - Either no expiry (featured_until is null) or expiry is in the future
    
    Ordered by feature_order (lower first), then by updated_at (newest first).
    """
    now = timezone.now()
    return Testimony.objects.select_related('soul', 'user', 'mission').filter(
        is_selected=True,
        review_status=ReviewStatus.APPROVED,
    ).exclude(visibility=SubmissionVisibility.PRIVATE).filter(
        Q(featured_until__isnull=True) | Q(featured_until__gt=now)
    ).order_by('feature_order', '-updated_at', '-created_at')[:limit]


def testimony_details(testimony_id: int) -> Testimony:
   try:
         return Testimony.objects.get(id=testimony_id)
   except Testimony.DoesNotExist:
       raise NotFoundError("Testimony with ID {} does not exist".format(testimony_id))


def miracles_list(user, filters: Optional[dict] = None):
    qs = Miracle.objects.select_related('soul', 'user', 'mission').all().order_by('-updated_at', '-created_at')
    qs = _hide_others_personal(qs, user)
    if not filters:
        return qs

    return MiracleFilter(filters, queryset=qs).qs


def miracle_details(miracle_id: int) -> Miracle:
    try:
        return Miracle.objects.get(id=miracle_id)
    except Miracle.DoesNotExist:
        raise NotFoundError("Miracle with ID {} does not exist".format(miracle_id))
