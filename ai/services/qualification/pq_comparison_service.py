#2nd step: PQ Comparison Service: Compare the extracted PQ criteria against the company's credentials to determine qualification status.
import logging

from openai import OpenAI
from pydantic import BaseModel, Field

from Raynder import settings
from ai.services.qualification.company_credentials import COMPANY_CREDENTIALS

logger = logging.getLogger(__name__)


class PQComparisonItem(BaseModel):
    criterion: str
    category: str
    status: str

    short_requirement: str
    tender_requirement: str
    company_evidence: str
    explanation: str

    source_document: str
    page_number: int | None = None
    chunk_id: str
    evidence_quote: str


class PQComparisonResult(BaseModel):
    technical_results: list[PQComparisonItem] = Field(default_factory=list)
    financial_results: list[PQComparisonItem] = Field(default_factory=list)
    general_results: list[PQComparisonItem] = Field(default_factory=list)
    consortium_results: list[PQComparisonItem] = Field(default_factory=list)
    spv_results: list[PQComparisonItem] = Field(default_factory=list)

    overall_status: str
    summary: str
    critical_gaps: list[str] = Field(default_factory=list)


class PQComparisonService:

    def __init__(self):
        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
        )
        self.deployment = settings.AZURE_OPENAI_DEPLOYMENT_NAME

    def compare(self, extraction_result):

        instructions = """Compare all five categories independently:

                1. Technical criteria
                2. Financial criteria
                3. General eligibility
                4. Consortium / JV rules
                5. SPV / Project Company requirements

                For every extracted criterion:
                - Preserve the original criterion and its category.
                - Copy short_requirement into the comparison item's short_requirement.
                - Compare the complete tender requirement against company credentials.
                - Do not judge only from the short summary.
                - Preserve all financial thresholds, block-wise calculations,
                financial years and applicable conditions.
                - Assess consortium and SPV conditions separately.
                - Do not assume the company is eligible for consortium or SPV
                conditions unless supporting information is available.

                Return results in these exact fields:
                technical_results, financial_results, general_results,
                consortium_results and spv_results.

                Keep the existing allowed statuses:
                MEETS, DOES_NOT_MEET, PARTIALLY_MEETS and INSUFFICIENT_INFORMATION.

                Overall status:
                QUALIFIED, NOT_QUALIFIED or NEEDS_REVIEW.

                Missing information must not automatically mean NOT_QUALIFIED."""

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
                        "COMPANY CREDENTIALS:\n"
                        f"{COMPANY_CREDENTIALS}\n\n"
                        "EXTRACTED TENDER PQ CRITERIA:\n"
                        f"{extraction_result}"
                    ),
                },
            ],
            text_format=PQComparisonResult,
            temperature=0,
        )

        parsed = response.output_parsed

        if parsed is None:
            raise RuntimeError(
                "LLM did not return structured PQ comparison."
            )

        return parsed.model_dump()