import datetime
import json
import tempfile
import uuid
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart

from authentication.utils import get_auth_for_user
from base.utils.exceptions import CustomValidationError
from missions import selectors, services
from missions.constants import LocationCategoryType, MissionStatusType, PaymentTiming
from missions.models import Location, MissionCategory, Mission
from users.constants import GenderType
from users.models import User


class ClientIdTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="staffer@example.com",
            password="pass1234",
            username="staffer",
            first_name="Staff",
            last_name="User",
        )
        self.location = Location.objects.create(
            name="Nairobi",
            category=LocationCategoryType.TOWN,
            description="Capital",
        )
        self.category = MissionCategory.objects.create(name="Outreach")
        self.mission = Mission.objects.create(
            title="Nairobi Outreach",
            description="Desc",
            category=self.category,
            location=self.location,
            start_date=datetime.date(2026, 3, 1),
            end_date=datetime.date(2026, 3, 1),
        )

    def test_create_mission_stores_client_id(self):
        client_id = uuid.uuid4()
        mission = services.create_mission(
            title="Kisumu Outreach",
            description="Desc",
            category_id=self.category.id,
            location_id=self.location.id,
            start_date=datetime.date(2026, 4, 1),
            end_date=datetime.date(2026, 4, 1),
            user=None,
            client_id=client_id,
        )
        self.assertEqual(mission.client_id, client_id)

    def test_create_mission_participant_stores_client_id(self):
        client_id = uuid.uuid4()
        participant = services.create_mission_participant(
            mission_id=self.mission.id,
            travelling_from="Mombasa",
            days_of_attendance=[{"day": 1, "day_date": datetime.date(2026, 3, 1)}],
            gender=GenderType.MALE,
            full_name="John Doe",
            phone_number="+254700000010",
            diet_advisory="",
            client_id=client_id,
        )
        self.assertEqual(participant.client_id, client_id)

    def test_duplicate_participant_gives_friendly_message(self):
        kwargs = dict(
            mission_id=self.mission.id,
            travelling_from="Mombasa",
            days_of_attendance=[{"day": 1, "day_date": datetime.date(2026, 3, 1)}],
            gender=GenderType.MALE,
            full_name="John Doe",
            phone_number="+254700000010",
            diet_advisory="",
        )
        services.create_mission_participant(**kwargs)
        with self.assertRaises(CustomValidationError) as ctx:
            services.create_mission_participant(**kwargs)
        self.assertIn("already exists", str(ctx.exception.errors))

    def test_create_mission_participant_stores_payment_timing(self):
        participant = services.create_mission_participant(
            mission_id=self.mission.id,
            travelling_from="Mombasa",
            days_of_attendance=[{"day": 1, "day_date": datetime.date(2026, 3, 1)}],
            gender=GenderType.MALE,
            full_name="Jane Roe",
            phone_number="+254700000011",
            diet_advisory="",
            payment_timing=PaymentTiming.PAY_LATER,
        )
        self.assertEqual(participant.payment_timing, PaymentTiming.PAY_LATER)

    def test_update_mission_participant_changes_payment_timing(self):
        participant = services.create_mission_participant(
            mission_id=self.mission.id,
            travelling_from="Mombasa",
            days_of_attendance=[{"day": 1, "day_date": datetime.date(2026, 3, 1)}],
            gender=GenderType.MALE,
            full_name="Jane Roe",
            phone_number="+254700000012",
            diet_advisory="",
        )
        self.assertIsNone(participant.payment_timing)
        updated = services.update_mission_participant(
            user=self.user, update_dict={"payment_timing": PaymentTiming.ON_ARRIVAL}, participant_id=participant.id
        )
        self.assertEqual(updated.payment_timing, PaymentTiming.ON_ARRIVAL)


GEO_TREE = [
    {"code": "047", "name": "Nairobi", "children": [
        {"code": "K1", "name": "Westlands", "children": [
            {"code": "W1", "name": "Kitisuru"},
            {"code": "W2", "name": "Parklands"},
        ]},
    ]},
    {"code": "022", "name": "Kiambu", "children": [
        {"code": "K2", "name": "Thika Town", "children": [{"code": "W3", "name": "Township"}]},
    ]},
]


class SeedLocationsTests(TestCase):
    def _seed(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(GEO_TREE, fh)
        out = StringIO()
        call_command("seed_locations", file=fh.name, stdout=out)
        return out.getvalue()

    def test_seed_links_levels_and_is_idempotent(self):
        first = self._seed()
        self.assertEqual(Location.objects.count(), 7)
        self.assertIn("Total: created 7, skipped 0", first)
        ward = Location.objects.get(name="Kitisuru")
        self.assertEqual(ward.category, LocationCategoryType.WARD)
        self.assertEqual(ward.parent_location.name, "Westlands")
        self.assertEqual(ward.parent_location.category, LocationCategoryType.CONSTITUENCY)
        self.assertEqual(ward.parent_location.parent_location.name, "Nairobi")
        self.assertIsNone(ward.local_name)

        second = self._seed()
        self.assertEqual(Location.objects.count(), 7)
        self.assertIn("Total: created 0, skipped 7", second)

    def test_reseed_keeps_admin_local_name(self):
        self._seed()
        Location.objects.filter(name="Kitisuru").update(local_name="Kitisuru Estate")
        self._seed()
        self.assertEqual(Location.objects.get(name="Kitisuru").local_name, "Kitisuru Estate")


class LocationSearchTests(TestCase):
    def setUp(self):
        self.nairobi = Location.objects.create(name="Nairobi", category=LocationCategoryType.COUNTY)
        self.kiambu = Location.objects.create(name="Kiambu", category=LocationCategoryType.COUNTY)
        self.westlands = Location.objects.create(
            name="Westlands", local_name="Westie", category=LocationCategoryType.CONSTITUENCY,
            parent_location=self.nairobi,
        )
        self.thika = Location.objects.create(
            name="Thika Town", category=LocationCategoryType.CONSTITUENCY, parent_location=self.kiambu,
        )

    def names(self, **kwargs):
        return sorted(selectors.locations_search(**kwargs).values_list("name", flat=True))

    def test_q_matches_name_and_local_name_case_insensitively(self):
        self.assertEqual(self.names(q="nairo"), ["Nairobi"])
        self.assertEqual(self.names(q="WESTIE"), ["Westlands"])
        self.assertEqual(self.names(q="  "), ["Kiambu", "Nairobi", "Thika Town", "Westlands"])

    def test_category_and_parent_narrow_results(self):
        self.assertEqual(self.names(category="county"), ["Kiambu", "Nairobi"])
        self.assertEqual(self.names(parent_location_id=self.kiambu.id), ["Thika Town"])
        self.assertEqual(self.names(q="t", category="constituency", parent_location_id=self.nairobi.id), ["Westlands"])


class LocationOptionalFieldsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="loc@example.com", password="pass1234", username="loc", first_name="L", last_name="U",
        )

    def test_create_with_local_name_and_no_description(self):
        parent = Location.objects.create(name="Nairobi", category=LocationCategoryType.COUNTRY)
        location = services.create_location(
            user=self.user, name="Kasarani", category=LocationCategoryType.TOWN,
            local_name="Kasa", parent_location_id=parent.id, description="",
        )
        self.assertEqual(location.local_name, "Kasa")
        self.assertEqual(location.to_dict()["local_name"], "Kasa")
        self.assertFalse(location.description)


class UpdateMissionApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="admin@example.com",
            password="pass1234",
            username="admin",
            first_name="Admin",
            last_name="User",
            is_superuser=True,
        )
        token = get_auth_for_user(self.user)["access_token"]
        self.auth = {"HTTP_AUTHORIZATION": "Bearer {}".format(token)}
        self.location = Location.objects.create(
            name="Kisiiki", category=LocationCategoryType.TOWN, description="Town",
        )
        self.category = MissionCategory.objects.create(name="Gospel Invasions")
        self.mission = Mission.objects.create(
            title="Kisiiki JIA Gospel Invasion",
            description="Kisiiki JIA Gospel Invasion",
            category=self.category,
            location=self.location,
            start_date=datetime.date(2026, 12, 16),
            end_date=datetime.date(2026, 12, 20),
            status=MissionStatusType.PLANNING,
            partnering_organization=["Deliverance Church Kisiiki"],
        )

    def _url(self):
        return "/api/missions/{}/update/".format(self.mission.id)

    def test_json_sets_status_to_active(self):
        res = self.client.patch(
            self._url(),
            data=json.dumps({"status": "active"}),
            content_type="application/json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["status"], "active")
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, MissionStatusType.ACTIVE)

    def test_multipart_sets_status_to_active(self):
        res = self.client.patch(
            self._url(),
            data=encode_multipart(BOUNDARY, {
                "title": self.mission.title,
                "description": self.mission.description,
                "category_id": str(self.category.id),
                "location_id": str(self.location.id),
                "start_date": "2026-12-16",
                "end_date": "2026-12-20",
                "status": "active",
                "partnering_organization": "Deliverance Church Kisiiki",
            }),
            content_type=MULTIPART_CONTENT,
            **self.auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["status"], "active")
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, MissionStatusType.ACTIVE)
        self.assertEqual(self.mission.partnering_organization, ["Deliverance Church Kisiiki"])

    def test_multipart_status_only_leaves_other_fields(self):
        res = self.client.patch(
            self._url(),
            data=encode_multipart(BOUNDARY, {"status": "active"}),
            content_type=MULTIPART_CONTENT,
            **self.auth,
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.mission.refresh_from_db()
        self.assertEqual(self.mission.status, MissionStatusType.ACTIVE)
        self.assertEqual(self.mission.title, "Kisiiki JIA Gospel Invasion")
        self.assertEqual(self.mission.partnering_organization, ["Deliverance Church Kisiiki"])


class SystemAnalyticsApiTests(TestCase):
    """The overview groups soul totals by period; the response schema must match."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="stats@example.com",
            password="pass1234",
            username="stats",
            first_name="Stats",
            last_name="User",
            is_superuser=True,
        )
        token = get_auth_for_user(self.user)["access_token"]
        self.auth = {"HTTP_AUTHORIZATION": "Bearer {}".format(token)}

    def test_overview_returns_period_summary(self):
        res = self.client.get(
            "/api/missions/analytics/overview/?year=2026", **self.auth
        )
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(body["year"], 2026)
        for period in ("this_month", "last_3_months", "last_6_months",
                       "last_8_months", "this_year"):
            self.assertIn(period, body["summary"])
            totals = body["summary"][period]
            for key in ("total_souls", "born_again", "in_follow_up"):
                self.assertIsInstance(totals[key], int)
            self.assertIsInstance(totals["age_group_breakdown"], list)

    def test_overview_requires_login(self):
        res = self.client.get("/api/missions/analytics/overview/?year=2026")
        self.assertEqual(res.status_code, 401)
