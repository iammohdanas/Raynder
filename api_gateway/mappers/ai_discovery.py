"""
DiscoveredTender + VerificationReport  ->  dict for TenderSerializer.

Key fix: source_tender_id is NEVER empty.
Tender.source_tender_id is a required CharField, unique with `source`.
When the AI found no portal ID, the old flow passed None / "" / "None":
  - None  -> serializer validation failed -> tender silently dropped ("missing")
  - "None"/"" -> every ID-less AI tender shared one key -> they kept
                 overwriting each other's row ("missing" / wrong data)
We now fall back to the reference number, then to a stable hash of issuer + title.

Everything returned here is JSON-serialisable (it passes through Celery).
"""

import hashlib
import re
from decimal import Decimal, InvalidOperation

from ai.services.tender_category import decide_category
from ai.services.tender_verifier import parse_date, safe_url

SOURCE = "ai_discovery"


def _norm(v) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).split())


def stable_source_id(t) -> str:
    for v in (t.source_tender_id, t.tender_ref_no):
        if v and str(v).strip():
            return str(v).strip()[:100]
    base = f"{_norm(t.company_name)}|{_norm(t.title)}"
    return "h:" + hashlib.sha1(base.encode()).hexdigest()[:24]


def _dec(v):
    if v in (None, ""):
        return None
    try:
        d = Decimal(str(v))
        return str(d) if d > 0 else None
    except (InvalidOperation, ValueError):
        return None


def _iso(v):
    d = parse_date(v)
    return d.isoformat() if d else None


def _cut(v, n):
    return str(v)[:n] if v else None


class AITenderMapper:

    @staticmethod
    def map(tender, report) -> dict:
        r = report.as_dict() if hasattr(report, "as_dict") else dict(report)
        docs = r.get("valid_documents", [])

        raw = tender.model_dump(mode="json")
        raw.pop("tender_documents", None)   # only VERIFIED docs are stored
        raw.update({
            "tender_documents": docs,
            "verification": {k: v for k, v in r.items() if k != "valid_documents"},
            # tender_category, tender_category_label, tender_category_description, tender_category_check
            **decide_category(tender),
            # keys TenderPriorityService already reads
            "ac_capacity_mw": tender.solar_mw,
            "bess_capacity_mw": tender.bess_mw,
        })

        official = safe_url(tender.official_tender_url)
        return {
            "source": SOURCE,
            "source_tender_id": stable_source_id(tender),
            "tender_ref_no": _cut(tender.tender_ref_no, 255),
            "tcno": None,
            "tenderprocid": None,
            "title": tender.title,
            "description": tender.description,
            "company_name": _cut(tender.company_name, 500),
            "state": _cut(tender.state, 100),
            "city": _cut(tender.city, 100),
            "tender_value": _dec(tender.tender_value_inr),
            "earnest_money": _dec(tender.earnest_money_inr),
            "tender_date": _iso(tender.publication_date),
            "opening_date": _iso(tender.opening_date),
            "closing_date": r.get("closing_date"),        # the date the verifier checked
            "description_url": official,
            "original_source": safe_url(tender.found_via_url) or official,
            "document_available": bool(docs),
            "capacity_mw": tender.capacity_mw,             # used by TenderPriorityService
            "raw_data": raw,
        }
