
import time
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

from ai.services.tender_discovery import TenderDiscoveryService
from ai.schemas.tender_discovery import TenderDocumentLink

# ============================================================
# GLOBAL KEYWORDS
# ============================================================

KEYWORDS = [
    "solar",
    "wind",
    "BESS",
    "Green Hydrogen",
    "33 KV",
    "66 KV",
    "132 KV",
    "110 KV",
    "765 KV",
    "800 KV",
    "220 KV",
    "400 KV",
    "765/400 KV",
    "Substations",
    "Transmission Lines",
    "VRFB",
]


# ============================================================
# RESEARCH TRACKS
# ============================================================

RESEARCH_TRACKS = [

    # --------------------------------------------------------
    # 1. EXISTING: CENTRAL RENEWABLE
    # --------------------------------------------------------

    {
        "name": "central_renewable",
        "organizations": [
            "SECI", "MNRE", "IREDA", "NTPC",
            "NTPC Renewable Energy", "NTPC Green Energy",
            "NHPC", "SJVN", "NLC India", "THDC India",
            "NVVN", "DVC", "Coal India"
        ],
        "keywords": [
            "solar tender",
            "wind tender",
            "hybrid renewable",
            "FDRE",
            "RTC",
            "BESS",
            "renewable energy procurement",
            "IPP",
            "BOO",
            "BOOT",
            "pumped storage"
        ]
    },

    # --------------------------------------------------------
    # 2. EXISTING: TRANSMISSION GRID
    # --------------------------------------------------------

    {
        "name": "transmission_grid",
        "organizations": [
            "POWERGRID", "PGCIL", "CTUIL", "CEA",
            "REC PDCL", "PFCCL",
            "state transmission utilities"
        ],
        "keywords": [
            "ISTS TBCB",
            "InSTS TBCB",
            "transmission scheme",
            "transmission tender",
            "substation",
            "power evacuation",
            "transmission line",
            "BPC appointment",
            "NCT approval",
            "transmission SPV",
            "levelised transmission charge"
        ]
    },

    # --------------------------------------------------------
    # 3. EXISTING: STATE RENEWABLE
    # --------------------------------------------------------

    {
        "name": "state_renewable",
        "organizations": [
            "UPNEDA", "RRECL", "MEDA", "KREDL",
            "GUVNL", "RVUNL", "MSEDCL",
            "TANGEDCO", "KSEB",
            "MAHAGENCO", "MPUVNL", "BREDA",
            "PEDA", "GRIDCO", "WBSEDCL",
            "TGREDCO", "HPGCL", "CSPDCL"
        ],
        "keywords": [
            "state solar tender",
            "wind power procurement",
            "solar developer",
            "hybrid power",
            "BESS procurement",
            "renewable energy tender",
            "feeder solarisation",
            "IPP tender",
            "FDRE"
        ]
    },

    # --------------------------------------------------------
    # 4. EXISTING: PRIVATE ENERGY
    # --------------------------------------------------------

    {
        "name": "private_energy",
        "organizations": [
            "Adani Green Energy",
            "ReNew",
            "JSW Energy",
            "Tata Power",
            "Greenko",
            "Avaada",
            "ACME",
            "AM Green"
        ],
        "keywords": [
            "renewable energy procurement",
            "solar project",
            "wind project",
            "hybrid project",
            "BESS project",
            "power purchase agreement",
            "project development",
            "renewable energy partnership"
        ]
    },

    # --------------------------------------------------------
    # 5. EXISTING: STATE E-PROCUREMENT PORTALS
    # --------------------------------------------------------

    {
        "name": "state_eprocurement_portals",
        "organizations": [
            "etenders.hry.nic.in",
            "eproc.punjab.gov.in",
            "etender.up.nic.in",
            "eproc.rajasthan.gov.in",
            "mahatenders.gov.in",
            "eproc.karnataka.gov.in",
            "tntenders.gov.in",
            "etenders.kerala.gov.in",
            "apeprocurement.gov.in",
            "tenders.telangana.gov.in",
            "mptenders.gov.in",
            "cgtenders.gov.in",
            "wbtenders.gov.in",
            "tendersodisha.gov.in",
            "assamtenders.gov.in",
            "eproc.bihar.gov.in",
            "jharkhandtenders.gov.in",
            "uketenders.gov.in",
            "hptenders.gov.in",
            "jktenders.gov.in",
            "govtprocurement.delhi.gov.in",
            "nprocure.com"
        ],
        "keywords": [
            "solar tender",
            "wind tender",
            "BESS tender",
            "floating solar",
            "PM KUSUM",
            "feeder solarisation",
            "transmission TBCB",
            "renewable energy",
            "solar EPC"
        ]
    },

    # --------------------------------------------------------
    # 6. EXISTING: INDUSTRIAL RENEWABLE
    # --------------------------------------------------------

    {
        "name": "industrial_renewable",
        "organizations": [
            "GAIL", "IOCL", "BPCL", "HPCL",
            "ONGC", "Coal India", "NMDC"
        ],
        "keywords": [
            "captive solar",
            "renewable power procurement",
            "solar project",
            "wind project",
            "green energy",
            "BESS",
            "hybrid renewable",
            "green hydrogen"
        ]
    },

    # ========================================================
    # NEW SPECIALIZED TRACKS
    # ========================================================

    # --------------------------------------------------------
    # 7. FLOATING SOLAR
    # --------------------------------------------------------

    {
        "name": "floating_solar",
        "organizations": [
            "SECI", "NHPC", "NTPC", "SJVN",
            "DVC", "Coal India", "GRIDCO",
            "OHPC", "GMIDC", "RUMSL",
            "KSEB", "Maharashtra renewable energy agencies"
        ],
        "keywords": [
            "floating solar tender",
            "floating PV",
            "reservoir floating solar",
            "floating solar BOO",
            "floating solar IPP",
            "floating solar developer",
            "floating solar EOI",
            "floating solar BESS",
            "PM Surya Sarovar"
        ]
    },

    # --------------------------------------------------------
    # 8. PM-KUSUM AND FEEDER SOLARISATION
    # --------------------------------------------------------

    {
        "name": "pm_kusum_feeder_solarisation",
        "organizations": [
            "MNRE", "UPNEDA", "RRECL",
            "MSEDCL", "MSAPL", "MEDA",
            "KREDL", "BESCOM", "HESCOM",
            "GESCOM", "MESCOM", "CESC Karnataka",
            "BREDA", "MPUVNL", "GUVNL",
            "PSPCL", "PEDA", "TNGECL",
            "Haryana Power Utilities"
        ],
        "keywords": [
            "PM KUSUM Component A",
            "PM KUSUM Component B",
            "PM KUSUM Component C",
            "PM KUSUM 2.0",
            "feeder level solarisation",
            "agricultural feeder solarisation",
            "CM-SKY Karnataka",
            "MSKVY 2.0",
            "Bihar feeder solarisation",
            "decentralized solar power plants",
            "solar developer selection"
        ]
    },

    # --------------------------------------------------------
    # 9. STANDALONE BESS AND STORAGE
    # --------------------------------------------------------

    {
        "name": "standalone_bess_storage",
        "organizations": [
            "SECI", "NTPC", "NHPC", "SJVN",
            "POWERGRID", "PGCIL", "GUVNL",
            "MSEDCL", "RUMSL", "IREDA",
            "state DISCOMs", "state generation companies"
        ],
        "keywords": [
            "standalone BESS tender",
            "battery energy storage system",
            "BESS VGF",
            "BESS BOO",
            "BESS developer",
            "BESS procurement",
            "grid scale battery storage",
            "BESS 100 MWh",
            "BESS 500 MWh",
            "BESS 1000 MWh",
            "pumped storage",
            "storage service procurement"
        ]
    },

    # --------------------------------------------------------
    # 10. ISTS TBCB
    # --------------------------------------------------------

    {
        "name": "ists_tbcb",
        "organizations": [
            "CTUIL", "Ministry of Power",
            "NCT", "POWERGRID",
            "PFCCL", "RECPDCL"
        ],
        "keywords": [
            "ISTS TBCB",
            "inter state transmission scheme",
            "ISTS transmission project",
            "NCT meeting approval",
            "BPC appointment",
            "PFCCL transmission",
            "RECPDCL transmission",
            "ISTS RFP",
            "ISTS RFQ",
            "transmission SPV transfer",
            "ISTS e-reverse auction",
            "ISTS tariff"
        ]
    },

    # --------------------------------------------------------
    # 11. INSTS TBCB
    # --------------------------------------------------------

    {
        "name": "insts_tbcb",
        "organizations": [
            "RVPN", "MSETCL", "MPPTCL",
            "UPPTCL", "GETCO", "KPTCL",
            "APTRANSCO", "TGTRANSCO",
            "TANTRANSCO", "OPTCL",
            "BSPTCL", "HVPNL", "PSTCL",
            "JKPTCL", "PFCCL", "RECPDCL",
            "SBI Capital Markets"
        ],
        "keywords": [
            "InSTS TBCB",
            "intra state transmission",
            "state transmission scheme",
            "transmission competitive bidding",
            "transmission BPC",
            "transmission RFP",
            "transmission RFQ",
            "transmission SPV",
            "transmission tariff",
            "transmission e-reverse auction"
        ]
    },

    # --------------------------------------------------------
    # 12. UPCOMING PROCUREMENT SIGNALS
    # --------------------------------------------------------

    {
        "name": "upcoming_procurement_signals",
        "organizations": [
            "MNRE", "CEA", "CTUIL",
            "BERC", "TGERC", "MERC",
            "SECI", "NTPC", "NHPC",
            "SJVN", "State Electricity Regulatory Commissions",
            "State renewable energy agencies"
        ],
        "keywords": [
            "upcoming solar procurement",
            "upcoming renewable tender",
            "renewable procurement approval",
            "electricity regulator procurement approval",
            "solar EOI",
            "renewable EOI",
            "DPR tender solar",
            "ESIA renewable project",
            "pre NIT solar",
            "future BESS procurement",
            "renewable capacity target",
            "government cabinet approval renewable",
            "transmission planning approval",
            "PPP pipeline renewable"
        ]
    },

    # --------------------------------------------------------
    # 13. EPC AND BOS OPPORTUNITIES
    # --------------------------------------------------------

    {
        "name": "renewable_epc_bos",
        "organizations": [
            "SECI", "NTPC", "NHPC", "SJVN",
            "NLC India", "Coal India",
            "State renewable energy agencies",
            "State generation companies",
            "Government departments"
        ],
        "keywords": [
            "solar EPC 50 MW",
            "solar EPC tender",
            "solar BOS tender",
            "floating solar EPC 20 MW",
            "BESS EPC 100 MWh",
            "battery storage EPC",
            "renewable energy infrastructure EPC"
        ]
    },

    # --------------------------------------------------------
    # 14. TENDER RESULTS, EXTENSIONS AND CANCELLATIONS
    # --------------------------------------------------------

    {
        "name": "procurement_lifecycle_monitoring",
        "organizations": [
            "SECI", "NTPC", "NHPC", "SJVN",
            "POWERGRID", "PFCCL", "RECPDCL",
            "GUVNL", "MSEDCL", "UPNEDA",
            "RRECL", "KREDL", "state transmission utilities"
        ],
        "keywords": [
            "renewable tender result",
            "solar tender L1 bidder",
            "wind tender awarded",
            "BESS tender result",
            "FDRE tender result",
            "tender bid extension",
            "corrigendum revised deadline",
            "tender cancellation",
            "tender annulment",
            "e-reverse auction result",
            "levelised transmission charge",
            "transmission SPV transfer",
            "renewable project awarded tariff"
        ]
    },
]


# ============================================================
# TENDER RESEARCH SERVICE
# ============================================================

class TenderResearchService:

    MAX_WORKERS = 6

    def __init__(self):
        self.discovery = TenderDiscoveryService()

    # --------------------------------------------------------
    # MAIN RESEARCH
    # --------------------------------------------------------

    def research(self, location="India"):

        all_tenders = []

        print("\n========== RAYNDER RESEARCH STARTED ==========")
        print(f"Total research tracks: {len(RESEARCH_TRACKS)}")

        with ThreadPoolExecutor(
            max_workers=self.MAX_WORKERS
        ) as executor:

            futures = {
                executor.submit(
                    self._research_track,
                    track,
                    location
                ): track["name"]

                for track in RESEARCH_TRACKS
            }

            for future in as_completed(futures):

                track_name = futures[future]

                try:
                    result = future.result()

                    all_tenders.extend(result.tenders)

                except Exception as exc:
                    print(
                        f"[AI TRACK FAILED] "
                        f"{track_name}: {exc}"
                    )

        print(f"\nRAW TOTAL: {len(all_tenders)}")

        unique = self._deduplicate(all_tenders)

        print(
            f"UNIQUE AFTER DEDUPLICATION: {len(unique)}"
        )

        print("========== RAYNDER RESEARCH COMPLETED ==========\n")

        return unique

    # --------------------------------------------------------
    # INDIVIDUAL RESEARCH TRACK
    # --------------------------------------------------------

    def _research_track(self, track, location):

        start = time.perf_counter()

        track_name = track["name"]

        organizations = track["organizations"]

        keywords = track.get("keywords", KEYWORDS)

        print(f"\n[START] {track_name}")

        # One discovery instance per worker.
        discovery = TenderDiscoveryService()

        scope = (
            f"RESEARCH TRACK: {track_name}\n\n"

            f"Research specifically these organizations, "
            f"portals and authorities:\n"
            f"{', '.join(organizations)}\n\n"

            f"Specialized research keywords:\n"
            f"{', '.join(keywords)}\n\n"

            f"General Raynder keywords:\n"
            f"{', '.join(KEYWORDS)}\n\n"

            "Conduct multiple targeted web searches. "

            "Prioritize the specific research track rather "
            "than falling back to unrelated opportunities. "

            "Follow the complete tender discovery instructions. "

            "Search official sources and relevant industry "
            "publications. "

            "Extract all verifiable tender information, "
            "official document links and procurement lifecycle "
            "developments. "

            "Preserve additional information inside raw_data. "

            "Do not fabricate missing information."
        )

        result = discovery.discover(
            keywords=list(dict.fromkeys(
                keywords + organizations + KEYWORDS
            )),
            location=location,
            research_scope=scope
        )

        elapsed = time.perf_counter() - start

        print(
            f"[END] {track_name} -> "
            f"{len(result.tenders)} tenders | "
            f"{elapsed:.2f}s"
        )

        return result

    # ========================================================
    # DEDUPLICATION
    # ========================================================

    def _deduplicate(self, tenders):

        unique = []

        seen = {}

        for tender in tenders:

            key = self._get_exact_key(tender)

            # Exact identifier match
            if key and key in seen:

                self._merge(seen[key], tender)

                continue

            # Secondary matching
            match = self._find_similar(
                tender,
                unique
            )

            if match:

                self._merge(match, tender)

                if key:
                    seen[key] = match

                continue

            unique.append(tender)

            if key:
                seen[key] = tender

        return unique

    # --------------------------------------------------------
    # EXACT IDENTIFIER
    # --------------------------------------------------------

    def _get_exact_key(self, tender):

        for field in [
            "source_tender_id",
            "tenderprocid",
            "tcno",
            "tender_ref_no"
        ]:

            value = getattr(tender, field, None)

            if value:

                return (
                    f"{field}:"
                    f"{self._normalize(value)}"
                )

        return None

    # --------------------------------------------------------
    # NORMALIZATION
    # --------------------------------------------------------

    def _normalize(self, value):

        if not value:
            return ""

        return " ".join(
            str(value).lower().strip().split()
        )

    def _normalize_url(self, url):

        if not url:
            return None

        try:

            parsed = urlparse(
                str(url).strip()
            )

            if parsed.scheme not in ("http", "https"):
                return None

            if not parsed.netloc:
                return None

            return (
                parsed.netloc.lower()
                + parsed.path.rstrip("/").lower()
            )

        except Exception:
            return None

    # --------------------------------------------------------
    # SIMILAR TENDER MATCHING
    # --------------------------------------------------------

        
    def _find_similar(self, tender, tenders):

        identifier_fields = [
            "source_tender_id",
            "tenderprocid",
            "tcno",
            "tender_ref_no",
        ]

        title = self._normalize(tender.title)
        company = self._normalize(tender.company_name)

        for existing in tenders:

            # Never merge records when the same identifier field
            # contains different non-empty values.
            conflicting_identifier = any(
                self._normalize(getattr(tender, field, None))
                and self._normalize(getattr(existing, field, None))
                and self._normalize(getattr(tender, field, None))
                    != self._normalize(getattr(existing, field, None))
                for field in identifier_fields
            )

            if conflicting_identifier:
                continue

            existing_title = self._normalize(existing.title)
            existing_company = self._normalize(existing.company_name)

            # Match only by exact title + organization.
            # A shared listing/source URL is not sufficient.
            if (
                title
                and company
                and title == existing_title
                and company == existing_company
            ):
                return existing

        return None


    # --------------------------------------------------------
    # URL MATCHING
    # --------------------------------------------------------

    def _same_url(self, a, b):

        urls_a = {
            self._normalize_url(a.official_tender_url),
            self._normalize_url(a.tender_document_url),
            self._normalize_url(a.description_url),
            self._normalize_url(a.original_source),
        }

        urls_b = {
            self._normalize_url(b.official_tender_url),
            self._normalize_url(b.tender_document_url),
            self._normalize_url(b.description_url),
            self._normalize_url(b.original_source),
        }

        return bool(
            (urls_a & urls_b) - {None}
        )

    # ========================================================
    # MERGING
    # ========================================================

    def _merge(self, target, source):

        # Preserve existing normalized fields.
        # Fill only missing values.

        for field in type(target).model_fields:

            if field in ("raw_data", "evidence"):
                continue

            old = getattr(target, field, None)

            new = getattr(source, field, None)

            if old is None and new is not None:

                setattr(target, field, new)

        self._merge_raw_data(
            target,
            source
        )

        self._merge_evidence(
            target,
            source
        )

    # --------------------------------------------------------
    # RAW DATA MERGING
    # --------------------------------------------------------

    def _merge_raw_data(self, target, source):

        target_raw = target.raw_data

        source_raw = source.raw_data

        for field in type(target_raw).model_fields:

            old = getattr(target_raw, field, None)

            new = getattr(source_raw, field, None)

            # Merge list fields without losing existing entries.
            if isinstance(old, list) and isinstance(new, list):

                self._merge_list(old, new)

                continue

            # Fill missing scalar fields only.
            if old is None and new is not None:

                setattr(target_raw, field, new)

    # --------------------------------------------------------
    # GENERIC LIST MERGING
    # --------------------------------------------------------

    def _merge_list(self, target_list, source_list):

        existing = {
            self._item_key(item)
            for item in target_list
        }

        for item in source_list:

            key = self._item_key(item)

            if key not in existing:

                target_list.append(item)

                existing.add(key)

    def _item_key(self, item):

        if hasattr(item, "model_dump"):

            return str(
                item.model_dump(
                    mode="json"
                )
            )

        return str(item)

    # --------------------------------------------------------
    # EVIDENCE MERGING
    # --------------------------------------------------------

    def _merge_evidence(self, target, source):

        existing = {
            (
                evidence.field,
                evidence.value,
                evidence.source_url
            )

            for evidence in target.evidence
        }

        for evidence in source.evidence:

            key = (
                evidence.field,
                evidence.value,
                evidence.source_url
            )

            if key not in existing:

                target.evidence.append(evidence)

                existing.add(key)
