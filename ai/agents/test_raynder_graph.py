
from ai.agents.router import build_raynder_graph


def test_general_graph():

    graph = build_raynder_graph()

    state = {
        "conversation_id": "test-general-001",
        "scope": "all_tenders",
        "user_query": "What tasks are pending with Dharmendra?",
        "conversation_history": [],
    }

    result = graph.invoke(state)

    print("\nGENERAL GRAPH RESULT")
    print("Intent:", result.get("intent"))
    print("Confidence:", result.get("intent_confidence"))
    print("Execution:", result.get("result"))


def test_tender_graph():

    graph = build_raynder_graph()

    state = {
        "conversation_id": "test-tender-001",
        "scope": "tender",
        "tender_id": "7591",
        "user_query": "What is the project capacity?",
        "conversation_history": [],
    }

    result = graph.invoke(state)

    print("\nTENDER GRAPH RESULT")

    print("Intent:", result.get("intent"))

    print("Confidence:", result.get("intent_confidence"))

    print("Answer:", result.get("result", {}).get("answer"))

    print("Citations:", result.get("result", {}).get("citations"))

    print(
        "Insufficient Evidence:",
        result.get("result", {}).get("insufficient_evidence")
    )

if __name__ == "__main__":

    test_general_graph()
    test_tender_graph()
