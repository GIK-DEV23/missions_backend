from typing import Optional, Dict, Any

from django.db import models

from base.utils.exceptions import CustomValidationError, NotFoundError
from base.utils.helpers import apply_sorting
from django.db.models import Count, OuterRef, Q, Subquery
from django.db.models.functions import Coalesce
from missions.constants import EventType
from missions.filters import LocationFilter, MissionFilter, MissionJIAFilter, ReportsFilter, MissionGalleryFilter
from missions.models import MissionCategory, Location, Mission, MissionJIAParticipant, Report, MissionGallery

from souls.constants import JourneyStage


def location_details(location_id: int) -> Location:
    """
    Get details of a location by ID.

    Args:
        location_id: ID of the location.

    Returns:
        Location instance or None if not found.
    """
    try:
        return Location.objects.get(id=location_id)
    except Location.DoesNotExist:
        raise NotFoundError("Location with the given ID does not exist.")


def locations_list(filters: Optional[Dict[str, Any]] = None) -> models.QuerySet:
    """
    List locations with optional filters.

    Args:
        filters: Optional dictionary of filters.

    Returns:
        QuerySet of Location instances.
    """
    qs = Location.objects.all().select_related('parent_location').order_by('name')
    return LocationFilter(filters, qs).qs if filters else qs


def locations_search(
    q: Optional[str] = None,
    category: Optional[str] = None,
    parent_location_id: Optional[int] = None,
) -> models.QuerySet:
    """
    Search locations by name or local name (case-insensitive substring),
    optionally narrowed by category and parent. Backs the parent-location dropdown.
    """
    qs = Location.objects.all().select_related('parent_location').order_by('name', 'id')
    if q and q.strip():
        term = q.strip()
        qs = qs.filter(models.Q(name__icontains=term) | models.Q(local_name__icontains=term))
    if category:
        qs = qs.filter(category__iexact=category)
    if parent_location_id is not None:
        qs = qs.filter(parent_location_id=parent_location_id)
    return qs


def mission_category_details(category_id: int) -> Optional[MissionCategory]:
    """
    Get details of a mission category by ID.

    Args:
        category_id: ID of the category.

    Returns:
        MissionCategory instance or None if not found.
    """
    try:
        return MissionCategory.objects.get(id=category_id)
    except MissionCategory.DoesNotExist:
        raise NotFoundError("MissionCategory with the given ID does not exist.")


def mission_categories_list(search: Optional[str] = None, event_type: Optional[EventType] = None) -> models.QuerySet:
    """
    List mission categories with optional filters.

    Args:
        search: Optional dictionary.
        event_type: Optional EventType to filter by.

    Returns:
        QuerySet of MissionCategory instances.
    """
    qs = MissionCategory.objects.all().order_by('name')
    if search:
        qs.filter(name__icontains=search)
    if event_type:
        qs = qs.filter(event_type=event_type.value)
    return qs


def _mission_counts(qs):
    """Soul and participant counts as one subquery each.

    Two Count()s over different relations in one query join both tables and
    multiply each other's rows (a mission with 3 participants counted every
    soul 3 times). A correlated subquery per count keeps each one exact.
    """
    def count_of(model, **filters):
        return Coalesce(
            Subquery(
                model.objects.filter(mission_id=OuterRef("pk"), **filters)
                .order_by().values("mission_id").annotate(c=Count("pk")).values("c")[:1]
            ),
            0,
        )
    from souls.models import Soul
    return qs.annotate(
        souls_won_count=count_of(Soul, status=JourneyStage.NEW_BELIEVER),
        souls_followup_count=count_of(Soul, status=JourneyStage.GROWING),
        participants_count_annotated=count_of(MissionJIAParticipant, is_archived=False),
    )


def mission_details(mission_id: int) -> Mission:
    """
    Get details of a mission by ID.

    Args:
        mission_id: ID of the mission.

    Returns:
        Mission instance or None if not found.
    """
    error_message = "Mission with the given ID does not exist."
    try:
        mission = (
            _mission_counts(Mission.objects.select_related("category", "location", "created_by"))
            .get(id=mission_id)
        )

        if mission.is_archived:
            raise CustomValidationError(error_message)

        return mission
    except Mission.DoesNotExist:
        raise CustomValidationError(error_message)


def missions_list(filters: Optional[Dict[str, Any]] = None) -> models.QuerySet:
    """
    List missions with optional filters.

    Args:
        filters: Optional dictionary of filters.

    Returns:
        QuerySet of Mission instances.
    """
    qs = (
        _mission_counts(
            Mission.objects
            .filter(is_archived=False)
            .select_related('category', 'location', 'created_by')
        )
        .order_by('-start_date')
    )

    if filters:
        if 'status' in filters and filters['status'] is not None:
            filters['status'] = filters['status'].value

    return MissionFilter(filters, qs).qs if filters else qs


def mission_participant_details(participant_id: int) -> MissionJIAParticipant:
    """
    Get details of a mission participant by ID.

    Args:
        participant_id: ID of the participant.

    Returns:
        MissionJIAParticipant instance or None if not found.
    """
    error_message = "Mission participant with the given ID does not exist."
    try:
        mission = MissionJIAParticipant.objects.get(id=participant_id)
        if mission.is_archived:
            raise CustomValidationError(error_message)
        return mission
    except MissionJIAParticipant.DoesNotExist:
        raise CustomValidationError(error_message)


def mission_participants_list(
    mission_id: int,
    filters: Optional[Dict[str, Any]] = None,
    sort_by: str = 'created_at',
    is_desc: bool = True
) -> models.QuerySet:
    """
    List mission participants with optional filters.

    Args:
        mission_id: ID of the mission to filter by.
        filters: Optional dictionary of filters.
        sort_by: Optional field to sort by. Defaults to 'created_at'.
        is_desc: Optional boolean to indicate descending order. Defaults to True.

    Returns:
        QuerySet of MissionJIAParticipant instances.
    """
    qs = MissionJIAParticipant.objects.filter(mission__id=mission_id).select_related('mission', 'user')
    qs = apply_sorting(
        qs,
        sort_by=sort_by,
        is_desc=is_desc,
        allowed_fields=['created_at', 'full_name', 'phone_number', 'travelling_from']
    )
    print("JIA Filters:", filters)

    if filters:
        # Convert enum to its string value
        if 'gender' in filters and filters['gender'] is not None:
            filters['gender'] = filters['gender'].value

    return MissionJIAFilter(filters, qs).qs if filters else qs


def report_details(report_id: int) -> Report:
    """
    Get details of a report by ID.

    Args:
        report_id: ID of the report.

    Returns:
        Report instance or None if not found.
    """
    error_message = "Report with the given ID does not exist."
    try:
        report = Report.objects.get(id=report_id)
        if report.is_archived:
            raise CustomValidationError(error_message)
        return report
    except Report.DoesNotExist:
        raise CustomValidationError(error_message)


def reports_list(
        filters: Optional[Dict[str, Any]] = None,
        sort_by: str = 'created_at',
        is_desc: bool = True
) -> models.QuerySet:
    """
    List reports with optional filters.

    Args:
        filters: Optional dictionary of filters.
        sort_by: Optional field to sort by. Defaults to 'created_at'.
        is_desc: Optional boolean to indicate descending order. Defaults to True.

    Returns:
        QuerySet of Report instances.
    """
    qs = Report.objects.filter(is_archived=True).select_related('mission', 'created_by')
    qs = apply_sorting(
        qs,
        sort_by=sort_by,
        is_desc=is_desc,
        allowed_fields=['created_at', 'title']
    )
    return ReportsFilter(filters, qs).qs if filters else qs


def gallery_image_details(image_id: int) -> MissionGallery:
    """
    Get details of a gallery image by ID.

    Args:
        image_id: ID of the gallery image.

    Returns:
        MissionGallery instance or None if not found.
    """
    try:
        return MissionGallery.objects.get(id=image_id)
    except MissionGallery.DoesNotExist:
        raise NotFoundError("MissionGallery with the given ID does not exist.")


def gallery_images_list(
    filters: Optional[Dict[str, Any]] = None,
    sort_by: str = 'created_at',
    is_desc: bool = True
) -> models.QuerySet:
    """
    List gallery images with optional mission filter.

    Args:
        mission_id: Optional ID of the mission to filter by.
        sort_by: Optional field to sort by. Defaults to 'created_at'.
        is_desc: Optional boolean to indicate descending order. Defaults to True.

    Returns:
        QuerySet of MissionGallery instances.
    """
    qs = MissionGallery.objects.all().select_related('mission', 'uploaded_by')
    qs = apply_sorting(
        qs,
        sort_by=sort_by,
        is_desc=is_desc,
        allowed_fields=['created_at', 'title']
    )
    return MissionGalleryFilter(filters, qs).qs if filters else qs


def get_user_registration_for_mission(user_id: int, mission_id: int) -> Optional[MissionJIAParticipant]:
    """
    Get the current user's registration for a specific mission.

    Args:
        user_id: ID of the user.
        mission_id: ID of the mission.

    Returns:
        MissionJIAParticipant instance or None if not found.
    """
    try:
        return MissionJIAParticipant.objects.get(
            user_id=user_id,
            mission_id=mission_id,
            is_archived=False
        )
    except MissionJIAParticipant.DoesNotExist:
        return None
