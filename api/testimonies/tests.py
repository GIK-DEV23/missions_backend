import uuid

from django.test import TestCase

from base.utils.exceptions import CustomValidationError
from souls import services as soul_services
from souls.constants import JourneyStage
from testimonies import services
from testimonies.constants import ReviewStatus, SubmissionVisibility
from users.constants import GenderType, AgeGroupCategory
from users.models import User


class ClientIdTests(TestCase):
    def _make_soul(self, client_id=None):
        user = User.objects.create_user(
            email="t-soul-{}@example.com".format(uuid.uuid4().hex[:8]),
            password="pass1234",
            username="tsoul{}".format(uuid.uuid4().hex[:8]),
        )
        return soul_services.create_soul(user, {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000001",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
            "client_id": client_id or uuid.uuid4(),
        })

    def test_create_testimony_resolves_soul_by_client_id(self):
        soul_client_id = uuid.uuid4()
        soul = self._make_soul(soul_client_id)
        testimony = services.create_testimony({
            "title": "Healed",
            "content": "Testimony content",
            "soul_client_id": soul_client_id,
        })
        self.assertEqual(testimony.soul_id, soul.id)

    def test_create_testimony_unknown_soul_client_id_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.create_testimony({
                "title": "Healed",
                "content": "Testimony content",
                "soul_client_id": uuid.uuid4(),
            })

    def test_create_miracle_resolves_soul_by_client_id(self):
        soul_client_id = uuid.uuid4()
        soul = self._make_soul(soul_client_id)
        miracle = services.create_miracle({
            "title": "Miracle",
            "content": "Miracle content",
            "soul_client_id": soul_client_id,
        })
        self.assertEqual(miracle.soul_id, soul.id)


class ReviewWorkflowTests(TestCase):
    def test_testimony_defaults_to_pending_public(self):
        testimony = services.create_testimony({"title": "T", "content": "C"})
        self.assertEqual(testimony.review_status, ReviewStatus.PENDING)
        self.assertEqual(testimony.visibility, SubmissionVisibility.PUBLIC)
        self.assertIsNone(testimony.rejection_reason)

    def test_approve_testimony_clears_prior_rejection(self):
        testimony = services.create_testimony({"title": "T", "content": "C"})
        services.reject_testimony(testimony.id, "Not appropriate")
        approved = services.approve_testimony(testimony.id)
        self.assertEqual(approved.review_status, ReviewStatus.APPROVED)
        self.assertIsNone(approved.rejection_reason)

    def test_reject_testimony_stores_reason(self):
        testimony = services.create_testimony({"title": "T", "content": "C"})
        rejected = services.reject_testimony(testimony.id, "Contains identifying details")
        self.assertEqual(rejected.review_status, ReviewStatus.REJECTED)
        self.assertEqual(rejected.rejection_reason, "Contains identifying details")

    def test_create_testimony_accepts_visibility_and_consent(self):
        testimony = services.create_testimony({
            "title": "T", "content": "C",
            "visibility": SubmissionVisibility.ANONYMOUS,
            "third_party_consent": True,
        })
        self.assertEqual(testimony.visibility, SubmissionVisibility.ANONYMOUS)
        self.assertTrue(testimony.third_party_consent)

    def test_miracle_approve_reject_mirror_testimony(self):
        miracle = services.create_miracle({"title": "M", "content": "C"})
        self.assertEqual(miracle.review_status, ReviewStatus.PENDING)
        rejected = services.reject_miracle(miracle.id, "Needs more detail")
        self.assertEqual(rejected.review_status, ReviewStatus.REJECTED)
        approved = services.approve_miracle(miracle.id)
        self.assertEqual(approved.review_status, ReviewStatus.APPROVED)
        self.assertIsNone(approved.rejection_reason)

    def test_testimony_can_link_personal_mission(self):
        from personal_missions import services as pm_services
        from personal_missions.constants import PersonalMissionType
        from users.models import User

        owner = User.objects.create_user(
            email="pm-owner@example.com", password="pass1234",
            username="pmowner", first_name="PM", last_name="Owner",
        )
        pm = pm_services.create_personal_mission(owner, {
            "name": "Street outreach", "type": PersonalMissionType.ONE_TIME,
            "start_date": "2026-01-01",
        })
        testimony = services.create_testimony({
            "title": "T", "content": "C",
            "personal_mission_id": pm.id, "is_personal": True,
        })
        self.assertEqual(testimony.personal_mission_id, pm.id)
        self.assertTrue(testimony.is_personal)


class PersonalTestimonyListTests(TestCase):
    def test_staff_list_hides_other_users_personal_testimonies(self):
        from testimonies import selectors
        from testimonies.models import Testimony
        from users.models import Role, User

        owner = User.objects.create_user(
            email="t-owner@example.com", password="pass1234", username="towner"
        )
        staff_user = User.objects.create_user(
            email="t-staff@example.com", password="pass1234", username="tstaff"
        )
        staff_role, _ = Role.objects.get_or_create(name="staff", defaults={"permissions": []})
        staff_user.roles.add(staff_role)
        personal = Testimony.objects.create(
            title="Private", content="C", user=owner, is_personal=True
        )
        official = Testimony.objects.create(
            title="Public", content="C", user=owner, is_personal=False
        )
        ids = set(selectors.testimonies_list(staff_user).values_list("id", flat=True))
        self.assertIn(official.id, ids)
        self.assertNotIn(personal.id, ids)
