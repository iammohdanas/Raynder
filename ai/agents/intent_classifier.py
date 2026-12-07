
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, Field

from Raynder import settings


class IntentClassification(BaseModel):
    """
    Structured output returned by the LLM.
    """

    intent: Literal[
        "tender_rag",
        "tender_summary",
        "pq_analysis",
        "full_analysis",
        "general_query",
        "workflow_query",
        "unknown",
    ]

    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description="Confidence score between 0 and 1."
    )

    reason: str = Field(
        description="Brief explanation for the selected intent."
    )


class IntentClassifier:

    def __init__(self):

        self.client = OpenAI(
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
        )

        self.deployment = settings.AZURE_OPENAI_DEPLOYMENT_NAME

    @staticmethod
    def _build_prompt(scope, conversation_history, query):

        history_text = ""

        if conversation_history:
            history_text = "\n".join(
                f"{message['role']}: {message['content']}"
                for message in conversation_history
            )

        return f"""
            You are the intent classification component of Raynder,
            a Tender Intelligence and Execution Platform.

            Your task is to identify what the user wants.

            APPLICATION CONTEXT
            Conversation scope: {scope}

            Previous conversation:
            {history_text or "No previous conversation."}

            Current user message:
            {query}

            IMPORTANT RULES:

            1. The conversation scope is provided by the application.
            Never change or override it based on the user's message.

            2. Use previous messages to understand follow-up questions.

            3. Classify based on the user's actual intention, not just keywords.

            4. Do not execute queries, generate answers, or invent information.

            AVAILABLE INTENTS:

            For scope = all_tenders:

                - general_query:
                Questions about tenders across the Raynder database,
                including tender lists, tender-level status, organizations,
                categories, locations, bid submission deadlines, opening dates,
                closing dates, and tender metadata.

                - workflow_query:
                Questions about execution workflows, workflow phases,
                assigned activities, pending tasks, overdue activities,
                approvals, task assignments, and execution progress.

                - unknown:
                Requests that cannot be confidently classified.

                IMPORTANT DISTINCTIONS:

                - "Show all pending tenders" is general_query.
                - "Show all open tenders" is general_query.
                - "Which tenders have crossed their bid submission deadlines?"
                is general_query.
                - "Which tenders have overdue workflow activities?"
                is workflow_query.
                - "What tasks are pending with Dharmendra?"
                is workflow_query.
                - "Which approvals are pending?"
                is workflow_query.

                A tender's bid submission deadline is tender metadata.
                A workflow activity's deadline is execution data.
                Do not confuse the two.


            SCOPE RESTRICTIONS:

            - If scope is tender, never return general_query or workflow_query.
            - If scope is all_tenders, never return tender_rag,
            tender_summary, pq_analysis, or full_analysis.
            - If the request is ambiguous, use unknown.
            - A follow-up such as "What about its capacity?" must
            be interpreted using the conversation history.

            Return only the structured classification.
            """

    def classify(self, query, scope, conversation_history=None):
        if scope not in ("tender", "all_tenders"):
            raise ValueError(f"Unsupported conversation scope: {scope}")

        prompt = self._build_prompt(
            scope=scope,
            conversation_history=conversation_history,
            query=query,
        )

        response = self.client.responses.parse(
            model=self.deployment,
            input=prompt,
            text_format=IntentClassification,
        )

        result = response.output_parsed
        if result is None:
            raise ValueError(
                "Azure OpenAI returned no intent classification."
            )
        # Enforce scope restrictions even after LLM classification.
        if scope == "tender" and result.intent in (
            "general_query",
            "workflow_query",
        ):
            result.intent = "unknown"

        if scope == "all_tenders" and result.intent in (
            "tender_rag",
            "tender_summary",
            "pq_analysis",
            "full_analysis",
        ):
            result.intent = "unknown"
        return result


