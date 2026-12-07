import datetime
import uuid
from enum import Enum
from typing import Optional

from ninja import Schema

from base.schemas import BaseQuery, FilterQuery, BaseOut
from souls.constants import JourneyStage, ContactOutcome, FollowUpHealth, ProgressUpdateType, ProgressUpdateOutcome, GuardianRelationship
from users.constants import GenderType, AgeGroupCategory


class AgeGroupEnum(str, Enum):
    CHILD = '0-12'
    TEEN = '13-17'
    YOUNG_ADULT = '18-24'
    ADULT = '25-39'
    MATURE_ADULT = '40-59'
    SENIOR = '60+'


class SoulsListByEnum(str, Enum):
    UPLOADED_AT = 'uploaded_at'
    FIRST_NAME = 'first_name'
    PHONE_NUMBER = 'phone_number'
    DATE_ADDED = 'date_added'
    NEXT_CHECK_IN_AT = 'next_check_in_at'
    LAST_CONTACTED_AT = 'last_contacted_at'


class SoulsQuery(BaseQuery):
    """Schema for querying souls with pagination."""
    is_personal: Optional[bool] = None
    mission: Optional[int] = None
    gender: Optional[GenderType] = None
    age_group: Optional[AgeGroupCategory] = None
    location: Optional[int] = None
    status: Optional[JourneyStage] = None
    follow_up_health: Optional[FollowUpHealth] = None
    search: Optional[str] = None
    created_before: Optional[datetime.date] = None
    created_after: Optional[datetime.date] = None
    user: Optional[int] = None
    sort_by: Optional[SoulsListByEnum] = None
    is_desc: Optional[bool] = True
    minors_without_consent: Optional[bool] = None  # BR-4: filter for compliance report


class SoulCreate(Schema):
    """Schema for creating a soul.

    Accepts a single ``full_name`` (split server-side into first/last name),
    matching the mobile app's single name field.

    phone_number is optional for minors (age groups 0-12 and 13-17) per
    child-safety data minimisation policy -- contact should go through
    guardians, not minors directly.
    """
    client_id: Optional[uuid.UUID] = None
    full_name: str
    phone_number: Optional[str] = None
    gender: GenderType
    age_group: AgeGroupCategory
    location: Optional[int] = None
    status: JourneyStage
    contact_outcome: Optional[ContactOutcome] = None
    date_added: Optional[datetime.date] = None
    mission: Optional[int] = None
    personal_mission: Optional[int] = None
    personal_mission_client_id: Optional[uuid.UUID] = None
    is_personal: bool = False
    user: Optional[int] = None
    description: Optional[str] = None
    church: Optional[str] = None
    consent_given: bool = False
    consent_recorded_at: Optional[datetime.datetime] = None
    do_not_contact: bool = False
    do_not_contact_at: Optional[datetime.datetime] = None
    # Guardian consent fields for minors (age_group in {0-12, 13-17})
    guardian_name: Optional[str] = None
    guardian_relationship: Optional[GuardianRelationship] = None
    guardian_consent_given: bool = False
    guardian_consent_date: Optional[datetime.datetime] = None
    guardian_phone: Optional[str] = None


class SoulUpdate(Schema):
    """Schema for updating a soul."""
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone_number: Optional[str] = None
    gender: Optional[GenderType] = None
    age_group: Optional[AgeGroupCategory] = None
    location: Optional[int] = None
    status: Optional[JourneyStage] = None
    contact_outcome: Optional[ContactOutcome] = None
    date_added: Optional[datetime.date] = None
    mission: Optional[int] = None
    personal_mission: Optional[int] = None
    personal_mission_client_id: Optional[uuid.UUID] = None
    is_personal: Optional[bool] = None
    user: Optional[int] = None
    description: Optional[str] = None
    church: Optional[str] = None
    consent_given: Optional[bool] = None
    consent_recorded_at: Optional[datetime.datetime] = None
    do_not_contact: Optional[bool] = None
    do_not_contact_at: Optional[datetime.datetime] = None
    # Guardian consent fields for minors
    guardian_name: Optional[str] = None
    guardian_relationship: Optional[GuardianRelationship] = None
    guardian_consent_given: Optional[bool] = None
    guardian_consent_date: Optional[datetime.datetime] = None
    guardian_phone: Optional[str] = None

class ProgressUpdateSummary(BaseOut):
    """Schema for progress update output."""
    content: str
    update_date: datetime.date


class SoulUploadIn(Schema):
    mission_id: int
    location_id: int


class SoulOut(BaseOut):
    """Schema for soul output."""
    client_id: Optional[str] = None
    first_name: str
    last_name: str
    phone_number: Optional[str] = None
    phone_number_masked: bool = False  # Indicates if phone_number is masked
    gender: str
    age_group: str
    location_id: Optional[int] = None
    location_name: Optional[str] = None
    status: str
    contact_outcome: Optional[str] = None
    date_added: datetime.date
    mission_id: Optional[int] = None
    mission_title: Optional[str] = None
    personal_mission_id: Optional[int] = None
    personal_mission_client_id: Optional[str] = None
    is_personal: bool = False
    user_id: Optional[int] = None
    user_full_name: Optional[str] = None
    soul_full_name: str
    description: Optional[str] = None
    church: Optional[str] = None
    next_check_in_at: Optional[str] = None
    last_contacted_at: Optional[str] = None
    follow_up_health: Optional[str] = None
    consent_given: bool = False
    consent_recorded_at: Optional[str] = None
    do_not_contact: bool = False
    do_not_contact_at: Optional[str] = None
    possible_duplicate_of: Optional[int] = None
    # Guardian consent fields for minors
    guardian_name: Optional[str] = None
    guardian_relationship: Optional[str] = None
    guardian_consent_given: bool = False
    guardian_consent_date: Optional[str] = None
    guardian_phone: Optional[str] = None


class PhoneRevealOut(Schema):
    """Schema for revealing unmasked phone numbers."""
    soul_id: int
    phone_number: Optional[str] = None
    guardian_phone: Optional[str] = None


class SoulMergeIn(Schema):
    """Schema for merging a duplicate soul into another."""
    into_id: int


class SoulDetailsOut(SoulOut):
    """Schema for detailed soul output."""
    latest_progress_update: Optional[ProgressUpdateSummary] = None
    initial_progress_update: Optional[ProgressUpdateSummary] = None


class ProgressUpdateCreate(Schema):
    """Schema for creating a progress update."""
    client_id: Optional[uuid.UUID] = None
    soul_id: Optional[int] = None
    soul_client_id: Optional[uuid.UUID] = None
    author_id: Optional[int] = None
    content: str
    update_date: Optional[datetime.date] = None
    type: Optional[ProgressUpdateType] = None
    outcome: Optional[ProgressUpdateOutcome] = None
    next_check_in_at: Optional[datetime.datetime] = None


class ProgressUpdateOut(BaseOut):
    """Schema for progress update output."""
    client_id: Optional[str] = None
    soul_id: int
    author_id: Optional[int] = None
    author_full_name: Optional[str] = None
    content: str
    update_date: datetime.date
    type: Optional[str] = None
    outcome: Optional[str] = None
    next_check_in_at: Optional[str] = None
    soul_full_name: Optional[str] = None


class ProgressUpdateQuery(BaseQuery):
    """Schema for querying progress updates with pagination."""
    soul_id: Optional[int] = None
    is_desc: Optional[bool] = True


class SoulAssignmentOut(BaseOut):
    soul_id: int
    soul_full_name: str
    user_id: int
    user_full_name: str
    assigned_by_id: Optional[int] = None
    assigned_by_full_name: Optional[str] = None
    is_active: bool
    notes: str


class SoulAssignmentCreate(Schema):
    soul_id: int
    user_id: int
    notes: Optional[str] = ""


class SoulAssignmentUpdate(Schema):
    is_active: Optional[bool] = None
    notes: Optional[str] = None
