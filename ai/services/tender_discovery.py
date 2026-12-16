"""
AI tender discovery: ONE research track -> candidate tenders.

Changes vs. the old version:
- Today's date goes into the prompt (the old prompt never said what day it was).
- Short system prompt + short per-track brief, instead of 1,000+ lines with ~50
  merged keywords per call.
- Starting URLs for the official listing pages per track.
- Retries with backoff; an incomplete (token-truncated) response is an error,
  not a silent half result.
- Optional reasoning effort / max_output_tokens from settings.

The output is CANDIDATES only. TenderVerifier decides what is live and which
links are real.
"""

import logging
import time
from datetime import date
from pathlib import Path

from django.conf import settings
from openai import OpenAI

from ai.schemas.tender_discovery import TenderDiscoveryResult

logger = logging.getLogger(__name__)


class TenderDiscoveryService:

    MAX_RETRIES = 3

    def __init__(self):
        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=settings.AZURE_OPENAI_ENDPOINT.rstrip("/") + "/openai/v1/",
            timeout=getattr(settings, "AZURE_OPENAI_TIMEOUT", 900),
            max_retries=2,
        )
        self.model = settings.AZURE_OPENAI_DEPLOYMENT_NAME
        self.reasoning_effort = getattr(settings, "AZURE_OPENAI_REASONING_EFFORT", None)  # "medium"/"high" for reasoning models
        self.max_output_tokens = getattr(settings, "AZURE_OPENAI_MAX_OUTPUT_TOKENS", 32000)
        self.prompt_path = Path(settings.BASE_DIR) / "ai" / "prompts" / "tender_discovery.txt"

    # ------------------------------------------------------------------

    def _system_prompt(self, today: date) -> str:
        if not self.prompt_path.exists():
            raise FileNotFoundError(f"Tender discovery prompt not found: {self.prompt_path}")
        return self.prompt_path.read_text(encoding="utf-8").replace("{{TODAY}}", today.isoformat())

    @staticmethod
    def _track_brief(track: dict, today: date, location: str) -> str:
        lines = [
            f"RESEARCH TRACK: {track['name']}",
            f"Today: {today.isoformat()}  |  Geography: {location}",
            "",
            "Issuers / portals to cover:",
            ", ".join(track["organizations"]),
            "",
            "Search terms for this track:",
            ", ".join(track["keywords"]),
        ]
        if track.get("seed_urls"):
            lines += ["", "Start from these official pages:"]
            lines += [f"- {u}" for u in track["seed_urls"]]
        if track.get("notes"):
            lines += ["", track["notes"]]
        lines += [
            "",
            f"Return only tenders open for bidding on or after {today.isoformat()} "
            "(or with an unverified deadline, closing_date=null). "
            "Cover every issuer listed above before you finish.",
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------------

    def discover(self, track: dict, today: date, location: str = "India") -> TenderDiscoveryResult:
        kwargs = dict(
            model=self.model,
            instructions=self._system_prompt(today),
            input=self._track_brief(track, today, location),
            tools=[{"type": "web_search"}],
            text_format=TenderDiscoveryResult,
            max_output_tokens=self.max_output_tokens,
        )
        if self.reasoning_effort:
            kwargs["reasoning"] = {"effort": self.reasoning_effort}

        last_exc = None
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                response = self.client.responses.parse(**kwargs)

                if getattr(response, "status", None) == "incomplete":
                    reason = getattr(getattr(response, "incomplete_details", None), "reason", "unknown")
                    raise RuntimeError(f"response incomplete ({reason}) - raise max_output_tokens")

                result = response.output_parsed
                if result is None:
                    raise RuntimeError("model returned no structured result")
                return result

            except Exception as exc:  # noqa: BLE001 - retry on anything, re-raise at the end
                last_exc = exc
                wait = 20 * attempt
                logger.warning("[discovery] %s attempt %s failed: %s (retry in %ss)",
                               track["name"], attempt, exc, wait)
                if attempt < self.MAX_RETRIES:
                    time.sleep(wait)

        raise RuntimeError(f"Tender discovery failed for {track['name']}: {last_exc}") from last_exc
