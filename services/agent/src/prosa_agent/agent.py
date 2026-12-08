"""The agent loop: model → tools → model, until the model answers in text.

The loop keeps the turn in memory and writes it in one transaction at the end, so no database
connection is held while the model thinks, and a model failure leaves no half-written turn. The
one thing a tool may write mid-turn is a pending refund action, which needs an operator anyway.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from prosa_agent import handoffs
from prosa_agent.actions import Action, load_action
from prosa_agent.conversations import ConversationStore
from prosa_agent.customer_tools import PROMISE_REASON, promises_a_person
from prosa_agent.db import ConnectionFactory
from prosa_agent.grounding import drop_unsearched_citations, has_id, searched_paths, sources_line
from prosa_agent.handoffs import Handoff
from prosa_agent.llm import ChatMessage, ChatModel, ToolCall, ToolSpec
from prosa_agent.prompts import SYSTEM
from prosa_agent.tools import ToolResult

FORCED_SEARCH_ID = "prosa_forced_search"
FORCED_CALL_ID = "prosa_forced_call"

# Asked of the toolbox when the model answered with no tool at all: a call to make anyway, or None.
ForcedCall = Callable[[ConnectionFactory, uuid.UUID, str], tuple[str, dict[str, Any]] | None]
FORCE_MIN_WORDS = 4
LIMIT_REPLY = "I could not finish this within the tool-call limit. Please narrow the question and ask again."


class ConversationNotFound(Exception):
    pass


class ConversationChanged(Exception):
    """Another turn or an operator decision was written while this turn ran. Storing this turn after
    it would record replies to a history the model never saw (and Claude rejects replayed thinking
    whose prefix changed), so the turn is dropped and the operator sends the message again."""


class BotInactive(Exception):
    """A person has (or had) this widget conversation; the assistant no longer answers it."""

    def __init__(self, status: str) -> None:
        super().__init__(f"the assistant does not answer a conversation that is {status}")
        self.status = status


class BotTurnLimit(Exception):
    """The widget conversation used up its answers from the assistant."""


class ToolRunner(Protocol):
    def specs(self) -> list[ToolSpec]: ...

    def run(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, name: str, arguments: dict[str, Any]
    ) -> ToolResult: ...


@dataclass(frozen=True)
class Turn:
    reply: str
    tool_calls: list[dict[str, Any]]
    actions: list[Action]
    handoff: Handoff | None = None


class Agent:
    def __init__(
        self,
        model: ChatModel,
        toolbox: ToolRunner,
        store: ConversationStore,
        max_tool_rounds: int,
        system: str = SYSTEM,
        channel: str = "operator",
        max_bot_turns: int | None = None,
        force_search: bool = False,
        cite_sources: bool = False,
        forced_call: ForcedCall | None = None,
    ) -> None:
        """`force_search`: a message with no id that the model answers without any tool gets a
        documentation search anyway, then the model answers again. `cite_sources`: a reply that names
        none of the documents its searches returned gets a "Documents searched:" line. ADR 0011."""
        self._model = model
        self._toolbox = toolbox
        self._store = store
        self._max_tool_rounds = max_tool_rounds
        self._system = system
        self._channel = channel
        self._max_bot_turns = max_bot_turns
        self._force_search = force_search
        self._cite_sources = cite_sources
        self._forced_call = forced_call

    def respond(self, db: ConnectionFactory, conversation_id: uuid.UUID, text: str) -> Turn:
        with db() as conn:
            state = self._store.state(conn, conversation_id, self._channel)
            if state is None:
                raise ConversationNotFound(f"conversation {conversation_id} does not exist")
            if state.status != "bot":
                raise BotInactive(state.status)
            if self._max_bot_turns is not None and state.bot_turns >= self._max_bot_turns:
                raise BotTurnLimit(f"this conversation reached its limit of {self._max_bot_turns} answers")
            # Read the high-water mark before the history: a row added in between makes the check
            # below fail safe (a spurious conflict), never miss a change.
            seen_up_to = self._store.last_message_id(conn, conversation_id)
            history = self._store.history(conn, conversation_id)
        # A trailing user message in history only carries events (operator decisions); the model
        # sees them in front of the new message, as one user turn.
        prefix = history.pop().content + "\n\n" if history and history[-1].role == "user" else ""
        stored_user = ChatMessage(role="user", content=text)
        new: list[ChatMessage] = []
        trace: list[dict[str, Any]] = []
        action_ids: list[uuid.UUID] = []
        handoff_reason: str | None = None
        searches: list[dict[str, Any]] = []
        reply: ChatMessage | None = None
        for _ in range(self._max_tool_rounds):
            reply = self._model.complete(
                self._system,
                [*history, ChatMessage(role="user", content=prefix + text), *new],
                self._toolbox.specs(),
            )
            if not reply.tool_calls:
                # Once per turn, before any tool ran: the toolbox may know a call the model should have made
                # (a signed-in buyer asking about their order, ADR 0013).
                forced = (
                    self._forced_call(db, conversation_id, text) if self._forced_call and not trace else None
                )
                if forced is not None:
                    name, arguments = forced
                    reply = ChatMessage(
                        role="assistant",
                        content="",
                        tool_calls=[ToolCall(f"{FORCED_CALL_ID}_{uuid.uuid4().hex[:8]}", name, arguments)],
                    )
                elif not self._should_force_search(text, trace, history):
                    new.append(reply)
                    break
                else:
                    # The answer from memory is dropped, never stored: the model answers again with passages.
                    reply = ChatMessage(
                        role="assistant",
                        content="",
                        tool_calls=[
                            ToolCall(
                                f"{FORCED_SEARCH_ID}_{uuid.uuid4().hex[:8]}",
                                "search_docs",
                                {"query": text[:500]},
                            )
                        ],
                    )
            new.append(reply)
            for call in reply.tool_calls:
                result = self._toolbox.run(db, conversation_id, call.name, call.arguments)
                if call.name == "search_docs" and not result.is_error:
                    searches.append(result.content)
                trace.append({"name": call.name, "arguments": call.arguments, "isError": result.is_error})
                if result.action_id is not None and result.action_id not in action_ids:
                    action_ids.append(result.action_id)
                if result.handoff_reason is not None and handoff_reason is None:
                    handoff_reason = result.handoff_reason
                new.append(
                    ChatMessage(
                        role="tool",
                        content=json.dumps(result.content, ensure_ascii=False),
                        tool_call_id=call.id,
                        tool_name=call.name,
                        is_error=result.is_error,
                    )
                )
            reply = None
        if reply is None:
            reply = ChatMessage(role="assistant", content=LIMIT_REPLY)
            new.append(reply)
        elif self._cite_sources:
            # Claude replays its own blocks (`native`); these edits are for the operator's eyes.
            searched = searched_paths([*_earlier_searches(history), *searches])
            content = drop_unsearched_citations(reply.content, searched)
            line = sources_line(content, searched_paths(searches))
            if line is not None:
                content = f"{content}\n\n{line}"
            if content != reply.content:
                reply = replace(reply, content=content)
                new[-1] = reply
        if self._channel == "widget" and handoff_reason is None and promises_a_person(reply.content):
            handoff_reason = PROMISE_REASON
        with db() as conn, conn.transaction():
            # Locks the conversation row: turns, handoffs and operator decisions on it go one at a time.
            # A changed status or a new message since the turn started drops the turn.
            current = self._store.state(conn, conversation_id, self._channel, lock=True)
            if (
                current is None
                or current.status != "bot"
                or self._store.last_message_id(conn, conversation_id) != seen_up_to
            ):
                raise ConversationChanged(
                    f"conversation {conversation_id} changed while this message was being answered;"
                    " send it again"
                )
            for message in [stored_user, *new]:
                self._store.append(conn, conversation_id, message)
            conn.execute(
                "UPDATE agent.conversations SET bot_turns = bot_turns + 1 WHERE id = %s", (conversation_id,)
            )
            handoff = (
                handoffs.request(conn, conversation_id, handoff_reason, source="assistant")
                if handoff_reason is not None
                else None
            )
            actions = [load_action(conn, action_id) for action_id in action_ids]
        return Turn(reply=reply.content, tool_calls=trace, actions=actions, handoff=handoff)

    def _should_force_search(
        self, text: str, trace: list[dict[str, Any]], history: list[ChatMessage]
    ) -> bool:
        """Only once per turn, before any tool ran, for a question that names no payment or order: those
        are what the documentation answers. Not for a greeting or a thank-you (fewer than
        FORCE_MIN_WORDS words), and not in a conversation that already used a tool, where an answer
        without tools usually comes from what is above it."""
        return (
            self._force_search
            and not trace
            and not has_id(text)
            and len(text.split()) >= FORCE_MIN_WORDS
            and not any(m.tool_calls for m in history)
        )


def _earlier_searches(history: list[ChatMessage]) -> list[dict[str, Any]]:
    """`search_docs` results from earlier turns: a follow-up answer may cite what they returned."""
    found: list[dict[str, Any]] = []
    for m in history:
        if m.role == "tool" and m.tool_name == "search_docs" and not m.is_error:
            try:
                content = json.loads(m.content)
            except ValueError:
                continue
            if isinstance(content, dict):
                found.append(content)
    return found
