
from langgraph.graph import StateGraph, START, END

from ai.agents.state import RaynderChatState

from ai.agents.nodes import (
    classify_intent_node,
    tender_rag_node,
    tender_summary_node,
    pq_analysis_node,
    full_analysis_node,
    general_query_node,
    workflow_query_node,
    unknown_node,
)


def route_by_intent(state: RaynderChatState):

    routes = {
        "tender_rag": "tender_rag",
        "tender_summary": "tender_summary",
        "pq_analysis": "pq_analysis",
        "full_analysis": "full_analysis",
        "general_query": "general_query",
        "workflow_query": "workflow_query",
    }

    return routes.get(
        state.get("intent"),
        "unknown",
    )


def build_raynder_graph():

    graph = StateGraph(RaynderChatState)

    # Register nodes
    graph.add_node("classify_intent", classify_intent_node)

    graph.add_node("tender_rag", tender_rag_node)
    graph.add_node("tender_summary", tender_summary_node)
    graph.add_node("pq_analysis", pq_analysis_node)
    graph.add_node("full_analysis", full_analysis_node)

    graph.add_node("general_query", general_query_node)
    graph.add_node("workflow_query", workflow_query_node)

    graph.add_node("unknown", unknown_node)

    # Entry point
    graph.add_edge(START, "classify_intent")

    # Conditional routing
    graph.add_conditional_edges(
        "classify_intent",
        route_by_intent,
        {
            "tender_rag": "tender_rag",
            "tender_summary": "tender_summary",
            "pq_analysis": "pq_analysis",
            "full_analysis": "full_analysis",
            "general_query": "general_query",
            "workflow_query": "workflow_query",
            "unknown": "unknown",
        },
    )

    # Connect execution nodes to END
    graph.add_edge("tender_rag", END)
    graph.add_edge("tender_summary", END)
    graph.add_edge("pq_analysis", END)
    graph.add_edge("full_analysis", END)

    graph.add_edge("general_query", END)
    graph.add_edge("workflow_query", END)

    graph.add_edge("unknown", END)

    return graph.compile()
