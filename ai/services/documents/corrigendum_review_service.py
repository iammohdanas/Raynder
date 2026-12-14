import json
import logging
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, Field

from Raynder import settings
from ai.services.documents.document_retrieval_service import (
    DocumentRetrievalService,
)
from ai.services.summary.summary_keywords import SUMMARY_KEYWORDS
from ai.services.summary.tender_summary_service import TenderSummaryService


logger = logging.getLogger(__name__)


# ---------------------------------------------------------
# PYDANTIC SCHEMAS
# ---------------------------------------------------------

class CorrigendumCitation(BaseModel):
    source_id: str
    quote: str


class CorrigendumSectionReview(BaseModel):
    sr_no: int

    status: Literal[
        "changed",
        "same",
        "not_mentioned",
        "unclear",
        "conflicting",
    ]

    original_value: str = ""
    amended_value: str = ""
    change_description: str = ""

    citations: list[CorrigendumCitation] = Field(default_factory=list)


class CorrigendumBatchResponse(BaseModel):
    sections: list[CorrigendumSectionReview] = Field(
        default_factory=list
    )


# ---------------------------------------------------------
# CORRIGENDUM REVIEW SERVICE
# ---------------------------------------------------------

class CorrigendumReviewService:

    BATCH_SIZE = 8
    RETRIEVAL_LIMIT = 8

    def __init__(self):

        self.retrieval = DocumentRetrievalService()

        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
        )

        self.deployment = settings.AZURE_OPENAI_DEPLOYMENT_NAME

    @staticmethod
    def normalize_text(text):
        import re
        return re.sub(r"\s+", " ", text or "").strip()

    # -----------------------------------------------------
    # STEP 1: RETRIEVE CORRIGENDUM EVIDENCE FOR 74 KEYWORDS
    # -----------------------------------------------------

    def retrieve_evidence(self, tender_id):

        evidence = []

        for item in SUMMARY_KEYWORDS:

            results = self.retrieval.search(
                tender_id=tender_id,
                query=item["keyword"],
                limit=self.RETRIEVAL_LIMIT,
                document_type="CORRIGENDUM",
            )

            evidence.append({
                "sr_no": item["sr_no"],
                "heading": item["keyword"],
                "category": item.get("category"),
                "key_point": item.get("key_point"),
                "chunks": results or [],
            })

        logger.info(
            "Corrigendum retrieval completed | tender=%s | "
            "headings=%s | with_evidence=%s",
            tender_id,
            len(evidence),
            sum(bool(item["chunks"]) for item in evidence),
        )

        return evidence

    # -----------------------------------------------------
    # STEP 2: COMPARE ORIGINAL SUMMARY WITH CORRIGENDUM
    # -----------------------------------------------------

    def _compare_batch(self, batch, original_sections):

        source_lookup = {}
        batch_payload = []

        for heading in batch:

            sr_no = heading["sr_no"]
            original = original_sections.get(sr_no, {})

            sources = []

            for index, chunk in enumerate(
                heading["chunks"],
                start=1,
            ):

                source_id = f"C{sr_no}_S{index}"

                text = chunk.get("text", "")

                if not text:
                    continue

                source_lookup[source_id] = chunk

                sources.append({
                    "source_id": source_id,
                    "document": chunk.get("document"),
                    "page": chunk.get("page"),
                    "chunk_id": chunk.get("chunk_id"),
                    "text": text,
                })

            batch_payload.append({
                "sr_no": sr_no,
                "heading": heading["heading"],
                "category": heading.get("category"),
                "key_point": heading.get("key_point"),
                "original": {
                    "one_liner": original.get("one_liner", ""),
                    "summary": original.get("summary", ""),
                    "status": original.get("status", ""),
                },
                "corrigendum_evidence": sources,
                "allowed_source_ids": [
                    source["source_id"] for source in sources
                ],
            })

        system_prompt = """
            You are Raynder, an expert tender corrigendum comparison assistant.

            Your task is to compare ORIGINAL TENDER SUMMARY sections against
            CORRIGENDUM DOCUMENT EVIDENCE.

            The objective is to identify genuine amendments, not merely related
            information found in corrigendum documents.

            STRICT COMPARISON RULES:

            1. Compare every section independently using its sr_no and heading.

            2. Use only the original summary and supplied corrigendum evidence.

            3. Never modify or rewrite the original tender summary.

            4. A section can be marked 'changed' ONLY when the evidence explicitly
            changes a requirement, value, condition, date, entity, obligation,
            eligibility criterion or other matter covered by that section.

            5. Semantic similarity is NOT sufficient evidence of a change.
            A chunk mentioning a related subject does not automatically mean
            the corresponding section has been amended.

            6. Apply a strict section-relevance test:
            - Identify exactly what the original section describes.
            - Identify exactly what the corrigendum changes.
            - Confirm that the amendment directly affects that section.
            - If it does not, do not classify that section as changed.

            7. Do not propagate a general amendment across unrelated sections.
            For example, changing the name of an SPV does not automatically
            change connectivity requirements, transmission charges, grid
            standards or technical specifications.

            8. A single amendment may legitimately affect multiple sections,
            but each affected section must have its own direct justification.

            9. Distinguish between:
            - A substantive change to an existing requirement.
            - Introduction of a new requirement.
            - Administrative clarification or entity-name correction.
            - Information unrelated to the section.

            10. Do not classify an administrative clarification as a substantive
                change to unrelated contractual or technical requirements.

            DOCUMENT SEQUENCE AND CONFLICT DETECTION:

            11. Extract document dates and amendment dates from document content
                wherever available. Do not rely on filenames alone.

            12. Consider all supplied corrigendum documents together.

            13. A later amendment supersedes an earlier amendment only when the
                supplied evidence establishes that relationship.

            14. Compare the previous amended value stated in a later document
                against the value established by the earlier document.

            15. If a later document refers to a previous deadline, amount,
                quantity or condition that contradicts the earlier amendment,
                identify this discrepancy.

            16. Do not silently resolve contradictory values by assuming that
                the later document contains a typographical error.

            17. Use 'conflicting' when multiple supplied documents establish
                contradictory positions that cannot be reliably reconciled.

            18. When a final amended value is explicitly established but an
                intermediate reference is contradictory, report both facts and
                explain the discrepancy.

            19. Do not mark a superseded original value as a conflict merely
                because a later amendment explicitly replaces it.

            STATUS DEFINITIONS:

            - changed:
            An explicit amendment directly changes the original section.

            - same:
            Evidence explicitly confirms that the original position remains
            unchanged.

            - not_mentioned:
            No relevant amendment is established by the supplied evidence.

            - unclear:
            Relevant evidence exists but its effect cannot be established
            reliably.

            - conflicting:
            Multiple documents contain contradictory amendment information
            that cannot be reliably reconciled.

            EVIDENCE AND CITATION RULES:

            20. Every changed or conflicting result must have citations.

            21. Citations must use only the allowed_source_ids for that section.

            22. Quotes must be exact excerpts from supplied evidence.

            23. Use the minimum evidence necessary to establish each finding.

            24. Never invent dates, values, obligations, conditions or quotations.

            25. If evidence does not directly support a change, do not report it
                as changed.

            OUTPUT RULES:

            26. Return exactly one result for every requested sr_no.

            27. For changed and conflicting results, provide:
                - original_value
                - amended_value
                - change_description
                - citations

            28. For conflicting results, explicitly identify the conflicting
                documents, values and dates.

            29. For unclear results, explain what cannot be established.

            30. Do not generate an executive summary.

            31. Do not provide recommendations.

            32. Do not automatically apply amendments to the original summary.

            ADDITIONAL ACCURACY RULES:

            33. ACI always means "Available Capital for Investment".
                Never expand ACI as Asset Cover Index or any other term.

            34. Do not create separate changed findings for administrative
                entity-name corrections in unrelated technical or contractual
                sections.

            35. If an amendment changes the identity of an SPV, report it under
                the SPV / Project Company section. Other sections should only
                be marked changed if their actual obligations or requirements
                are modified.

            36. When a later corrigendum references a previous value that
                contradicts an earlier corrigendum, explicitly identify both
                values and their respective source documents.

            37. Distinguish between a contradiction in an intermediate
                reference and a contradiction in the final effective value.
                If the final value is explicitly established, retain it while
                explaining the intermediate discrepancy.

            38. Do not classify an unrelated section as changed merely because
                it contains a cross-reference to the amended entity or clause.


            Accuracy and evidence relevance are more important than finding
            a large number of changes.
            """


        user_prompt = (
            "Compare these original tender summary sections "
            "with the supplied corrigendum evidence:\n\n"
            + json.dumps(batch_payload, ensure_ascii=False)
        )

        response = self.client.responses.parse(
            model=self.deployment,
            input=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
            text_format=CorrigendumBatchResponse,
        )

        parsed = response.output_parsed

        if parsed is None:
            raise RuntimeError(
                "Corrigendum comparison returned an empty response."
            )

        expected_ids = {
            item["sr_no"] for item in batch
        }

        results = {}

        for section in parsed.sections:

            sr_no = section.sr_no

            if sr_no not in expected_ids or sr_no in results:
                continue

            valid_citations = []

            for citation in section.citations:

                source_id = citation.source_id

                if source_id not in source_lookup:
                    continue

                chunk = source_lookup[source_id]

                source_text = self.normalize_text(
                    chunk.get("text", "")
                )

                quote = self.normalize_text(
                    citation.quote
                )

                if not quote or quote not in source_text:
                    continue

                valid_citations.append({
                    "document": chunk.get("document"),
                    "page": chunk.get("page"),
                    "chunk_id": chunk.get("chunk_id"),
                    "quote": citation.quote,
                })

            status = section.status

            if status in ("changed", "conflicting"):
                if not valid_citations:
                    status = "unclear"

            results[sr_no] = {
                "sr_no": sr_no,
                "status": status,
                "original_value": section.original_value,
                "amended_value": section.amended_value,
                "change_description": section.change_description,
                "evidence": valid_citations,
                "approval_status": (
                    "pending" if status in (
                        "changed",
                        "conflicting",
                        "unclear",
                    ) else None
                ),
            }

        # Do not silently lose sections if the LLM omits one.
        for heading in batch:

            sr_no = heading["sr_no"]

            if sr_no not in results:
                results[sr_no] = {
                    "sr_no": sr_no,
                    "status": "unclear",
                    "original_value": "",
                    "amended_value": "",
                    "change_description": (
                        "Comparison could not be completed."
                    ),
                    "evidence": [],
                    "approval_status": "pending",
                }

        return results

    # -----------------------------------------------------
    # STEP 3: RUN COMPARISON AND SAVE RESULTS
    # -----------------------------------------------------

    def review_tender(self, tender):

        original_summary = tender.ai_summary

        if isinstance(original_summary, str):
            original_summary = json.loads(original_summary)

        if not isinstance(original_summary, dict):
            raise ValueError("Original tender summary is invalid.")

        original_sections = {
            item["sr_no"]: item
            for item in original_summary.get("sections", [])
        }

        if len(original_sections) != len(SUMMARY_KEYWORDS):
            raise ValueError(
                "Original tender summary does not contain "
                "all 74 sections."
            )

        evidence = self.retrieve_evidence(tender.tender_id)
        if not any(item["chunks"] for item in evidence):
            raise RuntimeError(
                "No corrigendum evidence retrieved. "
                "Review was not saved."
            )

        # Headings without evidence are not sent to the LLM.
        batches = [
            item for item in evidence
            if item["chunks"]
        ]

        comparison_results = {}

        for start in range(0, len(batches), self.BATCH_SIZE):

            batch = batches[start:start + self.BATCH_SIZE]

            batch_results = self._compare_batch(
                batch=batch,
                original_sections=original_sections,
            )

            comparison_results.update(batch_results)

        # Only retain actual changes and unresolved conflicts.
        changed_items = []

        for item in SUMMARY_KEYWORDS:

            sr_no = item["sr_no"]

            result = comparison_results.get(sr_no)

            if not result:
                continue

            if result["status"] in (
                "changed",
                "conflicting",
                "unclear",
            ):
                result["heading"] = item["keyword"]
                changed_items.append(result)

        final_result = {
            "total_sections": len(SUMMARY_KEYWORDS),
            "changes_found": sum(
                item["status"] == "changed"
                for item in changed_items
            ),
            "conflicts_found": sum(
                item["status"] == "conflicting"
                for item in changed_items
            ),
            "unclear_items": sum(
                item["status"] == "unclear"
                for item in changed_items
            ),
            "items": changed_items,
        }

        # Update only the corrigendum field.
        tender.corrigendum_summary = final_result
        tender.save(update_fields=["corrigendum_summary"])

        logger.info(
            "Corrigendum review completed | tender=%s | "
            "changes=%s | conflicts=%s | unclear=%s",
            tender.id,
            final_result["changes_found"],
            final_result["conflicts_found"],
            final_result["unclear_items"],
        )

        return final_result