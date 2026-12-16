"""
Structured-output schema for AI tender discovery.

Why it looks like this (OpenAI strict structured outputs):
- Every field ends up REQUIRED in the JSON schema. If a field is a plain `str`,
  the model is forced to put *something* there - that is where invented URLs,
  IDs and dates came from. So every fact field is Optional[...] = None, and
  null is the honest answer.
- No non-None defaults and no free-form dicts (strict mode rejects them).
- Dates are plain "YYYY-MM-DD" strings. The code parses and validates them;
  we never trust the model's idea of "live".
"""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field


OpportunityType = Literal[
    "SOLAR_IPP", "WIND_IPP", "HYBRID_IPP", "FDRE", "RTC", "BESS",
    "FLOATING_SOLAR", "PM_KUSUM", "FEEDER_SOLARISATION", "PUMPED_STORAGE",
    "TBCB_ISTS", "TBCB_INSTS", "EPC_SOLAR", "EPC_BESS",
    "EPC_FLOATING_SOLAR", "EPC_TRANSMISSION", "OTHER",
]

# Rays Power Infra business lines
TenderCategory = Literal["RE_IPP", "RE_EPC", "TRANSMISSION_TBCB", "TRANSMISSION_EPC"]

OpportunityStage = Literal[
    "NEW", "LIVE", "EXTENDED", "UPCOMING", "CLOSED",
    "RESULT_DECLARED", "AWARDED", "CANCELLED", "ANNULLED", "UNKNOWN",
]


class TenderDocumentLink(BaseModel):
    document_name: Optional[str] = None
    document_url: str = Field(
        description=(
            "Direct download URL of the file exactly as it appears on the "
            "official page you opened. Never constructed or guessed."
        )
    )
    document_type: Optional[str] = Field(
        None, description="NIT, RFS, RFP, BOQ, Draft PPA, Annexure, Corrigendum, ZIP Archive, ..."
    )
    file_format: Optional[str] = None
    source_page_url: Optional[str] = Field(
        None, description="The official page on which you saw this link."
    )


class Evidence(BaseModel):
    field: str = Field(description="Which fact this supports, e.g. closing_date, capacity_mw.")
    value: Optional[str] = None
    source_url: str
    quote: Optional[str] = Field(
        None, description="Short exact text from the source (max ~30 words)."
    )


class DiscoveredTender(BaseModel):
    # Identity
    title: str
    company_name: Optional[str] = Field(None, description="Issuing organisation.")
    source_tender_id: Optional[str] = Field(
        None,
        description="Portal tender ID exactly as published (e.g. '2026_SECI_123456_1'). null if not seen.",
    )
    tender_ref_no: Optional[str] = Field(
        None, description="NIT / RfS / RfP reference number exactly as published. null if not seen."
    )
    state: Optional[str] = None
    city: Optional[str] = None
    description: Optional[str] = None

    # Classification
    tender_category: Optional[TenderCategory] = Field(
        None,
        description=(
            "RE_IPP = develop, own and operate a renewable power project (RfS/BOO/BOOT/PPA/tariff bid, "
            "incl. standalone BESS, FDRE, PM-KUSUM A/C developer). "
            "RE_EPC = build a renewable project for the owner (EPC/BoS/turnkey). "
            "TRANSMISSION_TBCB = develop, own and operate a transmission scheme under TBCB (RfQ/RfP via BPC, SPV). "
            "TRANSMISSION_EPC = build transmission lines / substations for a utility (EPC/turnkey). "
            "null if unclear."
        ),
    )
    tender_category_reason: Optional[str] = Field(
        None, description="One line: which words in the tender show the category."
    )
    opportunity_type: Optional[OpportunityType] = None
    opportunity_stage: OpportunityStage = "UNKNOWN"
    technology: Optional[str] = None
    business_model: Optional[str] = Field(None, description="BOO / BOOT / TBCB / EPC / RESCO ...")

    # Dates (YYYY-MM-DD)
    publication_date: Optional[str] = None
    closing_date: Optional[str] = Field(
        None,
        description=(
            "CURRENT bid submission deadline (after any extension), read from the "
            "issuer's page or latest corrigendum. null if not verified."
        ),
    )
    closing_date_source_url: Optional[str] = None
    closing_date_is_extended: Optional[bool] = None
    opening_date: Optional[str] = None

    # Capacity
    capacity_mw: Optional[float] = None
    solar_mw: Optional[float] = None
    wind_mw: Optional[float] = None
    bess_mw: Optional[float] = None
    bess_mwh: Optional[float] = None

    # Money (INR, only if explicitly stated)
    tender_value_inr: Optional[float] = None
    earnest_money_inr: Optional[float] = None

    # Sources
    official_tender_url: Optional[str] = Field(
        None, description="Issuer's tender detail page that you actually opened."
    )
    found_via_url: Optional[str] = Field(
        None, description="Where you first found it (news article, aggregator), if different."
    )

    tender_documents: List[TenderDocumentLink]
    evidence: List[Evidence]
    notes: Optional[str] = None


class TenderDiscoveryResult(BaseModel):
    tenders: List[DiscoveredTender]
