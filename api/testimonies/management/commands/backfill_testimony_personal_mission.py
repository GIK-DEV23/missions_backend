from django.core.management.base import BaseCommand
from django.db.models import OuterRef, Subquery

from souls.models import Soul
from testimonies.models import Testimony


class Command(BaseCommand):
    help = (
        "Link testimonies with no personal_mission to their soul's personal "
        "mission (and set is_personal=True). Idempotent."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report how many testimonies would be linked without changing anything.",
        )

    def handle(self, *args, **options):
        pending = Testimony.objects.filter(
            personal_mission__isnull=True,
            soul__personal_mission__isnull=False,
        )
        count = pending.count()
        if options["dry_run"]:
            self.stdout.write("Dry run: {} testimonies would be linked.".format(count))
            return
        pending.update(
            personal_mission_id=Subquery(
                Soul.objects.filter(pk=OuterRef("soul_id")).values("personal_mission_id")[:1]
            ),
            is_personal=True,
        )
        self.stdout.write("Linked {} testimonies.".format(count))
