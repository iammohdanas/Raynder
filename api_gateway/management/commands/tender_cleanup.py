"""
Report (and optionally delete) AI-discovered tenders that are not live.

    python manage.py tender_cleanup              # report only
    python manage.py tender_cleanup --delete     # delete them

Removes source="ai_discovery" rows that:
  - closed before today (IST), or
  - have no closing date, or
  - were saved by the OLD pipeline (no raw_data["verification"]).
Rows linked to MyTender (your bid pipeline) are never deleted.
"""

from django.core.management.base import BaseCommand
from django.db.models import Q

from ai.services.tender_verifier import today_ist
from api_gateway.models import Tender


class Command(BaseCommand):
    help = "Clean expired / unverified AI tenders"

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true", help="Actually delete the rows")

    def handle(self, *args, **opts):
        today = today_ist()
        ai = Tender.objects.filter(source="ai_discovery")

        expired = ai.filter(closing_date__lt=today)
        no_date = ai.filter(closing_date__isnull=True)
        old_pipeline = ai.exclude(raw_data__has_key="verification")
        bad = ai.filter(Q(closing_date__lt=today) | Q(closing_date__isnull=True) |
                        ~Q(raw_data__has_key="verification")).exclude(my_tender__isnull=False)

        self.stdout.write(f"AI tenders total:          {ai.count()}")
        self.stdout.write(f"  expired (before {today}): {expired.count()}")
        self.stdout.write(f"  no closing date:          {no_date.count()}")
        self.stdout.write(f"  saved by old pipeline:    {old_pipeline.count()}")
        self.stdout.write(f"  live and verified:        {ai.count() - ai.filter(pk__in=bad.values('pk')).count()}")
        self.stdout.write(f"To remove (not in MyTender): {bad.count()}")

        if opts["delete"]:
            n, _ = bad.delete()
            self.stdout.write(self.style.SUCCESS(f"Deleted {n} rows (incl. related documents/priorities)."))
        else:
            self.stdout.write("Report only. Run with --delete to remove them.")
