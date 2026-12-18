"""Central redactor for audit log text.

Audit rows keep who/what/when/outcome. Sensitive VALUES are replaced with
REDACTED before persistence. Every free-text audit column goes through
``redact_text`` (see audit_logs.services).

shortcut: free text cannot be parsed perfectly. Emails, phone-like numbers and
``<sensitive key>: value`` pairs are caught; bare names or addresses in prose
are not. Callers should log ids, not values.
"""
import re
from typing import Any, Mapping

REDACTED = "[redacted]"

# Deny-list of field names whose values must never be stored.
SENSITIVE_FIELDS = frozenset({
    "email", "password", "new_password", "old_password", "confirm_password",
    "token", "access_token", "refresh_token", "otp", "secret",
    "phone", "phone_number", "mobile", "telephone", "guardian_phone",
    "guardian_contact", "guardian_name", "guardian_email",
    "national_id", "id_number", "passport_number",
    "address", "physical_address", "home_address", "residence",
    "latitude", "longitude", "lat", "lng", "location_coordinates", "gps",
    "date_of_birth", "dob", "birth_date", "birthdate",
})

_EMAIL_RE = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE_RE = re.compile(r"(?<![\w.])\+?\d[\d\s().-]{7,}\d(?![\w])")
_KEYS = "|".join(sorted((re.escape(k) for k in SENSITIVE_FIELDS), key=len, reverse=True))
_KEY_VALUE_RE = re.compile(
    r"(?i)\b(%s)\b(\s*[:=]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s,;]+)" % _KEYS
)


def redact_text(text: Any) -> Any:
    """Mask emails, phone-like numbers and values of denied keys in a string."""
    if not isinstance(text, str) or not text:
        return text
    text = _KEY_VALUE_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    text = _EMAIL_RE.sub(REDACTED, text)
    return _PHONE_RE.sub(REDACTED, text)


def redact_mapping(data: Any) -> Any:
    """Recursively mask values of denied keys in dicts/lists, for structured payloads."""
    if isinstance(data, Mapping):
        return {
            k: REDACTED if str(k).lower() in SENSITIVE_FIELDS else redact_mapping(v)
            for k, v in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redact_mapping(v) for v in data]
    return redact_text(data)


def format_change(key: str, old: Any, new: Any) -> str:
    """Audit text for one changed field; values of denied fields are never shown."""
    if key.lower() in SENSITIVE_FIELDS:
        return f"{key}: {REDACTED}"
    return redact_text(f"{key}: '{old}' → '{new}'")
