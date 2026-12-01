"""Conversation history in Postgres, and its translation to the chat model's message list."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from prosa_agent.llm import ChatMessage, ToolCall


def append_event(conn: psycopg.Connection, conversation_id: uuid.UUID, text: str) -> None:
    """Record something that happened outside the model (an operator decision on an action)."""
    conn.execute(
        "INSERT INTO agent.messages (conversation_id, role, content) VALUES (%s, 'event', %s)",
        (conversation_id, text),
    )


@dataclass(frozen=True)
class ConversationState:
    status: str
    bot_turns: int


class ConversationStore:
    def create(
        self, conn: psycopg.Connection, channel: str = "operator", visitor_token_hash: bytes | None = None
    ) -> uuid.UUID:
        row = conn.execute(
            "INSERT INTO agent.conversations (channel, visitor_token_hash) VALUES (%s, %s) RETURNING id",
            (channel, visitor_token_hash),
        ).fetchone()
        assert row is not None
        conversation_id: uuid.UUID = row[0]
        return conversation_id

    def exists(self, conn: psycopg.Connection, conversation_id: uuid.UUID, channel: str = "operator") -> bool:
        return self.state(conn, conversation_id, channel) is not None

    def state(
        self, conn: psycopg.Connection, conversation_id: uuid.UUID, channel: str, lock: bool = False
    ) -> ConversationState | None:
        """Status and bot-turn count of a conversation on `channel`; None when there is none."""
        row = conn.execute(
            "SELECT status, bot_turns FROM agent.conversations WHERE id = %s AND channel = %s"
            + (" FOR UPDATE" if lock else ""),
            (conversation_id, channel),
        ).fetchone()
        return ConversationState(status=row[0], bot_turns=row[1]) if row else None

    def last_message_id(
        self, conn: psycopg.Connection, conversation_id: uuid.UUID, lock: bool = False
    ) -> int:
        """The newest message id (events included), 0 when empty. With `lock`, the conversation row is
        locked first, so writers of whole turns go one at a time."""
        if lock:
            conn.execute("SELECT 1 FROM agent.conversations WHERE id = %s FOR UPDATE", (conversation_id,))
        row = conn.execute(
            "SELECT coalesce(max(id), 0) FROM agent.messages WHERE conversation_id = %s", (conversation_id,)
        ).fetchone()
        assert row is not None
        return int(row[0])

    def append(self, conn: psycopg.Connection, conversation_id: uuid.UUID, message: ChatMessage) -> None:
        tool_calls = (
            Jsonb([{"id": c.id, "name": c.name, "arguments": c.arguments} for c in message.tool_calls])
            if message.tool_calls
            else None
        )
        conn.execute(
            "INSERT INTO agent.messages (conversation_id, role, content, tool_calls, tool_call_id, tool_name,"
            " is_error, native) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                conversation_id,
                message.role,
                message.content,
                tool_calls,
                message.tool_call_id,
                message.tool_name,
                message.is_error,
                Jsonb(message.native) if message.native is not None else None,
            ),
        )

    def history(self, conn: psycopg.Connection, conversation_id: uuid.UUID) -> list[ChatMessage]:
        """The messages to send the model. Events are told to the model as part of the next user message."""
        rows = conn.execute(
            "SELECT role, content, tool_calls, tool_call_id, tool_name, is_error, native FROM agent.messages"
            " WHERE conversation_id = %s ORDER BY id",
            (conversation_id,),
        ).fetchall()
        messages: list[ChatMessage] = []
        pending_events: list[str] = []
        for role, content, tool_calls, tool_call_id, tool_name, is_error, native in rows:
            if role == "event":
                pending_events.append(content)
                continue
            if role == "user" and pending_events:
                content = _with_events(pending_events, content)
                pending_events = []
            messages.append(
                ChatMessage(
                    role=role,
                    content=content,
                    tool_calls=[ToolCall(c["id"], c["name"], c["arguments"]) for c in tool_calls or []],
                    tool_call_id=tool_call_id,
                    tool_name=tool_name,
                    is_error=is_error,
                    native=native,
                )
            )
        if pending_events:
            messages.append(ChatMessage(role="user", content=_with_events(pending_events, "")))
        return messages

    def customer_view(
        self, conn: psycopg.Connection, conversation_id: uuid.UUID, after: int = 0
    ) -> list[dict[str, Any]]:
        return customer_view(conn, conversation_id, after)

    def transcript(self, conn: psycopg.Connection, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
        """What the operator sees: messages, replies, tool calls (and whether each failed), events."""
        rows = conn.execute(
            "SELECT role, content, tool_calls, tool_name, tool_call_id, is_error, created_at"
            " FROM agent.messages WHERE conversation_id = %s ORDER BY id",
            (conversation_id,),
        ).fetchall()
        failed = {
            call_id: bool(is_error)
            for role, _, _, _, call_id, is_error, _ in rows
            if role == "tool" and call_id
        }
        out: list[dict[str, Any]] = []
        for role, content, tool_calls, tool_name, _, _, created_at in rows:
            entry: dict[str, Any] = {"role": role, "content": content, "at": created_at.isoformat()}
            if tool_calls:
                entry["toolCalls"] = [_traced(c, failed) for c in tool_calls]
            if tool_name:
                entry["toolName"] = tool_name
            out.append(entry)
        return out


def _traced(call: dict[str, Any], failed: dict[str, bool]) -> dict[str, Any]:
    """A stored tool call for the operator; `isError` only when its result was stored."""
    traced: dict[str, Any] = {"name": call["name"], "arguments": call["arguments"]}
    if call.get("id") in failed:
        traced["isError"] = failed[call["id"]]
    return traced


CUSTOMER_AUTHORS = {"user": "customer", "assistant": "assistant", "operator": "operator", "event": "system"}


def customer_view(
    conn: psycopg.Connection, conversation_id: uuid.UUID, after: int = 0
) -> list[dict[str, Any]]:
    """What the buyer sees: their messages, the assistant's text replies, a person's replies and
    events. Tool calls and results never leave the service."""
    rows = conn.execute(
        "SELECT id, role, content, author, created_at FROM agent.messages"
        " WHERE conversation_id = %s AND id > %s AND role IN ('user', 'assistant', 'operator', 'event')"
        " AND content <> '' ORDER BY id",
        (conversation_id, after),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for message_id, role, content, author, created_at in rows:
        entry: dict[str, Any] = {
            "id": message_id,
            "author": CUSTOMER_AUTHORS[role],
            "text": content,
            "at": created_at.isoformat(),
        }
        if role == "operator":
            entry["operatorName"] = author
        out.append(entry)
    return out


def _with_events(events: list[str], content: str) -> str:
    note = "[Since your last reply: " + " ".join(events) + "]"
    return f"{note}\n\n{content}" if content else note
