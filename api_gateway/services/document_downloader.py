"""
Downloads verified tender documents into TenderDocument (your FileField storage).

Why download instead of storing the URL: many portal links (GePNIC / NIC
e-procurement in particular) are session-bound or expire. A file saved on
the day it was found stays usable; a stored URL often does not.
It also feeds DocumentChunk directly.

attachment_id = sha256(url), so re-running the sync never stores a duplicate.
"""

import hashlib
import logging
import os
import re
from urllib.parse import unquote, urlparse

from django.core.files.base import ContentFile

from ai.services.tender_verifier import TenderVerifier, safe_url, sniff_file
from api_gateway.models import Tender, TenderDocument

logger = logging.getLogger(__name__)

MAX_BYTES = 100 * 1024 * 1024
EXT_FOR_KIND = {"pdf": ".pdf", "zip": ".zip", "rar": ".rar", "doc/xls": ".doc", "7z": ".7z"}


def _filename(resp, url, doc_name, kind):
    cd = resp.headers.get("content-disposition", "")
    m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd, re.I)
    name = unquote(m.group(1)) if m else os.path.basename(unquote(urlparse(url).path))
    if not name or "." not in name:
        base = re.sub(r"[^\w\- ]+", "", doc_name or "document").strip() or "document"
        name = base[:80] + EXT_FOR_KIND.get(kind, "")
    return re.sub(r"[^\w.\- ]+", "_", name)[:200]


class TenderDocumentDownloader:

    def __init__(self):
        self.http = TenderVerifier()   # reuse its session, UA and gov SSL handling

    def download_for(self, tender: Tender, links: list) -> int:
        saved = 0
        for link in links or []:
            url = safe_url(link.get("document_url"))
            if not url:
                continue
            aid = hashlib.sha256(url.encode()).hexdigest()
            if TenderDocument.objects.filter(tender=tender, attachment_id=aid).exists():
                continue
            try:
                r = self.http.get(url, stream=True)
                if r.status_code != 200:
                    logger.info("[docs] %s HTTP %s", url, r.status_code)
                    continue
                buf = bytearray()
                for chunk in r.iter_content(chunk_size=64 * 1024):
                    buf += chunk
                    if len(buf) > MAX_BYTES:
                        raise ValueError("file larger than limit")
                r.close()
                kind = sniff_file(bytes(buf[:8]))
                if not kind:
                    logger.info("[docs] %s is not a file (skipped)", url)
                    continue

                name = _filename(r, url, link.get("document_name"), kind)
                label = f"{link.get('document_type') or ''} {name}".lower()
                dtype = (TenderDocument.DocumentType.CORRIGENDUM
                         if ("corrig" in label or "amend" in label)
                         else TenderDocument.DocumentType.TENDER)

                TenderDocument.objects.create(
                    tender=tender,
                    file=ContentFile(bytes(buf), name=name),
                    original_filename=name[:255],
                    document_type=dtype,
                    attachment_id=aid,
                )
                saved += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("[docs] failed %s: %s", url, exc)

        if saved:
            Tender.objects.filter(pk=tender.pk).update(document_available=True)
        return saved
