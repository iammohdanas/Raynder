from ai.services.tender_research import TenderResearchService
from api_gateway.mappers.ai_discovery import AITenderMapper


def fetch_ai_tenders(location="India"):
    out = TenderResearchService().research(location=location)

    tenders = [AITenderMapper.map(v.tender, v.report) for v in out["kept"]]

    # Small, JSON-safe summary of what was dropped and why (for logs / admin).
    dropped = [
        {
            "title": v.tender.title,
            "issuer": v.tender.company_name,
            "status": v.report.status,
            "closing_date": v.report.closing_date,
            "reasons": v.report.reasons[:3],
        }
        for v in out["dropped"]
    ]

    return {
        "source": "ai_discovery",
        "tenders": tenders,
        "total_fetched": out["raw_count"],
        "unique_tenders": out["unique_count"],
        "status_counts": out["status_counts"],
        "dropped": dropped,
        "failed_tracks": out["failed_tracks"],
    }
