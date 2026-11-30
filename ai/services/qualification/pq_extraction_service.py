#1st step: Retrieve relevant document passages using the DocumentRetrievalService.
import logging

from openai import OpenAI
from pydantic import BaseModel, Field

from Raynder import settings
from ai.services.documents.document_retrieval_service import (
    DocumentRetrievalService,
)

logger = logging.getLogger(__name__)


class PQCriterion(BaseModel):
    criterion: str
    requirement: str
    short_requirement: str

    operator: str | None = None
    required_value: float | None = None
    unit: str | None = None
    currency: str | None = None
    financial_years: int | None = None
    completion_status: str | None = None

    source_document: str
    page_number: int | None = None
    chunk_id: str
    evidence_quote: str


class PQExtractionResult(BaseModel):
    technical_criteria: list[PQCriterion] = Field(default_factory=list)
    financial_criteria: list[PQCriterion] = Field(default_factory=list)
    general_criteria: list[PQCriterion] = Field(default_factory=list)
    consortium_criteria: list[PQCriterion] = Field(default_factory=list)
    spv_criteria: list[PQCriterion] = Field(default_factory=list)


class PQExtractionService:

    RETRIEVAL_QUERIES = [
            # 1. Technical
            "Technical qualification, BESS and renewable energy technology, "
            "commercially established operational technology, commissioning, "
            "technology tie-up, Format 6.7 and Format 6.9",

            # 2. Financial
            "Financial eligibility, net worth, annual turnover, PBDIT, "
            "working capital, line of credit, audited financial statements, "
            "financial year, block-wise financial thresholds",

            # 3. General
            "General bidder eligibility, company incorporation, LLP eligibility, "
            "blacklisting, wilful defaulter, insolvency CIRP, litigation, "
            "land-border restrictions, conflict of interest, MoA and cybersecurity",

            # 4. Consortium / JV
            "Consortium and joint venture eligibility, lead member, voting rights, "
            "equity commitment, financial qualification, consortium agreement, "
            "power of attorney, integrity pact and partner guarantees",

            # 5. SPV / Project Company
            "Special purpose vehicle SPV, project company formation, "
            "ownership percentage, subsidiary requirements, shareholding, "
            "controlling shareholder, change of control, promoter restrictions "
            "and lender substitution",
        ]

    def __init__(self):
        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
        )

        self.deployment = settings.AZURE_OPENAI_DEPLOYMENT_NAME
        self.retrieval = DocumentRetrievalService()

    def retrieve_pq_contexts(self, tender_id):

        unique_chunks = {}

        for query in self.RETRIEVAL_QUERIES:
            results = self.retrieval.search(
                tender_id=tender_id,
                query=query,
                limit=8,
            )

            for result in results:
                chunk_id = result.get("chunk_id")

                if not chunk_id:
                    continue

                existing = unique_chunks.get(chunk_id)

                current_score = result.get(
                    "rerank_score",
                    result.get("score", 0),
                )

                existing_score = (
                    existing.get("rerank_score", existing.get("score", 0))
                    if existing else -1
                )

                if existing is None or current_score > existing_score:
                    unique_chunks[chunk_id] = result

        return list(unique_chunks.values())

    def extract(self, tender_id):

        contexts = self.retrieve_pq_contexts(tender_id)

        if not contexts:
            return {
                "tender_id": tender_id,
                "technical_criteria": [],
                "financial_criteria": [],
                "general_criteria": [],
                "consortium_criteria": [],
                "spv_criteria": [],
                "insufficient_evidence": True,
            }

        source_passages = []

        for index, item in enumerate(contexts, start=1):
            source_passages.append(
                f"[S{index}]\n"
                f"Document: {item.get('document')}\n"
                f"Page: {item.get('page')}\n"
                f"Chunk ID: {item.get('chunk_id')}\n"
                f"Passage:\n{item.get('text')}"
            )

        instructions = """Classify every extracted requirement into exactly one of these five categories:

                1. technical_criteria
                - Technical experience and project execution
                - BESS / renewable energy technology requirements
                - Commercially established and operational technology
                - Technology declarations and tie-ups

                2. financial_criteria
                - Net worth
                - Annual turnover
                - PBDIT / profitability
                - Working capital and line of credit
                - Financial statements and financial-year conditions

                3. general_criteria
                - Incorporation and bidder eligibility
                - Blacklisting, insolvency and litigation
                - Land-border restrictions
                - Conflict of interest
                - MoA, cybersecurity and statutory declarations

                4. consortium_criteria
                - Consortium / JV eligibility
                - Lead member and controlling shareholding
                - Equity commitment and financial contribution
                - Consortium agreement, PoA and Board Resolutions
                - Integrity Pact and partner-wise PBG

                5. spv_criteria
                - SPV / Project Company formation
                - Ownership and shareholding requirements
                - Subsidiary and controlling-shareholder conditions
                - Change-of-control restrictions
                - Lender-led promoter substitution

                For every criterion:
                - criterion: short name of the eligibility requirement.
                - short_requirement: one concise, readable statement suitable for a UI tab.
                - requirement: complete requirement with all thresholds, conditions,
                exceptions and applicable clauses.
                - Do not omit important values, dates, formats or conditions when
                generating short_requirement.
                - Keep separate requirements as separate criteria.
                - Do not merge unrelated criteria.
                - Do not classify EMD, tender fee or bid security as PQ eligibility.

                Use only supplied passages. Preserve source references and evidence quotes.
                """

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
                        f"Tender ID: {tender_id}\n\n"
                        "Tender document passages:\n\n"
                        + "\n\n".join(source_passages)
                    ),
                },
            ],
            text_format=PQExtractionResult,
            temperature=0,
        )

        parsed = response.output_parsed

        if parsed is None:
            raise RuntimeError(
                "LLM did not return structured PQ extraction."
            )

        result = parsed.model_dump()
        category_keys = ("technical_criteria","financial_criteria","general_criteria","consortium_criteria","spv_criteria",)
        return {
            "tender_id": tender_id,
            **result,
            "insufficient_evidence": not any(
                result.get(key) for key in category_keys
            ),
        }
