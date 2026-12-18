from django.test import SimpleTestCase, TestCase

from audit_logs.redaction import REDACTED, format_change, redact_mapping, redact_text


class RedactionTests(SimpleTestCase):
    def test_email_and_phone_masked(self):
        out = redact_text("jane.doe@example.com called +254 712 345 678 and 0712345678")
        self.assertNotIn("@", out)
        self.assertNotIn("712", out)

    def test_sensitive_key_values_masked(self):
        out = redact_text("password: 'hunter2', national_id=12345678, dob: 2001-02-03")
        for leaked in ("hunter2", "12345678", "2001"):
            self.assertNotIn(leaked, out)

    def test_useful_text_survives(self):
        text = "User #5 created location '3:Nairobi Hub'"
        self.assertEqual(redact_text(text), text)

    def test_mapping_redacts_nested(self):
        out = redact_mapping({"id": 1, "password": "x", "meta": [{"Email": "a@b.co", "ok": 1}]})
        self.assertEqual(out["password"], REDACTED)
        self.assertEqual(out["meta"][0]["Email"], REDACTED)
        self.assertEqual(out["id"], 1)

    def test_format_change_hides_denied_field_values(self):
        self.assertEqual(format_change("phone_number", "0711111111", "0722222222"), f"phone_number: {REDACTED}")
        self.assertIn("Old", format_change("title", "Old", "New"))


class ScrubAuditPiiCommandTests(TestCase):
    def setUp(self):
        from users.models import User

        self.user = User.objects.create_user(
            email="actor@example.com", password="pass1234", username="actor"
        )

    def _row(self, description, rejection_reason=None):
        from audit_logs.models import AuditLog

        return AuditLog.objects.create(
            user=self.user,
            action_type="REJECT",
            action_category="moderation",
            action_description=description,
            is_successful=True,
            rejection_reason=rejection_reason,
        )

    def _run(self, *args):
        from io import StringIO

        from django.core.management import call_command

        out = StringIO()
        call_command("scrub_audit_pii", *args, stdout=out)
        return out.getvalue().strip()

    def test_scrubs_pii_in_description_and_rejection_reason(self):
        row = self._row("Updated jane@example.com phone: 0712345678", "call +254 712 345 678")
        self.assertEqual(self._run(), "scanned=1 changed=1")
        row.refresh_from_db()
        self.assertNotIn("jane@example.com", row.action_description)
        self.assertNotIn("0712345678", row.action_description)
        self.assertNotIn("712 345 678", row.rejection_reason)

    def test_clean_row_is_untouched(self):
        row = self._row("Approved testimony 12", "Off topic")
        self.assertEqual(self._run(), "scanned=1 changed=0")
        row.refresh_from_db()
        self.assertEqual((row.action_description, row.rejection_reason), ("Approved testimony 12", "Off topic"))

    def test_dry_run_writes_nothing(self):
        row = self._row("mail jane@example.com")
        self.assertEqual(self._run("--dry-run"), "scanned=1 would change=1")
        row.refresh_from_db()
        self.assertEqual(row.action_description, "mail jane@example.com")

    def test_second_run_changes_nothing(self):
        self._row("password: hunter2 and jane@example.com", "dob=2001-02-03")
        self.assertEqual(self._run(), "scanned=1 changed=1")
        self.assertEqual(self._run(), "scanned=1 changed=0")
