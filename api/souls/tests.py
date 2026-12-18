import datetime as dt
import importlib
import json
import uuid
from types import SimpleNamespace

from django.apps import apps
from django.db import connection
from django.test import RequestFactory, TestCase

from base.utils.exceptions import CustomValidationError, NotFoundError
from souls import services
from souls.constants import JourneyStage, ContactOutcome, ProgressUpdateType, ProgressUpdateOutcome
from souls.filters import SoulFilter
from souls.models import Soul
from souls.schemas import SoulCreate, SoulOut, SoulsQuery, SoulUpdate
from users.constants import GenderType, AgeGroupCategory
from users.models import Role, User


class ClientIdTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="client_id_tester@example.com",
            password="pass1234",
            username="client_id_tester",
            first_name="Test",
            last_name="User",
        )

    def _soul_data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000001",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        }
        data.update(overrides)
        return data

    def test_create_soul_echoes_client_id(self):
        client_id = uuid.uuid4()
        soul = services.create_soul(self.user, self._soul_data(client_id=client_id))
        self.assertEqual(soul.client_id, client_id)

    def test_duplicate_client_id_rejected(self):
        client_id = uuid.uuid4()
        services.create_soul(self.user, self._soul_data(client_id=client_id))
        with self.assertRaises(CustomValidationError):
            services.create_soul(self.user, self._soul_data(phone_number="+254700000002", client_id=client_id))

    def test_progress_update_resolves_soul_by_client_id(self):
        client_id = uuid.uuid4()
        soul = services.create_soul(self.user, self._soul_data(client_id=client_id))
        progress_update = services.create_progress_update({
            "soul_client_id": client_id,
            "content": "Checked in",
            "update_date": "2026-01-05",
        })
        self.assertEqual(progress_update.soul_id, soul.id)

    def test_progress_update_prefers_soul_id_when_both_given(self):
        soul = services.create_soul(self.user, self._soul_data(client_id=uuid.uuid4()))
        other_client_id = uuid.uuid4()
        progress_update = services.create_progress_update({
            "soul_id": soul.id,
            "soul_client_id": other_client_id,
            "content": "Checked in",
            "update_date": "2026-01-05",
        })
        self.assertEqual(progress_update.soul_id, soul.id)

    def test_progress_update_requires_soul_reference(self):
        with self.assertRaises(CustomValidationError):
            services.create_progress_update({
                "content": "Checked in",
                "update_date": "2026-01-05",
            })

    def test_progress_update_unknown_client_id_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.create_progress_update({
                "soul_client_id": uuid.uuid4(),
                "content": "Checked in",
                "update_date": "2026-01-05",
            })

    def test_update_progress_update_resolves_soul_by_client_id(self):
        soul_a = services.create_soul(self.user, self._soul_data(client_id=uuid.uuid4()))
        soul_b_client_id = uuid.uuid4()
        soul_b = services.create_soul(self.user, self._soul_data(phone_number="+254700000003", client_id=soul_b_client_id))
        progress_update = services.create_progress_update({
            "soul_id": soul_a.id,
            "content": "Checked in",
            "update_date": "2026-01-05",
        })
        updated = services.update_progress_update(progress_update.id, {
            "soul_client_id": soul_b_client_id,
            "content": None,
            "update_date": None,
        })
        self.assertEqual(updated.soul_id, soul_b.id)


class JourneyStageAndContactOutcomeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="tester@example.com",
            password="pass1234",
            username="tester",
            first_name="Test",
            last_name="User",
        )

    def _soul_data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000005",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        }
        data.update(overrides)
        return data

    def test_create_soul_stores_contact_outcome(self):
        soul = services.create_soul(self.user, self._soul_data(contact_outcome=ContactOutcome.BORN_AGAIN))
        self.assertEqual(soul.contact_outcome, ContactOutcome.BORN_AGAIN)

    def test_contact_outcome_is_immutable_once_set(self):
        soul = services.create_soul(self.user, self._soul_data(contact_outcome=ContactOutcome.BORN_AGAIN))
        with self.assertRaises(CustomValidationError):
            services.update_soul(user=self.user, soul_id=soul.id, data={"contact_outcome": ContactOutcome.NOT_YET})

    def test_contact_outcome_can_be_set_later_if_previously_unset(self):
        soul = services.create_soul(self.user, self._soul_data())
        updated = services.update_soul(user=self.user, soul_id=soul.id, data={"contact_outcome": ContactOutcome.ALREADY_BELIEVER})
        self.assertEqual(updated.contact_outcome, ContactOutcome.ALREADY_BELIEVER)

    def test_contact_outcome_update_to_same_value_allowed(self):
        soul = services.create_soul(self.user, self._soul_data(contact_outcome=ContactOutcome.NOT_YET))
        updated = services.update_soul(user=self.user, soul_id=soul.id, data={"contact_outcome": ContactOutcome.NOT_YET})
        self.assertEqual(updated.contact_outcome, ContactOutcome.NOT_YET)

    def test_grounded_is_canonical_for_create_update_and_filter_inputs(self):
        for value in ("grounded", "rooted"):
            with self.subTest(value=value):
                payload = SoulCreate(
                    full_name="Jane Doe",
                    gender=GenderType.FEMALE,
                    age_group=AgeGroupCategory.ADULT,
                    status=value,
                    date_added=dt.date(2026, 1, 1),
                )
                soul = services.create_soul(self.user, payload.dict())
                self.assertEqual(SoulOut(**soul.to_dict()).status, "grounded")
                update = SoulUpdate(status=value)
                updated = services.update_soul(self.user, soul.id, update.dict(exclude_unset=True))
                self.assertEqual(updated.status, "grounded")
                query = SoulsQuery(status=value)
                matches = SoulFilter({"status": query.status}, queryset=Soul.objects.all()).qs
                self.assertIn(updated, matches)

    def test_grounded_migration_changes_existing_rooted_records(self):
        migration = importlib.import_module("souls.migrations.0016_rename_rooted_to_grounded")
        soul = services.create_soul(self.user, self._soul_data())
        Soul.objects.filter(id=soul.id).update(status="rooted")

        schema_editor = SimpleNamespace(connection=connection)
        migration.rename_rooted(apps, schema_editor)
        soul.refresh_from_db()
        self.assertEqual(soul.status, "grounded")

        migration.restore_rooted(apps, schema_editor)
        soul.refresh_from_db()
        self.assertEqual(soul.status, "rooted")

    def test_status_data_migration_maps_legacy_values(self):
        migration = importlib.import_module(
            "souls.migrations.0004_soul_contact_outcome_alter_soul_status"
        )
        soul = services.create_soul(self.user, self._soul_data())
        Soul.objects.filter(id=soul.id).update(status="active")

        class _FakeApps:
            @staticmethod
            def get_model(app_label, name):
                return Soul

        migration.migrate_status_values(_FakeApps(), None)
        soul.refresh_from_db()
        self.assertEqual(soul.status, JourneyStage.GROWING)


class SoulChurchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="church_tester@example.com",
            password="pass1234",
            username="church_tester",
            first_name="Test",
            last_name="User",
        )

    def _soul_data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000009",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        }
        data.update(overrides)
        return data

    def test_create_soul_stores_church(self):
        soul = services.create_soul(
            self.user, self._soul_data(church="Mavuno Church")
        )
        self.assertEqual(soul.church, "Mavuno Church")
        self.assertEqual(soul.to_dict()["church"], "Mavuno Church")

    def test_update_soul_edits_church(self):
        soul = services.create_soul(self.user, self._soul_data())
        self.assertIsNone(soul.church)
        updated = services.update_soul(
            user=self.user, soul_id=soul.id, data={"church": "CITAM Valley Road"}
        )
        self.assertEqual(updated.church, "CITAM Valley Road")

    def test_update_soul_can_clear_church(self):
        soul = services.create_soul(
            self.user, self._soul_data(church="Mavuno Church")
        )
        updated = services.update_soul(
            user=self.user, soul_id=soul.id, data={"church": ""}
        )
        self.assertEqual(updated.church, "")


class ProgressUpdateDetailsTests(TestCase):
    def setUp(self):
        self.author = User.objects.create_user(
            email="author@example.com",
            password="pass1234",
            username="author",
            first_name="Author",
            last_name="User",
        )
        self.soul = services.create_soul(self.author, {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000009",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        })

    def test_create_progress_update_sets_author_type_outcome(self):
        progress_update = services.create_progress_update({
            "soul_id": self.soul.id,
            "author_id": self.author.id,
            "content": "Called",
            "update_date": "2026-01-05",
            "type": ProgressUpdateType.CALL,
            "outcome": ProgressUpdateOutcome.REACHED,
        })
        self.assertEqual(progress_update.author_id, self.author.id)
        self.assertEqual(progress_update.type, ProgressUpdateType.CALL)
        self.assertEqual(progress_update.outcome, ProgressUpdateOutcome.REACHED)

    def test_create_progress_update_sets_last_contacted_at(self):
        self.assertIsNone(self.soul.last_contacted_at)
        services.create_progress_update({
            "soul_id": self.soul.id,
            "content": "Called",
            "update_date": "2026-01-05",
        })
        self.soul.refresh_from_db()
        self.assertIsNotNone(self.soul.last_contacted_at)

    def test_next_check_in_at_writes_through_to_soul_on_create(self):
        next_check_in = dt.datetime(2026, 2, 1, 9, 0, tzinfo=dt.timezone.utc)
        services.create_progress_update({
            "soul_id": self.soul.id,
            "content": "Called",
            "update_date": "2026-01-05",
            "next_check_in_at": next_check_in,
        })
        self.soul.refresh_from_db()
        self.assertEqual(self.soul.next_check_in_at, next_check_in)

    def test_next_check_in_at_writes_through_to_soul_on_update(self):
        progress_update = services.create_progress_update({
            "soul_id": self.soul.id,
            "content": "Called",
            "update_date": "2026-01-05",
        })
        next_check_in = dt.datetime(2026, 3, 1, 9, 0, tzinfo=dt.timezone.utc)
        services.update_progress_update(progress_update.id, {
            "next_check_in_at": next_check_in,
        })
        self.soul.refresh_from_db()
        self.assertEqual(self.soul.next_check_in_at, next_check_in)

    def test_delete_recomputes_last_contacted_at(self):
        first = services.create_progress_update({
            "soul_id": self.soul.id,
            "content": "First call",
            "update_date": "2026-01-01",
        })
        second = services.create_progress_update({
            "soul_id": self.soul.id,
            "content": "Second call",
            "update_date": "2026-01-05",
        })
        self.soul.refresh_from_db()
        self.assertEqual(self.soul.last_contacted_at, second.created_at)

        services.delete_progress_update(second.id)
        self.soul.refresh_from_db()
        self.assertEqual(self.soul.last_contacted_at, first.created_at)

        services.delete_progress_update(first.id)
        self.soul.refresh_from_db()
        self.assertIsNone(self.soul.last_contacted_at)


class ConsentDuplicateAndMergeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="carer@example.com",
            password="pass1234",
            username="carer",
            first_name="Carer",
            last_name="User",
        )

    def _soul_data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000020",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        }
        data.update(overrides)
        return data

    def test_consent_recorded_at_stamped_when_consent_given_on_create(self):
        soul = services.create_soul(self.user, self._soul_data(consent_given=True))
        self.assertIsNotNone(soul.consent_recorded_at)

    def test_consent_recorded_at_not_stamped_without_consent(self):
        soul = services.create_soul(self.user, self._soul_data())
        self.assertIsNone(soul.consent_recorded_at)

    def test_explicit_consent_recorded_at_respected(self):
        explicit = dt.datetime(2025, 6, 1, tzinfo=dt.timezone.utc)
        soul = services.create_soul(self.user, self._soul_data(consent_given=True, consent_recorded_at=explicit))
        self.assertEqual(soul.consent_recorded_at, explicit)

    def test_do_not_contact_at_stamped_on_update(self):
        soul = services.create_soul(self.user, self._soul_data())
        self.assertIsNone(soul.do_not_contact_at)
        updated = services.update_soul(self.user, soul.id, {"do_not_contact": True})
        self.assertIsNotNone(updated.do_not_contact_at)

    def test_second_soul_with_same_phone_flagged_as_duplicate(self):
        original = services.create_soul(self.user, self._soul_data())
        duplicate = services.create_soul(self.user, self._soul_data(first_name="Janet"))
        self.assertEqual(duplicate.possible_duplicate_of_id, original.id)
        self.assertIsNone(original.possible_duplicate_of_id)

    def test_unique_phone_not_flagged(self):
        soul = services.create_soul(self.user, self._soul_data(phone_number="+254700000021"))
        self.assertIsNone(soul.possible_duplicate_of_id)

    def test_update_resolves_location_mission_user_fks(self):
        from missions.models import Location, MissionCategory, Mission
        from missions.constants import LocationCategoryType

        location = Location.objects.create(name="Nairobi", category=LocationCategoryType.TOWN, description="Capital")
        soul = services.create_soul(self.user, self._soul_data())
        updated = services.update_soul(self.user, soul.id, {"location": location.id, "user": self.user.id})
        self.assertEqual(updated.location_id, location.id)
        self.assertEqual(updated.user_id, self.user.id)

    def test_merge_reassigns_progress_updates_and_tombstones_duplicate(self):
        original = services.create_soul(self.user, self._soul_data())
        duplicate = services.create_soul(self.user, self._soul_data(first_name="Janet"))
        pu = services.create_progress_update({
            "soul_id": duplicate.id,
            "content": "Called",
            "update_date": "2026-01-02",
        })

        survivor = services.merge_souls(self.user, duplicate.id, original.id)

        self.assertEqual(survivor.id, original.id)
        pu.refresh_from_db()
        self.assertEqual(pu.soul_id, original.id)
        duplicate.refresh_from_db()
        self.assertIsNotNone(duplicate.deleted_at)

    def test_merge_clears_survivor_possible_duplicate_of(self):
        original = services.create_soul(self.user, self._soul_data())
        duplicate = services.create_soul(self.user, self._soul_data(first_name="Janet"))
        self.assertEqual(duplicate.possible_duplicate_of_id, original.id)

        survivor = services.merge_souls(self.user, original.id, duplicate.id)
        self.assertIsNone(survivor.possible_duplicate_of_id)

    def test_merged_soul_no_longer_resolvable(self):
        from souls.selectors import get_soul

        original = services.create_soul(self.user, self._soul_data())
        duplicate = services.create_soul(self.user, self._soul_data(first_name="Janet"))
        services.merge_souls(self.user, duplicate.id, original.id)

        with self.assertRaises(NotFoundError):
            get_soul(duplicate.id)

    def test_cannot_merge_soul_into_itself(self):
        soul = services.create_soul(self.user, self._soul_data())
        with self.assertRaises(CustomValidationError):
            services.merge_souls(self.user, soul.id, soul.id)


class FullNameAndPhoneTests(TestCase):
    """Option A: create accepts a single full_name (split into first/last) and
    normalizes the phone to canonical Kenyan E.164."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="fullname_tester@example.com",
            password="pass1234",
            username="fullname_tester",
            first_name="Test",
            last_name="User",
        )

    def _data(self, **overrides):
        data = {
            "full_name": "Jane Doe",
            "phone_number": "0712345678",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        }
        data.update(overrides)
        return data

    def test_full_name_split_into_first_and_last(self):
        soul = services.create_soul(self.user, self._data(full_name="Jane Mary Doe"))
        self.assertEqual(soul.first_name, "Jane")
        self.assertEqual(soul.last_name, "Mary Doe")

    def test_single_word_full_name_allowed_with_blank_last_name(self):
        soul = services.create_soul(self.user, self._data(full_name="Jane"))
        self.assertEqual(soul.first_name, "Jane")
        self.assertEqual(soul.last_name, "")
        self.assertEqual(soul.get_full_name(), "Jane")

    def test_blank_full_name_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.create_soul(self.user, self._data(full_name="   "))

    def test_phone_normalized_from_local_zero_format(self):
        soul = services.create_soul(self.user, self._data(phone_number="0712345678"))
        self.assertEqual(str(soul.phone_number), "+254712345678")

    def test_phone_normalized_from_bare_subscriber(self):
        soul = services.create_soul(
            self.user, self._data(full_name="A B", phone_number="712345670")
        )
        self.assertEqual(str(soul.phone_number), "+254712345670")

    def test_phone_normalized_from_spaced_input(self):
        soul = services.create_soul(
            self.user, self._data(full_name="A C", phone_number="+254 712 345 671")
        )
        self.assertEqual(str(soul.phone_number), "+254712345671")

    def test_phone_accepts_01_prefix(self):
        soul = services.create_soul(
            self.user, self._data(full_name="A D", phone_number="0112345672")
        )
        self.assertEqual(str(soul.phone_number), "+254112345672")

    def test_invalid_phone_rejected(self):
        with self.assertRaises(CustomValidationError):
            services.create_soul(self.user, self._data(phone_number="6786564654645"))

    def test_backward_compatible_first_last_name(self):
        # Internal callers that still pass first_name/last_name keep working.
        soul = services.create_soul(self.user, {
            "first_name": "Legacy",
            "last_name": "Caller",
            "phone_number": "0712345699",
            "gender": GenderType.MALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
        })
        self.assertEqual(soul.first_name, "Legacy")
        self.assertEqual(str(soul.phone_number), "+254712345699")


class PersonalSoulListAndMissionLinkTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            email="owner@example.com", password="pass1234", username="owner"
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com", password="pass1234", username="staff"
        )
        staff_role, _ = Role.objects.get_or_create(name="staff", defaults={"permissions": []})
        self.staff_user.roles.add(staff_role)
        self.other = User.objects.create_user(
            email="other@example.com", password="pass1234", username="other"
        )

    def _soul_data(self, **overrides):
        data = {
            "first_name": "Jane",
            "last_name": "Doe",
            "phone_number": "+254700000081",
            "gender": GenderType.FEMALE,
            "age_group": AgeGroupCategory.ADULT,
            "status": JourneyStage.NEW_BELIEVER,
            "date_added": "2026-01-01",
            "user": self.owner.id,
        }
        data.update(overrides)
        return data

    def test_staff_list_hides_other_users_personal_souls(self):
        from souls import selectors

        personal = services.create_soul(
            self.owner, self._soul_data(is_personal=True, phone_number="+254700000082")
        )
        official = services.create_soul(
            self.owner, self._soul_data(is_personal=False, phone_number="+254700000083")
        )
        ids = set(selectors.list_souls(self.staff_user).values_list("id", flat=True))
        self.assertIn(official.id, ids)
        self.assertNotIn(personal.id, ids)

    def test_list_shows_full_phone_only_to_its_owner(self):
        from souls.api import souls_list_api

        missioner_role, _ = Role.objects.get_or_create(name="missioner_template")
        missioner_role.permissions = ["list_souls"]
        missioner_role.save(update_fields=["permissions"])
        self.owner.roles.add(missioner_role)
        staff_role = self.staff_user.roles.get(name="staff")
        staff_role.permissions = ["list_souls"]
        staff_role.save(update_fields=["permissions"])

        phone = "+254700000081"
        official = services.create_soul(self.owner, self._soul_data(phone_number=phone))
        personal = services.create_soul(
            self.owner, self._soul_data(is_personal=True, phone_number="+254700000082")
        )
        staff_soul = services.create_soul(
            self.staff_user, self._soul_data(user=self.staff_user.id, phone_number="+254700000083")
        )
        unassigned = services.create_soul(
            self.owner, self._soul_data(user=None, phone_number="+254700000084")
        )

        def list_records(viewer):
            request = RequestFactory().get("/api/souls/")
            request.user = viewer
            response = souls_list_api(request, SoulsQuery())
            self.assertEqual(response.status_code, 200)
            return {item["id"]: item for item in json.loads(response.content)["data"]}

        own_records = list_records(self.owner)
        self.assertEqual(set(own_records), {official.id, personal.id})
        self.assertEqual(own_records[official.id]["phone_number"], phone)
        self.assertFalse(own_records[official.id]["phone_number_masked"])
        self.assertEqual(own_records[personal.id]["phone_number"], "+254700000082")
        self.assertFalse(own_records[personal.id]["phone_number_masked"])

        staff_records = list_records(self.staff_user)
        self.assertNotIn(personal.id, staff_records)
        self.assertEqual(staff_records[staff_soul.id]["phone_number"], "+254700000083")
        self.assertFalse(staff_records[staff_soul.id]["phone_number_masked"])
        self.assertEqual(staff_records[official.id]["phone_number"], "+254*****0081")
        self.assertTrue(staff_records[official.id]["phone_number_masked"])
        self.assertTrue(staff_records[unassigned.id]["phone_number_masked"])

    def test_list_phone_full_for_view_soul_phone_holder_only(self):
        from souls.api import souls_list_api

        phone = "+254700000091"
        soul = services.create_soul(self.owner, self._soul_data(phone_number=phone))
        staff_role = self.staff_user.roles.get(name="staff")
        staff_role.permissions = ["list_souls"]
        staff_role.save(update_fields=["permissions"])

        def phone_seen_by(viewer):
            request = RequestFactory().get("/api/souls/")
            request.user = viewer
            response = souls_list_api(request, SoulsQuery())
            self.assertEqual(response.status_code, 200)
            record = {i["id"]: i for i in json.loads(response.content)["data"]}[soul.id]
            return record["phone_number"], record["phone_number_masked"]

        self.assertEqual(phone_seen_by(self.staff_user), ("+254*****0091", True))

        staff_role.permissions = ["list_souls", "view_soul_phone"]
        staff_role.save(update_fields=["permissions"])
        self.assertEqual(phone_seen_by(self.staff_user), (phone, False))

    def test_staff_cannot_filter_back_to_others_personal_souls(self):
        from souls import selectors

        personal = services.create_soul(
            self.owner, self._soul_data(is_personal=True, phone_number="+254700000084")
        )
        ids = set(
            selectors.list_souls(self.staff_user, filters={"is_personal": True}).values_list(
                "id", flat=True
            )
        )
        self.assertNotIn(personal.id, ids)

    def test_cannot_attach_soul_to_another_users_personal_mission(self):
        from personal_missions import services as pm_services
        from personal_missions.constants import PersonalMissionType, PersonalMissionRhythm

        other_pm = pm_services.create_personal_mission(
            self.other,
            {
                "name": "Other mission",
                "type": PersonalMissionType.ONGOING,
                "start_date": "2026-01-01",
                "rhythm": PersonalMissionRhythm.WEEKLY,
                "rhythm_day": 6,
            },
        )
        with self.assertRaises(NotFoundError):
            services.create_soul(
                self.owner, self._soul_data(personal_mission=other_pm.id)
            )


class SoulListMissionAndFollowUpFilterTests(TestCase):
    """`?mission=<id>` and `?follow_up_health=<bucket>` narrow the list and compose."""

    def setUp(self):
        from django.utils import timezone
        from missions.models import Mission, MissionCategory

        self.admin = User.objects.create_superuser(
            email="filter_admin@example.com", password="pass1234", username="filter_admin"
        )
        category = MissionCategory.objects.create(name="Outreach")
        today = timezone.now().date()
        self.mission_a, self.mission_b = [
            Mission.objects.create(
                title=title, description="d", category=category,
                start_date=today, end_date=today,
            )
            for title in ("A", "B")
        ]
        # (mission, days since last contact) -> expected health with default 7/14/60 thresholds
        spec = {
            "healthy_a": (self.mission_a, 1),
            "due_a": (self.mission_a, 8),
            "overdue_b": (self.mission_b, 20),
            "dormant_b": (self.mission_b, 90),
        }
        self.souls = {}
        for i, (name, (mission, days)) in enumerate(spec.items()):
            soul = services.create_soul(self.admin, {
                "first_name": name, "last_name": "Test",
                "phone_number": "+25470000{:04d}".format(100 + i),
                "gender": GenderType.FEMALE, "age_group": AgeGroupCategory.ADULT,
                "status": JourneyStage.NEW_BELIEVER, "date_added": "2026-01-01",
                "mission": mission.id, "user": self.admin.id,
            })
            Soul.objects.filter(id=soul.id).update(
                last_contacted_at=timezone.now() - dt.timedelta(days=days)
            )
            self.souls[name] = soul.id

    def _list_ids(self, **query):
        from souls.api import souls_list_api

        request = RequestFactory().get("/api/souls/")
        request.user = self.admin
        response = souls_list_api(request, SoulsQuery(**query))
        self.assertEqual(response.status_code, 200)
        return {item["id"] for item in json.loads(response.content)["data"]}

    def test_no_filter_returns_all(self):
        self.assertEqual(self._list_ids(), set(self.souls.values()))

    def test_mission_filter_narrows(self):
        self.assertEqual(
            self._list_ids(mission=self.mission_a.id),
            {self.souls["healthy_a"], self.souls["due_a"]},
        )

    def test_follow_up_health_filter_narrows_each_bucket(self):
        for bucket, name in [("healthy", "healthy_a"), ("due", "due_a"),
                             ("overdue", "overdue_b"), ("dormant", "dormant_b")]:
            self.assertEqual(self._list_ids(follow_up_health=bucket), {self.souls[name]}, bucket)

    def test_filters_compose(self):
        self.assertEqual(
            self._list_ids(mission=self.mission_b.id, follow_up_health="dormant"),
            {self.souls["dormant_b"]},
        )
        self.assertEqual(self._list_ids(mission=self.mission_a.id, follow_up_health="dormant"), set())
