"""
Seed Location rows (county > constituency > ward) from a Kenya geo JSON file.

Source data: the Matatu Plus geo dataset (transport-crm-service
src/main/resources/geo/kenya.json), itself derived from the public
stevehoober254/kenya-county-data repository (IEBC data), released under the
MIT licence. Copyright remains with its authors; the MIT notice applies to the
data as redistributed here.

File format: [{code, name, children: [{code, name, children: [{code, name}]}]}]
levels by depth are county, constituency, ward.

Idempotent: a row is matched on (name, category, parent_location), so re-running
creates nothing new. Existing rows are never modified, so admin-entered
local_name values are preserved. Wards that share a name under one constituency
collapse into one row (no stable code is stored on Location).

Usage:
    python manage.py seed_locations --file /path/to/kenya.json [--dry-run]

Run it only against a database you mean to seed; it writes to the default DB.
"""
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from missions.constants import LocationCategoryType
from missions.models import Location

LEVELS = (LocationCategoryType.COUNTY, LocationCategoryType.CONSTITUENCY, LocationCategoryType.WARD)


class Command(BaseCommand):
    help = "Seed counties, constituencies and wards from a Kenya geo JSON file (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True, help="Path to kenya.json (or kenya.sample.json).")
        parser.add_argument("--dry-run", action="store_true", help="Count what would be created, then roll back.")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        try:
            tree = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CommandError(f"Invalid JSON in {path}: {exc}")
        if not isinstance(tree, list):
            raise CommandError("Expected a top-level JSON array of counties.")

        counts = {category: {"created": 0, "skipped": 0} for category in LEVELS}
        with transaction.atomic():
            self._seed(tree, 0, None, counts)
            if options["dry_run"]:
                transaction.set_rollback(True)

        for category in LEVELS:
            c = counts[category]
            self.stdout.write(f"{category.label}: created {c['created']}, skipped {c['skipped']}")
        total_created = sum(c["created"] for c in counts.values())
        total_skipped = sum(c["skipped"] for c in counts.values())
        suffix = " (dry run, rolled back)" if options["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(f"Total: created {total_created}, skipped {total_skipped}{suffix}"))

    def _seed(self, nodes, depth, parent, counts):
        if depth >= len(LEVELS):
            return
        category = LEVELS[depth]
        for node in nodes:
            name = (node.get("name") or "").strip()
            if not name:
                continue
            location, created = Location.objects.get_or_create(
                name=name[:100],
                category=category,
                parent_location=parent,
            )
            counts[category]["created" if created else "skipped"] += 1
            self._seed(node.get("children") or [], depth + 1, location, counts)
