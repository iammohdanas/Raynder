"""
Runs all research tracks, de-duplicates, then verifies every candidate in code.

Flow:  discover (LLM, per track)  ->  dedupe  ->  verify (HTTP + dates)  ->  kept / dropped

Changes vs. the old version:
- Tracks are smaller and have official starting URLs; the old global KEYWORDS
  list (33 KV, 66 KV, ...) is no longer added to every call.
- "private_energy" was removed: private developers don't publish open tenders,
  so that track mostly produced news items, not biddable tenders.
- "procurement_lifecycle_monitoring" (results/awards) is NOT in the daily live run.
  It searched for closed tenders by design - one source of the "expired tenders".
- Failed tracks are reported in the result instead of only printed.
"""

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date
from typing import Optional

from django.conf import settings

from ai.services.tender_discovery import TenderDiscoveryService
from ai.services.tender_verifier import TenderVerifier, VerificationReport, today_ist

logger = logging.getLogger(__name__)


RESEARCH_TRACKS = [
    {
        "name": "seci",
        "organizations": ["SECI (Solar Energy Corporation of India)"],
        "keywords": ["RfS solar", "FDRE", "RTC", "wind-solar hybrid", "BESS", "VGF BESS",
                     "assured peak", "floating solar", "EPC"],
        "seed_urls": ["https://www.seci.co.in/tenders", "https://www.seci.co.in/latest-news"],
    },
    {
        "name": "central_psus",
        "organizations": ["NTPC", "NTPC Green Energy (NGEL)", "NTPC REL", "NVVN", "NHPC",
                          "SJVN", "SJVN Green Energy", "NLC India", "THDC India", "DVC", "Coal India"],
        "keywords": ["RfS", "solar tender", "BESS tender", "FDRE", "pumped storage",
                     "renewable energy procurement", "solar EPC"],
        "seed_urls": ["https://ntpc.co.in", "https://www.nhpcindia.com", "https://sjvn.nic.in",
                      "https://www.nlcindia.in", "https://eprocure.gov.in/cppp/"],
    },
    {
        "name": "state_renewable_west_north",
        "organizations": ["GUVNL", "MSEDCL", "MSAPL", "MAHAGENCO", "RVUNL", "RUVNL", "RRECL",
                          "UPPCL", "UPNEDA", "MPPMCL", "MPUVNL", "RUMSL", "PSPCL", "PEDA",
                          "HPPC", "HPGCL"],
        "keywords": ["RfS solar", "wind solar hybrid", "BESS", "FDRE", "renewable power procurement"],
        "seed_urls": ["https://www.guvnl.com", "https://www.mahadiscom.in"],
    },
    {
        "name": "state_renewable_south_east",
        "organizations": ["TGREDCO", "TGGENCO", "APPCC", "KPCL", "KREDL", "TNGECL", "TNPDCL",
                          "KSEB", "BSPGCL", "BREDA", "CSPDCL", "GRIDCO", "OHPC", "WBSEDCL"],
        "keywords": ["RfS solar", "BESS", "pumped storage", "renewable energy tender", "FDRE"],
        "seed_urls": ["https://tgredco.telangana.gov.in"],
    },
    {
        "name": "standalone_bess_storage",
        "organizations": ["SECI", "NTPC", "NHPC", "SJVN", "POWERGRID", "GUVNL", "MSEDCL",
                          "RUMSL", "state DISCOMs", "state gencos"],
        "keywords": ["standalone BESS RfS", "BESS VGF", "battery energy storage tender",
                     "BESS BOO", "pumped storage service procurement", "BESS EPC MWh"],
    },
    {
        "name": "floating_solar",
        "organizations": ["SECI", "NHPC", "NTPC", "SJVN", "DVC", "Coal India", "GRIDCO", "OHPC",
                          "GMIDC", "RUMSL", "KSEB", "Maharashtra agencies"],
        "keywords": ["floating solar tender", "floating solar RfS", "floating PV EPC",
                     "floating solar BESS", "PM Surya Sarovar"],
        "notes": "Do not include ground-mounted solar in this track.",
    },
    {
        "name": "pm_kusum_feeder_solarisation",
        "organizations": ["MSEDCL / MSKVY 2.0", "BESCOM", "HESCOM", "GESCOM", "MESCOM",
                          "CESC Karnataka", "KREDL", "RRECL", "UPNEDA", "MPUVNL", "BREDA",
                          "PEDA", "HAREDA", "TNGECL", "GUVNL"],
        "keywords": ["PM KUSUM Component A tender", "PM KUSUM Component C feeder level solarisation",
                     "MSKVY 2.0 tender", "CM-SKY Karnataka", "Bihar feeder level solarisation",
                     "decentralised solar developer RfS"],
        "notes": "Pump vendor empanelment (Component B) only briefly; prioritise developer tenders.",
    },
    {
        "name": "ists_tbcb",
        "organizations": ["CTUIL", "PFCCL (PFC Consulting)", "RECPDCL", "Ministry of Power / NCT"],
        "keywords": ["ISTS TBCB RfP", "transmission RfQ", "bid process coordinator",
                     "transmission bid deadline extension"],
        "seed_urls": ["https://ctuil.in/bidding-calendar", "https://www.pfcclindia.com",
                      "https://recpdcl.in/tenders"],
        "notes": "Developer (TBCB) bids only. EPC packages are covered by the transmission_epc track.",
    },
    {
        "name": "insts_tbcb",
        "organizations": ["RVPN", "MSETCL", "MPPTCL", "UPPTCL", "GETCO", "KPTCL", "APTRANSCO",
                          "TGTRANSCO", "TANTRANSCO", "OPTCL", "BSPTCL", "HVPNL", "PSTCL",
                          "JKPTCL", "PFCCL", "RECPDCL", "SBI Capital Markets"],
        "keywords": ["intra-state transmission TBCB RfP", "InSTS TBCB RfQ", "state transmission scheme bid"],
        "seed_urls": ["https://www.pfcclindia.com", "https://recpdcl.in/tenders"],
    },
    {
        "name": "transmission_epc",
        "organizations": ["POWERGRID", "RVPN", "MSETCL", "MPPTCL", "UPPTCL", "GETCO", "KPTCL",
                          "APTRANSCO", "TGTRANSCO", "TANTRANSCO", "KSEB", "OPTCL", "BSPTCL",
                          "HVPNL", "PSTCL", "WBSETCL", "transmission SPVs of TBCB projects"],
        "keywords": ["765 kV transmission line EPC", "400 kV substation EPC", "220 kV GIS substation turnkey",
                     "132 kV / 110 kV substation construction", "66 kV / 33 kV substation",
                     "transmission line tower erection package", "LILO", "substation bay extension"],
        "seed_urls": ["https://www.powergrid.in", "https://eprocure.gov.in/cppp/"],
        "notes": "Construction contracts only (EPC / turnkey / supply and erection). Exclude pure supply, survey and consultancy.",
    },
    {
        "name": "renewable_epc_bos",
        "organizations": ["SECI", "NTPC", "NHPC", "SJVN", "NLC India", "Coal India",
                          "state gencos", "PSUs (GAIL, IOCL, BPCL, HPCL, ONGC, NMDC)"],
        "keywords": ["solar EPC tender MW", "BESS EPC MWh", "floating solar EPC", "captive solar EPC"],
        "notes": "Only solar EPC >= 50 MW, BESS EPC >= 100 MWh, floating solar EPC >= 20 MW.",
    },
]

# Kept for a separate (weekly / lifecycle) job - not part of the daily live run.
LIFECYCLE_TRACK = {
    "name": "procurement_lifecycle_monitoring",
    "organizations": ["SECI", "NTPC", "NHPC", "SJVN", "PFCCL", "RECPDCL", "GUVNL", "MSEDCL"],
    "keywords": ["tender result L1", "e-reverse auction result", "tender cancelled", "SPV transfer"],
}


@dataclass
class VerifiedTender:
    tender: object              # DiscoveredTender
    report: VerificationReport


class TenderResearchService:

    MAX_WORKERS = getattr(settings, "TENDER_AI_MAX_WORKERS", 4)
    VERIFY_WORKERS = 8

    def __init__(self, today: Optional[date] = None):
        self.today = today or today_ist()

    # ------------------------------------------------------------------

    def research(self, location: str = "India") -> dict:
        t0 = time.perf_counter()
        candidates, failed_tracks = [], []
        discovery = TenderDiscoveryService()

        with ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as ex:
            futures = {ex.submit(discovery.discover, tr, self.today, location): tr["name"]
                       for tr in RESEARCH_TRACKS}
            for fut in as_completed(futures):
                name = futures[fut]
                try:
                    res = fut.result()
                    logger.info("[track] %s -> %s candidates", name, len(res.tenders))
                    candidates.extend(res.tenders)
                except Exception as exc:  # noqa: BLE001
                    logger.error("[track FAILED] %s: %s", name, exc)
                    failed_tracks.append({"track": name, "error": str(exc)[:500]})

        unique = self._deduplicate(candidates)

        verifier = TenderVerifier(
            today=self.today,
            require_confirmation=getattr(settings, "TENDER_AI_REQUIRE_CONFIRMATION", True),
            require_deadline_proof=getattr(settings, "TENDER_AI_REQUIRE_DEADLINE_PROOF", True),
        )
        verified = []
        with ThreadPoolExecutor(max_workers=self.VERIFY_WORKERS) as ex:
            futures = {ex.submit(verifier.verify, t): t for t in unique}
            for fut in as_completed(futures):
                t = futures[fut]
                try:
                    verified.append(VerifiedTender(t, fut.result()))
                except Exception as exc:  # noqa: BLE001
                    r = VerificationReport(status="verify_error", reasons=[str(exc)[:300]])
                    verified.append(VerifiedTender(t, r))

        kept = [v for v in verified if v.report.is_live]
        dropped = [v for v in verified if not v.report.is_live]

        by_status = {}
        for v in verified:
            by_status[v.report.status] = by_status.get(v.report.status, 0) + 1

        logger.info("[research] raw=%s unique=%s kept=%s statuses=%s failed_tracks=%s time=%.0fs",
                    len(candidates), len(unique), len(kept), by_status,
                    [f["track"] for f in failed_tracks], time.perf_counter() - t0)

        return {
            "kept": kept,
            "dropped": dropped,
            "raw_count": len(candidates),
            "unique_count": len(unique),
            "status_counts": by_status,
            "failed_tracks": failed_tracks,
        }

    # ------------------------------------------------------------------ dedupe

    @staticmethod
    def _norm(v) -> str:
        return " ".join(re.sub(r"[^a-z0-9]+", " ", str(v or "").lower()).split())

    def _id_keys(self, t) -> set:
        return {self._norm(v) for v in (t.source_tender_id, t.tender_ref_no) if v and self._norm(v)}

    def _tc_key(self, t) -> Optional[str]:
        if t.title and t.company_name:
            return self._norm(t.company_name) + "|" + self._norm(t.title)
        return None

    def _deduplicate(self, tenders):
        by_id, by_tc, unique = {}, {}, []
        for t in tenders:
            ids, tc = self._id_keys(t), self._tc_key(t)
            match = next((by_id[k] for k in ids if k in by_id), None)
            if match is None and tc and tc in by_tc:
                cand = by_tc[tc]
                cand_ids = self._id_keys(cand)
                # same title + issuer, but different published IDs = different packages
                if not (ids and cand_ids and ids.isdisjoint(cand_ids)):
                    match = cand
            if match is None:
                unique.append(t)
                match = t
            else:
                self._merge(match, t)
            for k in self._id_keys(match) | ids:
                by_id.setdefault(k, match)
            if tc:
                by_tc.setdefault(tc, match)
        return unique

    @staticmethod
    def _merge(target, source):
        for name in type(target).model_fields:
            if name in ("tender_documents", "evidence"):
                continue
            if getattr(target, name) in (None, "UNKNOWN") and getattr(source, name) not in (None, "UNKNOWN"):
                setattr(target, name, getattr(source, name))
        urls = {d.document_url for d in target.tender_documents}
        target.tender_documents += [d for d in source.tender_documents if d.document_url not in urls]
        ev = {(e.field, e.value, e.source_url) for e in target.evidence}
        target.evidence += [e for e in source.evidence if (e.field, e.value, e.source_url) not in ev]
