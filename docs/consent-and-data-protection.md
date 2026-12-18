# Consent and Data Protection Documentation

This document describes the consent mechanisms and data protection measures implemented in the GIK Souls App backend.

## Consent Fields on Soul Records

Each `Soul` record includes the following consent-related fields:

| Field | Type | Description |
|-------|------|-------------|
| `consent_given` | boolean | Whether the individual consented to their data being stored for follow-up |
| `consent_recorded_at` | datetime | When consent was recorded (auto-set when `consent_given` flips to true) |
| `do_not_contact` | boolean | Individual has requested not to be contacted |
| `do_not_contact_at` | datetime | When do-not-contact was recorded |

## App-Side Consent Copy

When recording a new soul, the app should display the following consent prompt:

> **Consent for Follow-Up**
>
> "Do you give us permission to save your contact information so someone from the ministry can follow up with you about your faith journey?"
>
> - [x] Yes, I consent
> - [ ] No, I do not consent
>
> For minors (under 18), consent should be obtained from a parent or guardian.

The checkbox state maps to the `consent_given` field. If the individual declines, the soul can still be recorded (with `consent_given=false`) but should be flagged in the UI for attention.

## Anonymous Submissions

Testimonies, miracles, and highlight moments can be submitted without authentication via the `POST /testimonies/anonymous/` endpoint.

**Rate limiting**: Anonymous submissions are rate-limited by a hashed device token to prevent spam. The device token is hashed using SHA-256 before storage — the original token is never stored.

**What is stored**: Only the hash of the device token, submission count, and window timestamps. The hash cannot be reversed to identify the device or user.

**Privacy note for anonymous submissions**:
> "Your testimony will be submitted anonymously. We store a non-identifying technical token solely to prevent spam — it is never linked to your identity or shown to anyone."

## Data Protection Act (DPA) Compliance

The backend supports Kenya's Data Protection Act, 2019 through:

1. **Purpose limitation**: Data is collected only for follow-up and ministry coordination
2. **Consent tracking**: Explicit consent fields on soul records
3. **Right to erasure**: An app user's own account is erased through the flow in "Account deletion and data access" below. (Separately, soul records can be merged, which tombstones the duplicate via `deleted_at`; that is deduplication, not erasure.)
4. **Audit logging**: All modifications are logged with user attribution
5. **Access controls**: Role-based permissions limit who can see what data
6. **Data minimization**: Only necessary fields are collected

## Account deletion and data access

What the code does today (`api/moderation/services.py`, `api/users/api.py`):

1. **Request.** `DELETE /users/me/` (permission `request_own_deletion`) creates or reuses a `UserDeletion` row in `in_grace_period` with `grace_period_ends_at = now + 30 days` (`GRACE_PERIOD_DAYS`). Nothing is erased yet. Refused while the account is on legal hold. `GET /users/me/deletion/` shows the state.
2. **Grace period.** The owner can cancel with `POST /users/me/cancel-deletion/`; an admin can cancel, or place and lift a legal hold, from the admin deletion routes. A hold blocks erasure until lifted; lifting it returns a pending request to the grace period, never straight to erasure.
3. **Erasure.** `python manage.py run_due_erasures` selects requests whose grace period has ended and that are not on hold (`moderation.selectors.due_for_erasure`) and runs `perform_erasure` on each. It must be scheduled (daily is enough); without the schedule no request is ever carried out. It is safe to rerun: erased rows are no longer selected, and `perform_erasure` refuses early or held accounts. `--dry-run` lists what is due.
4. **What erasure does.** Private testimonies, miracles and highlights are deleted; public ones stay as anonymous with the author link cut. Souls and progress updates stay (other carers depend on them) with the author link cut. Mission registrations keep the row but lose name, phone, partner, origin and diet. Personal missions, notifications, soul assignments, tokens and social-login links are deleted. The user row itself is scrubbed (name, email, phone, profile fields, photo) and deactivated rather than deleted, because audit rows reference it. Audit log text is scrubbed of the user's email, username and phone numbers, in their own rows and in other users' rows that mention them; the audit rows themselves are kept.
5. **Data access.** `GET /users/me/data-export/` returns the caller's own data as JSON: account, souls they created, their progress updates, testimonies, miracles, highlights, mission registrations, personal missions, and an audit log summary (counts and dates, not the rows).

Not built: the server-side deletion and consent audit ledgers in `compliance-implementation-spec.md` sections 2 and 3.

## User Stats Endpoint

The `/users/me/stats/` endpoint includes `souls_without_consent_count` to help users identify souls needing consent follow-up.

## References

- [Privacy Policy](./privacy-policy.md) — Full privacy policy document
- [Pagination Contract](./pagination.md) — API response formats
- [Compliance Implementation Spec](./compliance-implementation-spec.md) — Backend endpoints for GDPR/CCPA compliance (data export, deletion audit, consent sync)
