
import logging

from ai.services.qualification.pq_extraction_service import (PQExtractionService,)
from ai.services.qualification.pq_comparison_service import (PQComparisonService,)
from ai.services.qualification.tender_recommendation_service import (TenderRecommendationService,)

logger = logging.getLogger(__name__)


class PQAnalysisService:

    @classmethod
    def analyze(cls, tender_id):
        logger.info("Starting PQ analysis | tender_id=%s",tender_id,)

        # 1. Extract PQ criteria.
        extraction = PQExtractionService().extract(tender_id)

        if extraction.get("insufficient_evidence"):
            return {
                "tender_id": tender_id,
                "status": "INSUFFICIENT_EVIDENCE",
                "overall_status": "INSUFFICIENT_EVIDENCE",
                "extraction": extraction,
                "comparison": None,
                "recommendation": None,
            }

        # 2. Compare criteria against company credentials.
        comparison = PQComparisonService().compare(extraction)
        pq_result = {
            "tender_id": tender_id,
            "status": comparison.get("overall_status"),
            "overall_status": comparison.get("overall_status"),
            "summary": comparison.get("summary"),
            "critical_gaps": comparison.get("critical_gaps", []),
            "extraction": extraction,
            "comparison": comparison,
        }
        logger.info("PQ comparison completed | tender_id=%s | status=%s", tender_id, comparison.get("overall_status"),)

        # 3. Generate tender recommendation.
        try:
            recommendation = TenderRecommendationService().generate(pq_result)
        except Exception as exc:
            logger.exception("Tender recommendation generation failed | tender_id=%s", tender_id,)
            recommendation = {"status": "FAILED","error": str(exc),}
        pq_result["recommendation"] = recommendation
        logger.info("PQ analysis pipeline completed | tender_id=%s",tender_id,)
        return pq_result
