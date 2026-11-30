"""The agent loop: model → tools → model, until the model answers in text.

The loop keeps the turn in memory and writes it in one transaction at the end, so no database
connection is held while the model thinks, and a model failure leaves no half-written turn. The
one thing a tool may write mid-turn is a pending refund action, which needs an operator anyway.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from prosa_agent.actions import Action, load_action
from prosa_agent.conversations import ConversationStore
from prosa_agent.db import ConnectionFactory
from prosa_agent.llm import ChatMessage, ChatModel
from prosa_agent.prompts import SYSTEM
from prosa_agent.tools import Toolbox

LIMIT_REPLY = "I could not finish this within the tool-call limit. Please narrow the question and ask again."


class ConversationNotFound(Exception):
    pass


class ConversationChanged(Exception):
    """Another turn or an operator decision was written while this turn ran. Storing this turn after
    it would record replies to a history the model never saw (and Claude rejects replayed thinking
    whose prefix changed), so the turn is dropped and the operator sends the message again."""


@dataclass(frozen=True)
class Turn:
    reply: str
    tool_calls: list[dict[str, Any]]
    actions: list[Action]


class Agent:
    def __init__(
        self, model: ChatModel, toolbox: Toolbox, store: ConversationStore, max_tool_rounds: int
    ) -> None:
        self._model = model
        self._toolbox = toolbox
        self._store = store
        self._max_tool_rounds = max_tool_rounds

    def respond(self, db: ConnectionFactory, conversation_id: uuid.UUID, text: str) -> Turn:
        with db() as conn:
            if not self._store.exists(conn, conversation_id):
                raise ConversationNotFound(f"conversation {conversation_id} does not exist")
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
        reply: ChatMessage | None = None
        for _ in range(self._max_tool_rounds):
            reply = self._model.complete(
                SYSTEM,
                [*history, ChatMessage(role="user", content=prefix + text), *new],
                self._toolbox.specs(),
            )
            new.append(reply)
            if not reply.tool_calls:
                break
            for call in reply.tool_calls:
                result = self._toolbox.run(db, conversation_id, call.name, call.arguments)
                trace.append({"name": call.name, "arguments": call.arguments, "isError": result.is_error})
                if result.action_id is not None and result.action_id not in action_ids:
                    action_ids.append(result.action_id)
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
        with db() as conn, conn.transaction():
            if self._store.last_message_id(conn, conversation_id, lock=True) != seen_up_to:
                raise ConversationChanged(
                    f"conversation {conversation_id} changed while this message was being answered;"
                    " send it again"
                )
            for message in [stored_user, *new]:
                self._store.append(conn, conversation_id, message)
            actions = [load_action(conn, action_id) for action_id in action_ids]
        return Turn(reply=reply.content, tool_calls=trace, actions=actions)
