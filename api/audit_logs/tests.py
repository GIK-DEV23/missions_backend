from django.test import SimpleTestCase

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
