
from functools import lru_cache

from django.conf import settings

from langchain_openai import ChatOpenAI
from langchain_core.messages import (
    SystemMessage,
    HumanMessage,
    AIMessage,
)

from langgraph.graph import StateGraph, MessagesState, START
from langgraph.prebuilt import ToolNode, tools_condition

from .tools import WORKFLOW_TOOLS
from .prompts import WORKFLOW_AGENT_SYSTEM_PROMPT, WORKFLOW_RESPONSE_FORMAT


class WorkflowAgent:

    def __init__(self):

        self.llm = ChatOpenAI(
            model=settings.AZURE_OPENAI_DEPLOYMENT_NAME,
            api_key=settings.AZURE_OPENAI_API_KEY,
            base_url=(
                f"{settings.AZURE_OPENAI_ENDPOINT.rstrip('/')}"
                "/openai/v1/"
            ),
            temperature=0,
            max_retries=2,
        )

        self.llm_with_tools = self.llm.bind_tools(
            WORKFLOW_TOOLS
        )

        self.graph = self._build_graph()

    def _build_graph(self):

        graph = StateGraph(MessagesState)

        graph.add_node("agent", self._agent_node)
        graph.add_node(
            "tools",
            ToolNode(WORKFLOW_TOOLS),
        )

        graph.add_edge(START, "agent")

        graph.add_conditional_edges(
            "agent",
            tools_condition,
        )

        graph.add_edge("tools", "agent")

        return graph.compile()

    def _agent_node(self, state):

        response = self.llm_with_tools.invoke(
            state["messages"]
        )

        return {
            "messages": [response]
        }

    def invoke(
        self,
        query: str,
        tender_id=None,
        scope: str = "all_tenders",
        conversation_history=None,
    ):

        system_prompt = (WORKFLOW_AGENT_SYSTEM_PROMPT + "\n\n" + WORKFLOW_RESPONSE_FORMAT)

        if scope == "tender" and tender_id:

            system_prompt += f"""

                CURRENT TENDER CONTEXT:
                The user is asking about one specific tender.

                Tender ID: {tender_id}

                For tender-specific tools, always use this exact tender_id.
                Do not substitute another tender ID.
                """

        else:

            system_prompt += """

                CURRENT CONTEXT:
                The user is asking about workflow information across tenders.

                Use cross-tender tools where appropriate.
                Do not invent or assume a tender ID.
                """

        messages = [
            SystemMessage(content=system_prompt)
        ]

        # Include previous conversation messages.
        for item in (conversation_history or []):

            role = item.get("role")
            content = item.get("content")

            if not content:
                continue

            if role == "user":
                messages.append(
                    HumanMessage(content=content)
                )

            elif role == "assistant":
                messages.append(
                    AIMessage(content=content)
                )

        messages.append(
            HumanMessage(content=query)
        )

        result = self.graph.invoke({
            "messages": messages
        })

        final_message = result["messages"][-1]
        answer = final_message.content

        if isinstance(answer, list):
            answer = "\n".join(
                item.get("text", "")
                for item in answer
                if isinstance(item, dict)
            )

        return {
            "success": True,
            "answer": answer,
        }


@lru_cache(maxsize=1)
def get_workflow_agent():
    return WorkflowAgent()
