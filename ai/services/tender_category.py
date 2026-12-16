"""
Tender category: RE IPP / RE EPC / Transmission TBCB / Transmission EPC.

The AI proposes a category. These keyword rules check it against the tender's
own wording (title, description, business model, opportunity type, document names).

Final decision:
  - AI and rules agree           -> that category
  - rules are confident, AI isn't / disagrees -> rules win (flagged)
  - rules have no opinion        -> AI's category
  - neither                      -> None
Everything is stored in raw_data so it can be audited.
"""

import re
from typing import Optional

CATEGORY_LABELS = {
    "RE_IPP": "RE IPP",
    "RE_EPC": "RE EPC",
    "TRANSMISSION_TBCB": "Transmission TBCB",
    "TRANSMISSION_EPC": "Transmission EPC",
}
CATEGORY_DESCRIPTIONS = {
    "RE_IPP": "Developing, owning and operating renewable power projects",
    "RE_EPC": "Constructing renewable energy projects",
    "TRANSMISSION_TBCB": "Developing and operating transmission infrastructure through competitive bidding",
    "TRANSMISSION_EPC": "Constructing transmission lines and substations",
}

OPPORTUNITY_TYPE_TO_CATEGORY = {
    "SOLAR_IPP": "RE_IPP", "WIND_IPP": "RE_IPP", "HYBRID_IPP": "RE_IPP", "FDRE": "RE_IPP",
    "RTC": "RE_IPP", "BESS": "RE_IPP", "FLOATING_SOLAR": "RE_IPP", "PM_KUSUM": "RE_IPP",
    "FEEDER_SOLARISATION": "RE_IPP", "PUMPED_STORAGE": "RE_IPP",
    "EPC_SOLAR": "RE_EPC", "EPC_BESS": "RE_EPC", "EPC_FLOATING_SOLAR": "RE_EPC",
    "TBCB_ISTS": "TRANSMISSION_TBCB", "TBCB_INSTS": "TRANSMISSION_TBCB",
    "EPC_TRANSMISSION": "TRANSMISSION_EPC",
}

RE_WORDS = re.compile(r"\b(solar|wind|hybrid|renewable|re\b|bess|battery|energy storage|fdre|rtc|"
                      r"round[- ]the[- ]clock|pumped storage|floating|kusum|feeder solari[sz]ation|"
                      r"photovoltaic|pv\b|green hydrogen)", re.I)
TX_WORDS = re.compile(r"\b(transmission|substation|sub-station|\d{2,3}\s*/?\s*\d{0,3}\s*kv|gis\b|ais\b|"
                      r"bay extension|lilo|tower|conductor|ists|insts|power evacuation line)", re.I)
TBCB_WORDS = re.compile(r"\b(tbcb|tariff[- ]based competitive bidding|bid process coordinator|\bbpc\b|"
                        r"\bspv\b|levelised transmission charge|transmission service provider|transmission service agreement|\btsa\b|"
                        r"build[, ]+own[, ]+operate[, ]+(and )?(maintain|transfer)|boom\b)", re.I)
EPC_WORDS = re.compile(r"\b(epc|turnkey|turn-key|balance of system|\bbos\b|bop\b|construction|"
                       r"erection|supply,? installation|design,? engineering|supply and erection|"
                       r"civil works|installation,? testing and commissioning|itc\b|setc\b)", re.I)
IPP_WORDS = re.compile(r"\b(rfs|request for selection|developer|\bipp\b|independent power producer|"
                       r"\bboo\b|\bboot\b|resco|power purchase agreement|\bppa\b|\bpsa\b|bespa|"
                       r"tariff[- ]based|e-?reverse auction|viability gap|\bvgf\b|"
                       r"energy storage purchase agreement|selection of (solar|wind|re|bess) power developers)",
                       re.I)


def rule_category(text: str, opportunity_type: Optional[str] = None) -> tuple[Optional[str], str]:
    """Returns (category or None, reason)."""
    t = text or ""
    is_re, is_tx = bool(RE_WORDS.search(t)), bool(TX_WORDS.search(t))
    tbcb, epc, ipp = bool(TBCB_WORDS.search(t)), bool(EPC_WORDS.search(t)), bool(IPP_WORDS.search(t))

    if is_tx and tbcb and not (is_re and ipp):
        return "TRANSMISSION_TBCB", "transmission + TBCB/BPC/SPV wording"
    if is_tx and epc and not is_re:
        return "TRANSMISSION_EPC", "transmission/substation + EPC/construction wording"
    if is_re and ipp and not epc:
        return "RE_IPP", "renewable + developer/RfS/PPA/tariff wording"
    if is_re and epc and not ipp:
        return "RE_EPC", "renewable + EPC/construction wording"
    if is_tx and not is_re and not tbcb and not ipp:
        return "TRANSMISSION_EPC", "transmission/substation works with no TBCB/developer wording"
    mapped = OPPORTUNITY_TYPE_TO_CATEGORY.get(opportunity_type or "")
    if mapped:
        return mapped, f"from opportunity_type {opportunity_type}"
    return None, "wording ambiguous"


def tender_text(tender) -> str:
    parts = [tender.title, tender.description, tender.business_model, tender.technology,
             tender.opportunity_type, tender.notes]
    parts += [d.document_name for d in getattr(tender, "tender_documents", []) if d.document_name]
    return " ".join(p for p in parts if p)


def decide_category(tender) -> dict:
    ai = getattr(tender, "tender_category", None)
    rules, rule_reason = rule_category(tender_text(tender), tender.opportunity_type)

    if ai and rules and ai == rules:
        final, basis = ai, "AI and rules agree"
    elif rules and ai and ai != rules:
        final, basis = rules, f"rules override AI ({ai})"
    elif rules:
        final, basis = rules, "rules only"
    elif ai:
        final, basis = ai, "AI only"
    else:
        final, basis = None, "undetermined"

    return {
        "tender_category": final,
        "tender_category_label": CATEGORY_LABELS.get(final),
        "tender_category_description": CATEGORY_DESCRIPTIONS.get(final),
        "tender_category_check": {
            "ai": ai,
            "ai_reason": getattr(tender, "tender_category_reason", None),
            "rules": rules,
            "rules_reason": rule_reason,
            "basis": basis,
            "needs_review": final is None or (ai is not None and rules is not None and ai != rules),
        },
    }


def ensure_category(data: dict) -> dict:
    """For non-AI sources (e.g. TenderTiger) or old rows: rule-based category from the
    stored title/description, written into raw_data. Leaves an existing category alone."""
    raw = dict(data.get("raw_data") or {})
    if raw.get("tender_category"):
        return data
    text = " ".join(str(data.get(k) or "") for k in ("title", "description", "company_name"))
    cat, reason = rule_category(text)
    raw.update({
        "tender_category": cat,
        "tender_category_label": CATEGORY_LABELS.get(cat),
        "tender_category_description": CATEGORY_DESCRIPTIONS.get(cat),
        "tender_category_check": {"ai": None, "rules": cat, "rules_reason": reason,
                                  "basis": "rules only" if cat else "undetermined",
                                  "needs_review": cat is None},
    })
    data["raw_data"] = raw
    return data
