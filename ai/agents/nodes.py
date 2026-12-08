
from ai.agents.intent_classifier import IntentClassifier
from ai.services.documents.answer_generation_service import (AnswerGenerationService,)
from ai.services.chat.general_query_service import (GeneralQueryService,)
from ai.agents.workflow.agent import get_workflow_agent

def classify_intent_node(state):

    classifier = IntentClassifier()

    classification = classifier.classify(
        query=state["user_query"],
        scope=state["scope"],
        conversation_history=state.get("conversation_history", []),
    )

    return {
        "intent": classification.intent,
        "intent_confidence": classification.confidence,
        "result": {
            "classification_reason": classification.reason,
        },
    }


# Temporary nodes to verify graph routing.
# We will replace these with actual Raynder services later.


def tender_rag_node(state):

    tender_id = state.get("tender_id")

    if not tender_id:
        raise ValueError(
            "Tender ID is required for tender RAG."
        )

    service = AnswerGenerationService()

    answer_result = service.answer(
        tender_id=tender_id,
        question=state["user_query"],
        limit=5,
        conversation_history=state.get(
            "conversation_history", []
        ),
    )

    return {
        "result": answer_result,
        "error": None,
    }



def tender_summary_node(state):

    return {
        "result": {
            "status": "routing_test",
            "executed_node": "tender_summary_node",
            "intent": state["intent"],
        }
    }


def pq_analysis_node(state):

    return {
        "result": {
            "status": "routing_test",
            "executed_node": "pq_analysis_node",
            "intent": state["intent"],
        }
    }


def full_analysis_node(state):

    return {
        "result": {
            "status": "routing_test",
            "executed_node": "full_analysis_node",
            "intent": state["intent"],
        }
    }


def general_query_node(state):
    service = GeneralQueryService()

    result = service.execute(
        question=state["user_query"]
    )

    return {
        "result": result,
        "error": (
            None if result["success"]
            else result.get("error")
        ),
    }



def workflow_query_node(state):

    try:
        agent = get_workflow_agent()

        result = agent.invoke(
            query=state["user_query"],
            tender_id=state.get("tender_id"),
            scope=state.get("scope", "all_tenders"),
            conversation_history=state.get(
                "conversation_history", []
            ),
        )

        return {
            "result": result,
            "error": None,
        }

    except Exception as exc:

        return {
            "result": None,
            "error": str(exc),
        }



def unknown_node(state):

    return {
        "result": {
            "status": "unknown",
            "executed_node": "unknown_node",
            "message": "I couldn't confidently identify your request.",
        }
    }
