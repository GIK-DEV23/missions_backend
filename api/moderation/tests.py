from io import StringIO
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from authentication.utils import authenticate_social_user
from moderation.constants import DeletionStatus
from moderation.models import UserDeletion
from moderation.services import perform_erasure
from users.models import AuthProvider, User, UserAuthProvider


class ErasureUnlinksSocialLoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="erase-me@example.com",
            password="pass1234",
            username="eraseme",
            first_name="Erase",
            last_name="Me",
        )
        self.provider = AuthProvider.objects.create(
            name="google",
            display_name="Google",
            backend_class="authentication.backends.google.GoogleAuthBackend",
        )
        UserAuthProvider.objects.create(
            user=self.user,
            provider=self.provider,
            provider_user_id="google-sub-erase",
            provider_email=self.user.email,
        )

    def test_erasure_deletes_auth_providers_and_google_sub_starts_a_new_user(self):
        deletion = UserDeletion.objects.create(
            user=self.user,
            status=DeletionStatus.DELETION_REQUESTED,
            requested_at=timezone.now(),
            grace_period_ends_at=timezone.now() - timedelta(days=1),
        )
        perform_erasure(deletion)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertFalse(UserAuthProvider.objects.filter(user=self.user).exists())

        new_user, created = authenticate_social_user(
            "google",
            "google-sub-erase",
            "erase-me@example.com",
            {"given_name": "Erase"},
        )
        self.assertTrue(created)
        self.assertNotEqual(new_user.pk, self.user.pk)
        self.assertTrue(new_user.is_active)


class ScheduledErasureTests(TestCase):
    def _user(self, n):
        return User.objects.create_user(
            email="due{}@example.com".format(n), password="pass1234",
            username="due{}".format(n), first_name="Due",
        )

    def _deletion(self, user, status, ends_in_days):
        return UserDeletion.objects.create(
            user=user, status=status, requested_at=timezone.now() - timedelta(days=31),
            grace_period_ends_at=timezone.now() + timedelta(days=ends_in_days),
        )

    def test_command_erases_only_due_unheld_accounts_and_is_idempotent(self):
        from django.core.management import call_command

        due = self._deletion(self._user(1), DeletionStatus.IN_GRACE_PERIOD, -1)
        waiting = self._deletion(self._user(2), DeletionStatus.IN_GRACE_PERIOD, 5)
        held = self._deletion(self._user(3), DeletionStatus.LEGAL_HOLD, -1)

        call_command("run_due_erasures", stdout=StringIO())
        call_command("run_due_erasures", stdout=StringIO())

        for record in (due, waiting, held):
            record.refresh_from_db()
        self.assertEqual(due.status, DeletionStatus.ERASURE_COMPLETE)
        self.assertEqual(waiting.status, DeletionStatus.IN_GRACE_PERIOD)
        self.assertEqual(held.status, DeletionStatus.LEGAL_HOLD)
        self.assertTrue(waiting.user.is_active)

    def test_dry_run_changes_nothing(self):
        from django.core.management import call_command

        due = self._deletion(self._user(4), DeletionStatus.IN_GRACE_PERIOD, -1)
        call_command("run_due_erasures", "--dry-run", stdout=StringIO())
        due.refresh_from_db()
        self.assertEqual(due.status, DeletionStatus.IN_GRACE_PERIOD)


class ErasureScrubsAuditLogTests(TestCase):
    def test_email_and_phone_leave_audit_rows_but_rows_stay(self):
        from audit_logs.models import AuditLog

        user = User.objects.create_user(
            email="gone@example.com", password="pass1234", username="gone",
            first_name="Gone",
        )
        other = User.objects.create_user(
            email="admin@example.com", password="pass1234", username="adm",
            first_name="Adm",
        )
        # Written directly to model legacy rows from before redaction on write.
        own = AuditLog.objects.create(
            user=user, action_type="MODIFICATION", action_category="users",
            action_description="Updated gone@example.com", is_successful=True,
        )
        theirs = AuditLog.objects.create(
            user=other, action_type="MODIFICATION", action_category="users",
            action_description="Looked up GONE@example.com for review", is_successful=True,
        )
        unrelated = AuditLog.objects.create(
            user=other, action_type="MODIFICATION", action_category="users",
            action_description="Reviewed a report", is_successful=True,
        )
        deletion = UserDeletion.objects.create(
            user=user, status=DeletionStatus.IN_GRACE_PERIOD,
            requested_at=timezone.now() - timedelta(days=31),
            grace_period_ends_at=timezone.now() - timedelta(days=1),
        )

        perform_erasure(deletion)

        for row in (own, theirs, unrelated):
            row.refresh_from_db()
        self.assertNotIn("gone@example.com", own.action_description.lower())
        self.assertNotIn("gone@example.com", theirs.action_description.lower())
        self.assertEqual(unrelated.action_description, "Reviewed a report")
        self.assertFalse(
            AuditLog.objects.filter(action_description__icontains="gone@example.com").exists()
        )


class DataExportTests(TestCase):
    def test_export_is_owner_scoped(self):
        from moderation.selectors import build_data_export
        from testimonies.models import Testimony

        mine = User.objects.create_user(
            email="me@example.com", password="pass1234", username="me", first_name="Me",
        )
        theirs = User.objects.create_user(
            email="them@example.com", password="pass1234", username="them", first_name="Them",
        )
        Testimony.objects.create(user=mine, title="Mine", content="my story")
        Testimony.objects.create(user=theirs, title="Theirs", content="their story")

        data = build_data_export(mine)

        self.assertEqual(data["account"]["email"], "me@example.com")
        self.assertEqual([t["title"] for t in data["testimonies"]], ["Mine"])
        self.assertNotIn("them@example.com", str(data))
