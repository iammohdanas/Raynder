"""
Deterministic verification of AI-discovered tenders. No LLM in here.

The AI's closing_date is treated as a HINT, never as the answer.

For each candidate tender:
1. DEADLINE: read from the official page (only the part of the page about
   THIS tender) and from the tender's own documents. Code parses the dates
   next to "last date / bid due / closing / submission end" and takes the
   latest one (extensions push it later). No proof = not live (strict mode).
2. REAL TENDER: the official page must mention the tender's ID / reference /
   title, or one of its documents must.
3. DOCUMENTS: each link must
     a) return real file bytes (PDF/ZIP/RAR/DOC/XLS; HTML pages rejected), and
     b) BELONG to this tender: the file's text (or the names inside a ZIP)
        must contain the tender ID / reference number, or most of the
        distinctive title words. A valid PDF of another tender is rejected.
"""

import io
import ipaddress
import logging
import re
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import List, Optional
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

import requests
import urllib3

try:
    from pypdf import PdfReader
except ImportError:  # pip install pypdf
    PdfReader = None

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

FILE_MAGIC = [
    (b"%PDF", "pdf"),
    (b"PK\x03\x04", "zip"),          # zip, docx, xlsx
    (b"Rar!", "rar"),
    (b"\xd0\xcf\x11\xe0", "doc/xls"),
    (b"7z\xbc\xaf", "7z"),
]

PLACEHOLDER_RE = re.compile(r"(xxxx|example\.(com|org)|dummy|placeholder|/tbd|[<>{}\s])", re.I)
CLOSED_STAGES = {"CLOSED", "RESULT_DECLARED", "AWARDED", "CANCELLED", "ANNULLED", "UPCOMING"}
INSECURE_SSL_OK_SUFFIXES = (".gov.in", ".nic.in")

MAX_DOC_BYTES = 25 * 1024 * 1024     # bytes downloaded per document for checking
PDF_PAGES_TO_READ = 4

# Words too common to prove a document belongs to a specific tender
GENERIC_WORDS = set("""
solar wind power energy tender tenders project projects selection developer developers
request rfs rfp rfq nit notice inviting bid bids bidding supply installation commissioning
grid connected capacity based basis through competitive india indian limited ltd corporation
company government state central plant plants system systems with from under scheme
renewable hybrid storage battery battery energy procurement design engineering construction
operation maintenance years year phase tranche package invitation open domestic ists
""".split())

# ---------------------------------------------------------------- dates

MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
DATE_RE = re.compile(
    r"(?P<iso>\b20\d{2}-\d{1,2}-\d{1,2}\b)"
    r"|(?P<dmy>\b\d{1,2}[./-]\d{1,2}[./-](?:20)?\d{2}\b)"
    rf"|(?P<dmon>\b\d{{1,2}}(?:st|nd|rd|th)?[\s.-]*(?:{MONTHS})[a-z]*[\s.,-]*20\d{{2}}\b)"
    rf"|(?P<mond>\b(?:{MONTHS})[a-z]*\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+20\d{{2}}\b)",
    re.I,
)

DEADLINE_KEY_RE = re.compile(
    r"(last\s+date|due\s+date|bid\s+due|closing\s+date|bid\s+closing|"
    r"submission\s+(?:end|closing|deadline)|bid\s+submission|end\s+date|"
    r"deadline|last\s+day|online\s+submission|offline\s+submission)",
    re.I,
)
NOT_DEADLINE_RE = re.compile(r"(start|opening|open\s+date|pre[-\s]?bid|publish|sale\s+of|issue|download\s+start)", re.I)


def today_ist() -> date:
    return datetime.now(IST).date()


def parse_date(value) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, date):
        return value
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", str(value).strip(), flags=re.I)
    s = re.sub(r"[,]", " ", s)
    s = " ".join(s.split())
    fmts = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y", "%d.%m.%y",
            "%d %B %Y", "%d %b %Y", "%d-%b-%Y", "%d-%B-%Y", "%d.%b.%Y", "%B %d %Y", "%b %d %Y",
            "%b. %d %Y", "%d %b. %Y")
    for fmt in fmts:
        try:
            d = datetime.strptime(s, fmt).date()
            if 2020 <= d.year <= 2035:
                return d
        except ValueError:
            continue
    try:
        d = datetime.strptime(s[:10], "%Y-%m-%d").date()
        return d if 2020 <= d.year <= 2035 else None
    except ValueError:
        return None


def date_variants(d: date) -> List[str]:
    day, mon, mon_s, yr = d.day, d.strftime("%B"), d.strftime("%b"), d.year
    return [
        d.strftime("%Y-%m-%d"), d.strftime("%d-%m-%Y"), d.strftime("%d/%m/%Y"),
        d.strftime("%d.%m.%Y"), f"{day:02d}-{mon_s}-{yr}", f"{day}-{mon_s}-{yr}",
        f"{day:02d} {mon} {yr}", f"{day} {mon} {yr}", f"{day:02d} {mon_s} {yr}",
        f"{day} {mon_s} {yr}", f"{mon} {day}, {yr}", f"{mon_s} {day}, {yr}",
    ]


def find_deadlines(text: str) -> List[date]:
    """Dates that appear shortly after a 'deadline' phrase (not start/opening/pre-bid)."""
    found = []
    for m in DEADLINE_KEY_RE.finditer(text):
        lead = text[max(0, m.start() - 40):m.end() + 15]
        if NOT_DEADLINE_RE.search(lead):
            continue
        window = text[m.end():m.end() + 120]
        dm = DATE_RE.search(window)
        if dm:
            d = parse_date(dm.group(0))
            if d:
                found.append(d)
    return found


# ---------------------------------------------------------------- text helpers

def normalize_text(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9/._-]+", " ", (s or "").lower()).split())


def compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def distinctive_words(title: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (title or "").lower())
            if len(w) > 3 and w not in GENERIC_WORDS and not w.isdigit()} | \
           {w for w in re.findall(r"\d{2,}", title or "")}   # numbers like 1200 (MW) are distinctive


def id_tokens(tender) -> List[str]:
    out = []
    for v in (tender.source_tender_id, tender.tender_ref_no):
        c = compact(v)
        if c and len(c) >= 6:
            out.append(c)
    return out


def safe_url(url: Optional[str]) -> Optional[str]:
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    if len(url) > 1000 or PLACEHOLDER_RE.search(url):
        return None
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return None
    host = p.hostname.lower()
    if host == "localhost" or host.endswith(".local"):
        return None
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return None
    except ValueError:
        pass
    return url


def sniff_file(head: bytes) -> Optional[str]:
    for magic, kind in FILE_MAGIC:
        if head.startswith(magic):
            return kind
    return None


def extract_text(data: bytes, kind: str) -> str:
    """Best-effort text from a document. Empty string = could not read (scanned PDF, RAR...)."""
    try:
        if kind == "pdf" and PdfReader:
            reader = PdfReader(io.BytesIO(data))
            return " ".join((p.extract_text() or "") for p in reader.pages[:PDF_PAGES_TO_READ])
        if kind == "zip":
            zf = zipfile.ZipFile(io.BytesIO(data))
            names = zf.namelist()
            parts = [" ".join(names)]
            if "word/document.xml" in names:                       # docx
                parts.append(re.sub(r"<[^>]+>", " ", zf.read("word/document.xml").decode("utf8", "ignore")))
            elif "xl/sharedStrings.xml" in names:                  # xlsx
                parts.append(re.sub(r"<[^>]+>", " ", zf.read("xl/sharedStrings.xml").decode("utf8", "ignore")))
            else:                                                  # archive: read first PDFs inside
                for n in [n for n in names if n.lower().endswith(".pdf")][:2]:
                    info = zf.getinfo(n)
                    if info.file_size <= MAX_DOC_BYTES:
                        parts.append(extract_text(zf.read(n), "pdf"))
            return " ".join(parts)
    except Exception as exc:  # noqa: BLE001
        logger.debug("text extraction failed: %s", exc)
    return ""


# ---------------------------------------------------------------- report

@dataclass
class VerificationReport:
    status: str = "pending"   # live | expired | closed_stage | deadline_unconfirmed | unconfirmed
    is_live: bool = False
    closing_date: Optional[str] = None        # the deadline the CODE established
    ai_closing_date: Optional[str] = None     # what the model claimed
    deadline_source: Optional[str] = None
    deadline_candidates: list = field(default_factory=list)
    page_url: Optional[str] = None
    page_fetched: bool = False
    page_mentions_tender: bool = False
    valid_documents: list = field(default_factory=list)
    rejected_documents: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    checked_on: Optional[str] = None

    def as_dict(self) -> dict:
        return asdict(self)


class TenderVerifier:

    def __init__(self, today: Optional[date] = None, timeout: int = 25,
                 allow_insecure_gov_ssl: bool = True,
                 require_confirmation: bool = True,
                 require_deadline_proof: bool = True,
                 keep_unreadable_docs_with_id_in_name: bool = True):
        self.today = today or today_ist()
        self.timeout = timeout
        self.allow_insecure_gov_ssl = allow_insecure_gov_ssl
        self.require_confirmation = require_confirmation
        self.require_deadline_proof = require_deadline_proof
        self.keep_unreadable_docs_with_id_in_name = keep_unreadable_docs_with_id_in_name
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "*/*"})

    # ------------------------------------------------------------------ HTTP

    def get(self, url: str, stream: bool = False) -> requests.Response:
        try:
            return self.session.get(url, timeout=self.timeout, stream=stream, allow_redirects=True)
        except requests.exceptions.SSLError:
            host = (urlparse(url).hostname or "").lower()
            if self.allow_insecure_gov_ssl and host.endswith(INSECURE_SSL_OK_SUFFIXES):
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                return self.session.get(url, timeout=self.timeout, stream=stream,
                                        allow_redirects=True, verify=False)
            raise

    def fetch_file(self, url: str):
        """Returns (bytes, kind, error)."""
        try:
            r = self.get(url, stream=True)
        except requests.RequestException as exc:
            return None, None, f"request failed: {type(exc).__name__}"
        try:
            if r.status_code != 200:
                return None, None, f"HTTP {r.status_code}"
            buf = bytearray()
            for chunk in r.iter_content(chunk_size=64 * 1024):
                buf += chunk
                if len(buf) >= MAX_DOC_BYTES:
                    break
            data = bytes(buf)
            kind = sniff_file(data[:8])
            if kind:
                return data, kind, None
            if data.lstrip()[:20].lower().startswith((b"<!doc", b"<html")) or \
                    "html" in r.headers.get("content-type", "").lower():
                return None, None, "returns an HTML page (login/CAPTCHA/listing/error), not a file"
            return None, None, "unrecognised content"
        finally:
            r.close()

    # ------------------------------------------------------------ relevance

    def text_matches_tender(self, text: str, tender) -> tuple[bool, str]:
        if not text.strip():
            return False, "no readable text"
        c = compact(text)
        for tok in id_tokens(tender):
            if tok in c:
                return True, "tender ID/reference found in document"
        words = distinctive_words(tender.title)
        if len(words) >= 2:
            low = text.lower()
            hit = sum(1 for w in words if w in low) / len(words)
            if hit >= 0.7:
                return True, f"{hit:.0%} of distinctive title words found"
            return False, f"belongs to another tender? only {hit:.0%} title words, no ID match"
        return False, "no ID match and title not distinctive enough"

    def check_document(self, link, tender) -> dict:
        entry = link.model_dump()
        url = safe_url(entry.get("document_url"))
        if not url or urlparse(url).path in ("", "/"):
            entry["rejected_reason"] = "invalid, placeholder or homepage URL"
            return entry
        data, kind, err = self.fetch_file(url)
        if err:
            entry["rejected_reason"] = err
            return entry
        entry["file_format"] = entry.get("file_format") or kind

        text = extract_text(data, kind)
        ok, why = self.text_matches_tender(text, tender)
        if ok:
            entry["relevance"] = why
            entry["_text"] = text                       # used for deadline extraction, removed later
            return entry

        if why == "no readable text" and self.keep_unreadable_docs_with_id_in_name:
            name = compact(unquote(url) + " " + (entry.get("document_name") or ""))
            if any(tok in name for tok in id_tokens(tender)):
                entry["relevance"] = "unreadable file, tender ID in file name/URL"
                return entry
        entry["rejected_reason"] = f"not this tender: {why}"
        return entry

    # ------------------------------------------------------------ page

    def page_section_for_tender(self, text: str, tender) -> tuple[Optional[str], bool]:
        """Returns (text to read deadlines from, page_mentions_tender).
        On a listing page with many tenders, only the part around THIS tender's ID."""
        c_text = text.lower()
        # locate the ID in the raw text (tolerant to separators)
        for v in (tender.source_tender_id, tender.tender_ref_no):
            if not v or len(compact(v)) < 6:
                continue
            pattern = r"[\W_]*".join(re.escape(ch) for ch in compact(v))
            m = re.search(pattern, c_text)
            if m:
                return text[max(0, m.start() - 1500): m.end() + 1500], True

        words = distinctive_words(tender.title)
        mentions = bool(words) and sum(1 for w in words if w in c_text) / len(words) >= 0.7
        if not mentions:
            return None, False
        # no ID anchor: only trust page dates if the page looks like a single-tender page
        if len(find_deadlines(text)) <= 2:
            return text, True
        return None, True

    def check_page(self, tender, report):
        """Returns (deadline dates found for this tender, full page text)."""
        url = safe_url(tender.official_tender_url) or safe_url(tender.closing_date_source_url)
        if not url:
            report.reasons.append("no official page URL")
            return [], ""
        report.page_url = url
        try:
            r = self.get(url)
        except requests.RequestException as exc:
            report.reasons.append(f"official page unreachable: {type(exc).__name__}")
            return [], ""
        if r.status_code != 200:
            report.reasons.append(f"official page HTTP {r.status_code}")
            return [], ""
        report.page_fetched = True

        kind = sniff_file(r.content[:8])
        text = extract_text(r.content, kind) if kind else html_to_text(r.text)
        section, mentions = self.page_section_for_tender(text, tender)
        report.page_mentions_tender = mentions
        if not mentions:
            report.reasons.append("official page does not mention this tender")
            return [], text
        return (find_deadlines(section) if section else []), text

    # ------------------------------------------------------------------ main

    def verify(self, tender) -> VerificationReport:
        report = VerificationReport(checked_on=self.today.isoformat())
        ai_date = parse_date(tender.closing_date)
        report.ai_closing_date = ai_date.isoformat() if ai_date else None

        if tender.opportunity_stage in CLOSED_STAGES:
            report.status = "closed_stage"
            report.reasons.append(f"stage is {tender.opportunity_stage}")
            return report
        if ai_date and ai_date < self.today:
            report.status = "expired"
            report.closing_date = ai_date.isoformat()
            report.reasons.append(f"AI-reported deadline {ai_date} already passed")
            return report

        # official page
        page_dates, page_text = self.check_page(tender, report)
        candidates = [("official page", d) for d in page_dates]

        # documents (file + relevance), and deadlines inside relevant docs
        seen = set()
        for link in tender.tender_documents:
            u = (link.document_url or "").strip()
            if u in seen:
                continue
            seen.add(u)
            entry = self.check_document(link, tender)
            if "rejected_reason" in entry:
                report.rejected_documents.append(entry)
                continue
            text = entry.pop("_text", "")
            if text:
                candidates += [(f"document: {entry.get('document_name') or u}", d)
                               for d in find_deadlines(text)]
            report.valid_documents.append(entry)

        report.deadline_candidates = sorted({d.isoformat() for _, d in candidates})

        # establish the deadline - latest date found next to a deadline phrase
        deadline = None
        if candidates:
            src, deadline = max(candidates, key=lambda x: x[1])
            report.deadline_source = src
        elif ai_date and report.page_mentions_tender:
            # model's date, accepted only if that exact date is printed on the official page
            low = page_text.lower()
            if any(v.lower() in low for v in date_variants(ai_date)):
                deadline, report.deadline_source = ai_date, "AI date, seen on official page"

        if deadline is None:
            if self.require_deadline_proof:
                report.status = "deadline_unconfirmed"
                report.reasons.append("deadline not found on official page or in tender documents")
                return report
            deadline = ai_date
            report.deadline_source = "AI only (unverified)"

        report.closing_date = deadline.isoformat() if deadline else None
        if deadline and deadline < self.today:
            report.status = "expired"
            report.reasons.append(f"official deadline {deadline} already passed "
                                  f"(AI said {report.ai_closing_date})")
            return report

        confirmed = report.page_mentions_tender or bool(report.valid_documents)
        if confirmed or not self.require_confirmation:
            report.status, report.is_live = "live", True
        else:
            report.status = "unconfirmed"
            report.reasons.append("neither the official page nor any document confirms this tender")
        return report
