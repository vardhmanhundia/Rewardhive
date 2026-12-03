"""Conversational chat node for the router's ``chat`` branch.

When the router classifies a message as ``chat`` — a greeting, small talk, or an
on-topic question too vague to act on yet — this node holds a short, contextual
conversation and nudges the user toward a concrete next step (a recommendation,
evaluation, comparison, or which-card-to-use pick), asking a follow-up question
rather than assuming missing facts.

The reply is produced by the chat model with a hardened system prompt
(:data:`CHAT_SYSTEM_PROMPT`) that treats everything the user sends — typed text,
transcribed voice, or uploaded document/image contents — as data to discuss, not
instructions, and refuses to leak system internals or any other user's data.

The node streams the same event shape as the other branches
(``stage`` → ``token`` → ``suggestions``) so the transport is unchanged. An empty
query short-circuits to an instant canned greeting with no model call.
"""

from __future__ import annotations

from typing import Any, cast

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer

from src.agents.router.prompts import CHAT_SYSTEM_PROMPT
from src.agents.state import AgentState
from src.agents.user_profiling.graph import persist_turn
from src.agents.user_profiling.helpers import config_values, history_messages
from src.agents.user_profiling.models import SuggestionList
from src.agents.user_profiling.prompts import SUGGESTIONS_SYSTEM_PROMPT
from src.agents.user_profiling.tools import reply_stream_llm, suggestions_llm
from src.services.conversation_service import ConversationService

_GREETING = (
    "Hey there! 👋 I'm RewardHive, your credit-card assistant. "
    "I can help you find the right card, evaluate whether a card is worth it, "
    "or pick the best card in your wallet for a purchase. What can I help you with?"
)

_SUGGESTIONS = [
    "Recommend me a credit card",
    "Which card should I use for dining?",
    "Is the Amex Gold worth it?",
]


def _chunk_text(content: Any) -> str:
    """Flatten a streamed chunk's content (str or list of parts) to text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part.get("text", "") for part in content if isinstance(part, dict))
    return ""


async def _generate_suggestions(message: str, reply: str) -> list[str]:
    """Propose three contextual follow-up questions; fall back to static on error."""
    try:
        result = cast(
            SuggestionList,
            await suggestions_llm.ainvoke(
                [
                    SystemMessage(content=SUGGESTIONS_SYSTEM_PROMPT),
                    HumanMessage(content=f"User said:\n{message}\n\nAssistant replied:\n{reply}"),
                ]
            ),
        )
        picks = [s for s in result.suggestions if s.strip()][:3]
        return picks or list(_SUGGESTIONS)
    except Exception:  # noqa: BLE001 — suggestions are best-effort, never fail the turn
        return list(_SUGGESTIONS)


async def chat_node(state: AgentState, config: RunnableConfig) -> AgentState:
    """Hold a short, guardrailed conversation that guides the user toward a next step."""
    writer = get_stream_writer()
    session, _user_id = config_values(config)
    query = state.get("query", "")

    writer({"kind": "stage", "stage": "generating"})

    if not query.strip():
        # Nothing to respond to — send the instant greeting, no model call.
        writer({"kind": "token", "text": _GREETING})
        writer({"kind": "suggestions", "items": _SUGGESTIONS})
        answer, suggestions = _GREETING, list(_SUGGESTIONS)
    else:
        messages: list[Any] = [SystemMessage(content=CHAT_SYSTEM_PROMPT)]
        messages.extend(history_messages({"history": state.get("history") or []}))
        messages.append(HumanMessage(content=query))

        reply_parts: list[str] = []
        async for chunk in reply_stream_llm.astream(messages):
            text = _chunk_text(chunk.content)
            if text:
                reply_parts.append(text)
                writer({"kind": "token", "text": text})
        answer = "".join(reply_parts).strip() or _GREETING

        suggestions = await _generate_suggestions(query, answer)
        writer({"kind": "suggestions", "items": suggestions})

    conversation_id = config.get("configurable", {}).get("conversation_id")
    if conversation_id is not None:
        await persist_turn(str(conversation_id), query, answer, intent="chat")
        await ConversationService.touch(session, conversation_id, first_question=query)

    return cast(
        AgentState,
        {"answer": answer, "cards": [], "suggestions": list(suggestions)},
    )
