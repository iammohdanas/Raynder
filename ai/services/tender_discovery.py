from pathlib import Path
from openai import OpenAI

from Raynder.settings import (
    AZURE_OPENAI_API_KEY,
    AZURE_OPENAI_ENDPOINT,
    AZURE_OPENAI_DEPLOYMENT_NAME,
    BASE_DIR,
)

from ai.schemas.tender_discovery import TenderDiscoveryResult


class TenderDiscoveryService:
    """
    AI-powered tender discovery service.

    Responsibilities:
    - Build the research prompt
    - Perform live web research using Azure OpenAI
    - Extract structured tender information
    - Preserve source-specific information in raw_data

    This service does NOT perform final business validation,
    relevance scoring, or database persistence.
    """

    def __init__(self):
        self.client = OpenAI(
            api_key=AZURE_OPENAI_API_KEY,
            base_url=(
                AZURE_OPENAI_ENDPOINT.rstrip("/")
                + "/openai/v1/"
            ),
        )

        self.model = AZURE_OPENAI_DEPLOYMENT_NAME

        self.prompt_path = (
            Path(BASE_DIR)
            / "ai"
            / "prompts"
            / "tender_discovery.txt"
        )

    def _load_prompt(self) -> str:
        """
        Load the main tender discovery prompt.
        """

        if not self.prompt_path.exists():
            raise FileNotFoundError(
                f"Tender discovery prompt not found: "
                f"{self.prompt_path}"
            )

        return self.prompt_path.read_text(
            encoding="utf-8"
        )


    def _build_input(self, keywords=None, location="India", research_scope=None):
        """
        Build the runtime research request.
        """
        prompt = self._load_prompt()

        keyword_text = (
            ", ".join(keywords)
            if keywords
            else (
                "solar, "
                "wind, "
                "renewable energy, "
                "BESS, "
                "power transmission, "
                "substation"
            )
        )

        scope_text = (
            research_scope
            or "Search broadly across relevant Indian renewable-energy sources."
        )

        runtime_instructions = """
                ============================================================
                RUNTIME INSTRUCTIONS
                ============================================================

                Perform live web research using multiple targeted search queries
                and relevant official sources.

                Follow the research scope above.

                Focus on the specified organizations and domain.

                Do not fall back to unrelated organizations merely because
                they have more searchable results.

                Discover relevant candidate tenders.

                Do not discard candidates merely because information is missing.

                Extract only information that can be established from sources.

                Use null when information cannot be established.

                Do not fabricate identifiers, values, dates, URLs or other information.

                Preserve additional source-specific information in raw_data.

                Prefer authoritative sources whenever available.

                ============================================================
                CURRENT MILESTONE: ORIGINAL TENDER DOCUMENT DISCOVERY
                ============================================================

                For every discovered tender, investigate the original document
                package published with the initial tender issuance.

                PRIORITIZE:

                1. NIT / Tender Notice / IFB.
                2. RFP / RFS / RFQ / Main Tender Document.
                3. Technical Specifications and Scope of Work.
                4. BOQ / Price Schedule / Financial Formats.
                5. Eligibility and Qualification Documents.
                6. Original Annexures, Drawings and Technical Formats.
                7. Draft PPA / PSA and original contractual documents.
                8. ZIP, RAR and other original downloadable archives.

                DOCUMENT DISCOVERY REQUIREMENTS:

                - Inspect the official tender's attachment listing.
                - Follow available official attachment links.
                - Identify original downloadable attachments associated
                with the exact tender.
                - Return a separate TenderDocumentLink for each document.
                - Use actual downloadable document URLs, not generic
                tender listing pages or HTML announcement pages.
                - Preserve the official attachment page as source_page_url.
                - Preserve URL query parameters.
                - Never invent or reconstruct download URLs.
                - Never claim to have inspected inaccessible files.
                - Exclude unrelated documents from common listing pages.
                - Remove duplicate document URLs.

                OUT OF SCOPE FOR THIS MILESTONE:

                Do not include the following in raw_data.tender_documents:

                - Corrigenda.
                - Amendments.
                - Revised RFPs or revised tender documents.
                - Deadline extensions.
                - Pre-bid queries and responses.
                - Post-issuance clarifications.
                - Award notices and result announcements.

                These belong to a separate future procurement lifecycle
                monitoring capability.

                Do not treat a tender as incomplete because a post-issuance
                document is not included.

                If an original document cannot be verified, exclude it
                rather than guessing.

                Accuracy of tender-to-document association takes priority
                over document count.

                Return the structured result using the supplied schema.
    """

        return f"""
    {prompt}

    ============================================================
    RUNTIME RESEARCH PARAMETERS
    ============================================================

    Target organization:

    Rays Power Infra

    Research scope:

    {scope_text}

    Geographic scope:

    {location}

    Search keywords / areas:

    {keyword_text}

    {runtime_instructions}
    """

    def discover(self, keywords=None, location="India", research_scope=None) -> TenderDiscoveryResult:
        """
        Discover tender opportunities using:

        Azure OpenAI
        +
        Responses API
        +
        Web Search
        +
        Structured Pydantic output

        The result is returned without applying business
        relevance or eligibility filters.
        """

        try:
            input_text = self._build_input(
                keywords=keywords,
                location=location,
                research_scope=research_scope,
            )
            response = self.client.responses.parse(
                model=self.model,
                input=input_text,
                tools=[
                    {
                        "type": "web_search",
                    }
                ],
                text_format=TenderDiscoveryResult,
            )

            result = response.output_parsed
            if result is None:
                raise ValueError(
                    "Azure OpenAI returned no structured "
                    "tender discovery result."
                )

            

            return result

        except Exception as exc:
            raise RuntimeError(
                f"Tender discovery failed: {str(exc)}"
            ) from exc