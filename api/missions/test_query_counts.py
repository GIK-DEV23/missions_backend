"""
Query-count guard for the API's read endpoints.

Seeds the same data at two sizes and calls each GET endpoint as an admin.
A request's query count must not grow with the number of rows: if it does,
something runs a query per row (an N+1). Run:

    python manage.py test missions.test_query_counts -v 2
"""
import collections
import datetime
import decimal
import re

from django.db import connection, models
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from authentication.utils import get_auth_for_user
from missions.models import (
    Location, Mission, MissionCategory, MissionGallery, MissionJIAParticipant, Report,
)
from moderation.models import ContentReport
from notifications.models import Notification
from personal_missions.models import PersonalMission, PersonalMissionSession
from souls.models import ProgressUpdate, Soul, SoulAssignment
from testimonies.models import Miracle, Testimony
from audit_logs.models import AuditLog
from users.models import Role, User


def make(model, **given):
    """Create a row, filling every required field the caller left out."""
    for field in model._meta.concrete_fields:
        if (field.primary_key or field.name in given or field.null or field.has_default()
                or getattr(field, "auto_now", False) or getattr(field, "auto_now_add", False)):
            continue
        if field.is_relation:
            continue
        if field.choices:
            given[field.name] = field.choices[0][0]
        elif isinstance(field, models.DateTimeField):
            given[field.name] = timezone.now()
        elif isinstance(field, models.DateField):
            given[field.name] = datetime.date(2026, 12, 1)
        elif isinstance(field, models.DecimalField):
            given[field.name] = decimal.Decimal("1")
        elif isinstance(field, (models.IntegerField, models.FloatField)):
            given[field.name] = 1
        elif isinstance(field, models.BooleanField):
            given[field.name] = False
        elif isinstance(field, models.FileField):
            given[field.name] = "x.jpg"
        elif isinstance(field, models.JSONField):
            given[field.name] = {}
        else:
            given[field.name] = "x{}".format(model.objects.count())
    return model.objects.create(**given)


class EndpointQueryCountTests(TestCase):
    SMALL, LARGE = 2, 8

    ENDPOINTS = [
        "/api/missions/",
        "/api/missions/my-registrations/",
        "/api/missions/locations/",
        "/api/missions/locations/search/",
        "/api/missions/categories/",
        "/api/missions/{mission}/",
        "/api/missions/{mission}/public/",
        "/api/missions/{mission}/participants/",
        "/api/missions/reports/",
        "/api/missions/gallery/images/",
        "/api/missions/analytics/overview/?year=2026",
        "/api/missions/analytics/{mission}/",
        "/api/souls/",
        "/api/souls/stats/",
        "/api/souls/progress_updates/",
        "/api/souls/{soul}/",
        "/api/souls/{soul}/activity/",
        "/api/souls/{soul}/assignments/",
        "/api/testimonies/",
        "/api/testimonies/featured/",
        "/api/testimonies/miracles/",
        "/api/notifications/",
        "/api/personal-missions/",
        "/api/moderation/reports/",
        "/api/moderation/stats/",
        "/api/audit_logs/",
        "/api/users/",
        "/api/users/roles/",
        "/api/users/me/",
        "/api/users/me/stats/",
    ]

    # Known per-row work, documented in docs/performance-review.md:
    # each report loads the reported row (one of four tables) for its preview.
    KNOWN_PER_ROW = {"/api/moderation/reports/"}

    def setUp(self):
        self.admin = User.objects.create_user(
            email="perf@example.com", password="x", username="perf",
            first_name="P", last_name="F", is_superuser=True,
        )
        self.auth = {"HTTP_AUTHORIZATION": "Bearer " + get_auth_for_user(self.admin)["access_token"]}
        self.category = make(MissionCategory)
        self.ids = {}
        self.last_sql = {}

    def seed(self, n):
        for i in range(n):
            role = make(Role)
            user = make(User, email="u{}-{}@x.com".format(n, i), username="u{}-{}".format(n, i))
            user.roles.add(role)
            parent = make(Location)
            location = make(Location, parent_location=parent)
            mission = make(Mission, category=self.category, location=location, created_by=user,
                           start_date=datetime.date(2026, 12, 1), end_date=datetime.date(2026, 12, 5))
            make(MissionJIAParticipant, mission=mission, user=self.admin)
            make(MissionJIAParticipant, mission=mission, user=user)
            make(Report, mission=mission, created_by=user)
            make(MissionGallery, mission=mission, uploaded_by=user)
            pm = make(PersonalMission, owner=self.admin)
            make(PersonalMissionSession, mission=pm)
            soul = make(Soul, mission=mission, location=location, user=self.admin, personal_mission=pm,
                        date_added=datetime.date(2026, 12, 2))
            make(ProgressUpdate, soul=soul, author=user)
            make(SoulAssignment, soul=soul, user=self.admin, assigned_by=user)
            make(Testimony, soul=soul, user=user, mission=mission)
            make(Miracle, soul=soul, user=user, mission=mission)
            make(Notification, user=self.admin)
            make(AuditLog, user=user)
            make(ContentReport, reporter=user, content_type="testimony", content_id=1)
            self.ids.setdefault("mission", mission.id)
            self.ids.setdefault("soul", soul.id)

    def count(self, path):
        url = path.format(**self.ids)
        self.client.raise_request_exception = False
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url, **self.auth)
        self.last_sql[path] = [q["sql"] for q in ctx.captured_queries]
        return res.status_code, len(ctx.captured_queries)

    def repeated(self, path):
        """The SQL shapes run more than once in the last call: the per-row queries."""
        shapes = collections.Counter(
            re.sub(r"\b\d+\b", "?", re.sub(r"'[^']*'", "?", sql))[:160] for sql in self.last_sql[path]
        )
        return ["    {}x {}".format(n, shape) for shape, n in shapes.items() if n > 1]

    def test_query_counts_do_not_grow_with_rows(self):
        self.seed(self.SMALL)
        small = {p: self.count(p) for p in self.ENDPOINTS}
        self.seed(self.LARGE - self.SMALL)
        large = {p: self.count(p) for p in self.ENDPOINTS}

        rows, growing = [], []
        for p in self.ENDPOINTS:
            (s_code, s_q), (l_code, l_q) = small[p], large[p]
            flag = "N+1" if l_q > s_q else ""
            rows.append("{:<48} {:>4} {:>4}q -> {:>4}q  {}".format(p, l_code, s_q, l_q, flag))
            if l_q > s_q and l_code == 200 and p not in self.KNOWN_PER_ROW:
                growing.append(p)
                rows.extend(self.repeated(p))
        print("\n{} vs {} rows\n".format(self.SMALL, self.LARGE) + "\n".join(rows))
        self.assertEqual(growing, [], "query count grows with rows")


class MissionCountsAreExactTests(TestCase):
    """Soul and participant counts must not multiply each other (join fan-out)."""

    def test_detail_and_list_counts_with_several_participants(self):
        from souls.constants import JourneyStage
        admin = User.objects.create_user(email="c@x.com", password="x", username="c",
                                         first_name="C", last_name="D", is_superuser=True)
        auth = {"HTTP_AUTHORIZATION": "Bearer " + get_auth_for_user(admin)["access_token"]}
        mission = make(Mission, category=make(MissionCategory),
                       start_date=datetime.date(2026, 12, 1), end_date=datetime.date(2026, 12, 5))
        for _ in range(3):
            make(MissionJIAParticipant, mission=mission)
        for _ in range(2):
            make(Soul, mission=mission, status=JourneyStage.NEW_BELIEVER)

        detail = self.client.get("/api/missions/{}/".format(mission.id), **auth).json()
        self.assertEqual(detail["total_souls_won"], "2")
        self.assertEqual(detail["participants_count"], 3)

        listed = self.client.get("/api/missions/", **auth).json()
        row = [m for m in listed["data"] if m["id"] == mission.id][0]
        self.assertEqual(row["total_souls_won"], "2")
        self.assertEqual(row["participants_count"], 3)
