
from typing import TypedDict, NotRequired, Literal, Any


class RaynderChatState(TypedDict):

    # Conversation information
    conversation_id: str
    scope: Literal["tender", "all_tenders"]

    # User request
    user_query: str

    # Tender context (only applicable to Specific Tender mode)
    tender_id: NotRequired[str | int | None]

    # Previous messages for contextual follow-ups
    conversation_history: NotRequired[list[dict[str, str]]]

    # Intent classification
    intent: NotRequired[str]
    intent_confidence: NotRequired[float]

    # Routing
    route: NotRequired[str]

    # Execution result
    result: NotRequired[Any]
    error: NotRequired[str | None]


# Field	Purpose
# conversation_id	Identifies the active chat
# scope	Determines General or Specific Tender mode
# user_query	Current user question
# tender_id	Identifies the tender when applicable
# conversation_history	Provides recent conversational context
# intent	Identifies what the user wants
# intent_confidence	Confidence in intent classification
# route	Determines which agent or tool executes
# result	Stores the execution result
# error	Stores execution errors