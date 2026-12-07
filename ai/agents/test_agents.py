
from ai.agents.state import RaynderChatState


def test_general_chat_state():

    state: RaynderChatState = {
        "conversation_id": "test-general-001",
        "scope": "all_tenders",
        "user_query": "Show me all pending tenders.",
    }

    print(state)


def test_specific_tender_state():

    state: RaynderChatState = {
        "conversation_id": "test-tender-001",
        "scope": "tender",
        "tender_id": "7591",
        "user_query": "What is the project capacity?",
    }

    print(state)


if __name__ == "__main__":
    test_general_chat_state()
    test_specific_tender_state()
