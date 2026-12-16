"""
Upserts tenders from all sources into the DB.

Fixes vs. the old version:
1. Today's run no longer wipes yesterday's data. The old code did a FULL
   serializer update, so a field the AI didn't return today (closing_date,
   tender_value, raw_data documents...) was overwritten with null. Now:
   partial update, empty values ignored, raw_data merged, documents unioned.
2. One bad row can't roll back the whole sync. The old code used a single
   @transaction.atomic around everything; now each tender has its own savepoint.
3. Rows with no source_tender_id are reported, not silently mis-saved.
4. Cross-source duplicates (same ref no + issuer from TenderTiger and AI)
   update the existing row instead of creating a second one.
5. Verified documents are downloaded into TenderDocument after the DB writes.
6. Every tender gets raw_data["tender_category"] (RE_IPP / RE_EPC /
   TRANSMISSION_TBCB / TRANSMISSION_EPC), including TenderTiger rows.
"""

import logging
import time

from django.db import transaction

from ai.services.tender_category import ensure_category
from api_gateway.models import Tender, TenderPriority
from api_gateway.serializers import TenderSerializer
from api_gateway.services.document_downloader import TenderDocumentDownloader
from api_gateway.services.tender_priority import TenderPriorityService
from api_gateway.sources.ai_discovery import fetch_ai_tenders
from api_gateway.sources.tendertiger import fetch_tendertiger_tenders

logger = logging.getLogger(__name__)

EMPTY = (None, "", [], {})
IDENTITY_FIELDS = ("source", "source_tender_id")


class AllTenderSyncService:
    ENABLE_TENDERTIGER_SYNC = False

    def sync(self):
        tenders = []

        if self.ENABLE_TENDERTIGER_SYNC:
            tt = fetch_tendertiger_tenders()
            logger.info("TenderTiger tenders: %s", len(tt["tenders"]))
            tenders.extend(tt["tenders"])

        t0 = time.perf_counter()
        ai = fetch_ai_tenders()
        logger.info("AI tenders kept: %s (statuses %s, failed tracks %s) in %.0fs",
                    len(ai["tenders"]), ai.get("status_counts"),
                    [f["track"] for f in ai.get("failed_tracks", [])], time.perf_counter() - t0)
        tenders.extend(ai["tenders"])

        result = self.process(tenders)
        result["ai_status_counts"] = ai.get("status_counts")
        result["ai_failed_tracks"] = ai.get("failed_tracks")
        return result

    # ------------------------------------------------------------------

    def process(self, tenders, download_documents=True):
        result, downloads = self._process_tenders(tenders)
        if download_documents:
            dl = TenderDocumentDownloader()
            saved = 0
            for pk, links in downloads:
                tender = Tender.objects.filter(pk=pk).first()
                if tender:
                    saved += dl.download_for(tender, links)
            result["documents_saved"] = saved
        return result

    # ------------------------------------------------------------------

    @staticmethod
    def _find_existing(data):
        existing = Tender.objects.filter(
            source=data.get("source"), source_tender_id=data.get("source_tender_id")
        ).first()
        if existing:
            return existing, False
        ref, issuer = data.get("tender_ref_no"), data.get("company_name")
        if ref and issuer:
            other = Tender.objects.filter(tender_ref_no__iexact=ref, company_name__iexact=issuer).first()
            if other:
                return other, True    # same tender, found by another source
        return None, False

    @staticmethod
    def _merge_payload(existing, data, cross_source):
        payload = {k: v for k, v in data.items() if v not in EMPTY}
        if cross_source:
            for f in IDENTITY_FIELDS:
                payload.pop(f, None)   # keep the original row's identity

        raw = dict(existing.raw_data or {})
        for k, v in (data.get("raw_data") or {}).items():
            if v in EMPTY:
                continue
            if k == "tender_documents" and isinstance(raw.get(k), list):
                urls = {d.get("document_url") for d in raw[k] if isinstance(d, dict)}
                raw[k] = raw[k] + [d for d in v if d.get("document_url") not in urls]
            else:
                raw[k] = v
        payload["raw_data"] = raw
        return payload

    def _process_tenders(self, tenders):
        created = updated = failed = 0
        errors, downloads = [], []

        for data in tenders:
            ensure_category(data)   # TenderTiger etc.; AI tenders already have one
            if not data.get("source_tender_id"):
                failed += 1
                errors.append({"title": data.get("title"), "error": "missing source_tender_id"})
                continue
            try:
                with transaction.atomic():
                    existing, cross = self._find_existing(data)
                    if existing:
                        ser = TenderSerializer(existing, data=self._merge_payload(existing, data, cross),
                                               partial=True)
                    else:
                        ser = TenderSerializer(data=data)

                    if not ser.is_valid():
                        failed += 1
                        errors.append({"title": data.get("title"), "error": ser.errors})
                        continue

                    obj = ser.save()

                    pr = TenderPriorityService.analyze(data)
                    if pr["is_high_priority"]:
                        TenderPriority.objects.update_or_create(
                            tender=obj,
                            defaults={"capacity_mw": pr["capacity_mw"], "amount_crore": pr["amount_crore"]},
                        )
                    else:
                        TenderPriority.objects.filter(tender=obj).delete()

                    updated += 1 if existing else 0
                    created += 0 if existing else 1

                links = (data.get("raw_data") or {}).get("tender_documents") or []
                if data.get("source") == "ai_discovery" and links:
                    downloads.append((obj.pk, links))

            except Exception as exc:  # noqa: BLE001
                failed += 1
                errors.append({"title": data.get("title"), "error": str(exc)[:300]})

        for e in errors[:50]:
            logger.warning("Tender save failed: %s", e)

        return {"total": len(tenders), "created": created, "updated": updated,
                "failed": failed, "errors": errors[:50]}, downloads
