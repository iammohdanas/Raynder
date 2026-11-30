
import logging
import json
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, Field

from Raynder import settings
from ai.services.qualification.company_credentials import COMPANY_CREDENTIALS

logger = logging.getLogger(__name__)



class RecommendationSectionAssessment(BaseModel):
    score: int = Field(ge=0, le=100)
    assessment: Literal[
        "STRONG",
        "MODERATE",
        "WEAK",
        "NEEDS_REVIEW",
    ]
    reasoning: str


class RecommendationSectionAssessments(BaseModel):
    technical: RecommendationSectionAssessment
    financial: RecommendationSectionAssessment
    general: RecommendationSectionAssessment
    consortium: RecommendationSectionAssessment
    spv: RecommendationSectionAssessment


class TenderRecommendationResult(BaseModel):
    recommendation: Literal[
        "GO",
        "CONDITIONAL_GO",
        "NO_GO",
        "NEEDS_REVIEW",
    ]

    recommendation_score: int = Field(ge=0, le=100)

    confidence: Literal["HIGH", "MEDIUM", "LOW"]

    executive_summary: str

    section_assessment: RecommendationSectionAssessments

    strengths: list[str]
    major_risks: list[str]
    mandatory_blockers: list[str]
    information_gaps: list[str]
    action_items: list[str]
    recommendation_reasons: list[str]

class TenderRecommendationService:

    def __init__(self):
        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
        )

        self.deployment = settings.AZURE_OPENAI_DEPLOYMENT_NAME

    def generate(self, pq_result):

        logger.info(
            "Generating tender recommendation | tender_id=%s",
            pq_result.get("tender_id"),
        )

        instructions = """
        You are a Tender Qualification and Recommendation Agent.

        Your responsibility is to evaluate whether the company should pursue
        the tender based on the complete PQ analysis and company credentials.

        INPUT:
        1. Complete tender PQ extraction.
        2. Complete PQ comparison across five categories.
        3. Company credentials.

        EVALUATE THESE FIVE CATEGORIES:

        1. Technical Criteria
        2. Financial Criteria
        3. General Eligibility
        4. Consortium / JV Rules
        5. SPV / Project Company Requirements

        IMPORTANT EVALUATION RULES:

        1. Do not calculate the recommendation score by dividing the number
        of MEETS criteria by total criteria.

        2. Evaluate the importance and severity of each requirement.

        3. Identify mandatory requirements separately from optional,
        conditional and administrative requirements.

        4. A confirmed mandatory failure is a serious blocker.

        5. Missing evidence is not automatically a failure.
        Distinguish between:
        - Actual failure.
        - Missing information.
        - Requirement that needs clarification.

        6. Evaluate whether consortium/JV or SPV arrangements could
        reasonably address a qualification gap. Do not assume that
        these arrangements exist or are available without evidence.

        7. Pay particular attention to financial thresholds, technical
        experience, ownership requirements and eligibility restrictions.

        8. Preserve contradictions in tender conditions. Do not silently
        resolve conflicting clauses.

        9. Never invent company credentials, financial figures,
        project experience or supporting evidence.

        10. If the available information is insufficient to make a
            reliable decision, use NEEDS_REVIEW.

        RECOMMENDATION CATEGORIES:

        GO:
        The company appears well positioned to meet the relevant
        qualification requirements.

        CONDITIONAL_GO:
        The tender appears feasible, but specific gaps, documents,
        clarifications or arrangements must be addressed.

        NO_GO:
        There are confirmed material mandatory qualification blockers
        that make participation infeasible based on available evidence.

        NEEDS_REVIEW:
        Important information is missing or tender conditions are
        ambiguous or contradictory.

        SCORING:

        Return an overall score from 0 to 100.

        This score represents overall PQ qualification feasibility
        and readiness, NOT the percentage of criteria passed.

        Consider:
        - Mandatory eligibility.
        - Technical capability.
        - Financial capability.
        - General eligibility.
        - Consortium/JV feasibility.
        - SPV/project company feasibility.
        - Evidence completeness.
        - Severity and resolvability of gaps.

        Use section scores to explain the assessment.
        The overall recommendation must be consistent with the score,
        confidence and identified blockers.

        SECTION ASSESSMENT OUTPUT:

        Return section_assessment as an object containing exactly
        these five keys:

        - technical
        - financial
        - general
        - consortium
        - spv

        Each section must contain:
        - score: integer from 0 to 100
        - assessment: STRONG, MODERATE, WEAK or NEEDS_REVIEW
        - reasoning: concise explanation

        All five sections are mandatory in the output.

        If information for a section is unavailable, return:
        score = 0
        assessment = NEEDS_REVIEW
        reasoning = explain what information is missing.

        All list fields must be returned as arrays.
        Return empty arrays when there are no items.

        OUTPUT:
        Provide concise, decision-oriented reasoning.
        Every identified blocker or major risk must be supported by
        the supplied PQ analysis or company credentials.

        Do not evaluate commercial attractiveness, profitability,
        tender pricing or expected project margins in this version.
        """

        user_input = {
            "company_credentials": COMPANY_CREDENTIALS,
            "pq_extraction": pq_result.get("extraction"),
            "pq_comparison": pq_result.get("comparison"),
            "pq_overall_status": pq_result.get("overall_status"),
            "pq_summary": pq_result.get("summary"),
            "pq_critical_gaps": pq_result.get("critical_gaps", []),
        }

        response = self.client.responses.parse(
            model=self.deployment,
            input=[
                {
                    "role": "system",
                    "content": instructions,
                },
                {
                    "role": "user",
                    "content": (
                        "Evaluate this tender and generate "
                        "a structured recommendation:\n\n"
                        + json.dumps(user_input, indent=2, default=str)
                    ),
                },
            ],
            text_format=TenderRecommendationResult,
        )

        parsed = response.output_parsed

        if parsed is None:
            raise RuntimeError(
                "LLM did not return a structured tender recommendation."
            )

        result = parsed.model_dump()

        logger.info(
            "Tender recommendation generated | tender_id=%s | "
            "recommendation=%s | score=%s",
            pq_result.get("tender_id"),
            result["recommendation"],
            result["recommendation_score"],
        )

        return result
