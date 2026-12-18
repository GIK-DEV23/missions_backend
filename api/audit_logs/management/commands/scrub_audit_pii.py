from django.core.management.base import BaseCommand
from django.db import transaction

from audit_logs.models import AuditLog
from audit_logs.redaction import redact_text

SCRUBBED_FIELDS = ("action_description", "rejection_reason")
BATCH_SIZE = 500


def _scrub(row: AuditLog) -> bool:
    changed = False
    for field in SCRUBBED_FIELDS:
        current = getattr(row, field)
        redacted = redact_text(current)
        if redacted != current:
            setattr(row, field, redacted)
            changed = True
    return changed


class Command(BaseCommand):
    help = (
        "Re-apply the audit redactor to stored audit and moderation audit rows. "
        "Overwrites stored text irreversibly; use --dry-run first."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many rows would change without writing.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        scanned = changed = 0
        pending = []

        def flush():
            if pending and not dry_run:
                with transaction.atomic():
                    AuditLog.objects.bulk_update(pending, SCRUBBED_FIELDS)
            pending.clear()

        rows = AuditLog.objects.only("id", *SCRUBBED_FIELDS).order_by("pk")
        for row in rows.iterator(chunk_size=BATCH_SIZE):
            scanned += 1
            if _scrub(row):
                changed += 1
                pending.append(row)
                if len(pending) >= BATCH_SIZE:
                    flush()
        flush()

        verb = "would change" if dry_run else "changed"
        self.stdout.write(f"scanned={scanned} {verb}={changed}")
