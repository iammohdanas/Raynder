"""
Add raw_data["tender_category"] to tenders already in the DB (rule-based).

    python manage.py tender_backfill_category            # only rows without a category
    python manage.py tender_backfill_category --all      # recompute for every row
"""

from collections import Counter

from django.core.management.base import BaseCommand

from ai.services.tender_category import ensure_category
from api_gateway.models import Tender


class Command(BaseCommand):
    help = "Backfill tender category into raw_data"

    def add_arguments(self, parser):
        parser.add_argument("--all", action="store_true", help="Recompute even if a category exists")

    def handle(self, *args, **opts):
        counts = Counter()
        qs = Tender.objects.all().only("pk", "title", "description", "company_name", "raw_data")
        for t in qs.iterator(chunk_size=500):
            raw = dict(t.raw_data or {})
            if raw.get("tender_category") and not opts["all"]:
                continue
            if opts["all"] and raw.get("tender_category_check", {}).get("ai") is None:
                raw.pop("tender_category", None)
            data = ensure_category({"title": t.title, "description": t.description,
                                    "company_name": t.company_name, "raw_data": raw})
            Tender.objects.filter(pk=t.pk).update(raw_data=data["raw_data"])
            counts[data["raw_data"]["tender_category"] or "undetermined"] += 1
        for k, v in counts.most_common():
            self.stdout.write(f"{k:20s} {v}")
        self.stdout.write(self.style.SUCCESS(f"Updated {sum(counts.values())} tenders."))
