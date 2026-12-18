from django.db.models import TextChoices
from django.utils.translation import gettext_lazy as _


class JourneyStage(TextChoices):
    NOT_YET_SAVED = "not_yet_saved", _("Not yet saved")
    NEW_BELIEVER = "new_believer", _("New believer")
    GROWING = "growing", _("Growing")
    GROUNDED = "grounded", _("Grounded")
    IN_A_CHURCH = "in_a_church", _("In a church")

    @classmethod
    def _missing_(cls, value):
        if value == "rooted":
            return cls.GROUNDED
        return None


class ContactOutcome(TextChoices):
    BORN_AGAIN = "born_again", _("Born again")
    ALREADY_BELIEVER = "already_believer", _("Already believer")
    NOT_YET = "not_yet", _("Not yet")


class FollowUpHealth(TextChoices):
    HEALTHY = "healthy", _("Healthy")
    DUE = "due", _("Due")
    OVERDUE = "overdue", _("Overdue")
    DORMANT = "dormant", _("Dormant")


class ProgressUpdateType(TextChoices):
    CALL = "call", _("Call")
    WHATSAPP = "whatsapp", _("WhatsApp")
    VISIT = "visit", _("Visit")
    SERVICE = "service", _("Service")
    NOTE = "note", _("Note")


class ProgressUpdateOutcome(TextChoices):
    REACHED = "reached", _("Reached")
    NO_ANSWER = "no_answer", _("No answer")
    RESCHEDULED = "rescheduled", _("Rescheduled")


class GuardianRelationship(TextChoices):
    """Guardian relationship types for minor safeguarding."""
    PARENT = "parent", _("Parent")
    LEGAL_GUARDIAN = "legal_guardian", _("Legal Guardian")
    OTHER = "other", _("Other")
