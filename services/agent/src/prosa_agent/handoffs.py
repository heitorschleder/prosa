"""Handing a widget conversation to a person: bot → waiting → assigned → closed.

Every transition locks the conversation row first (`SELECT … FOR UPDATE`) and decides from what it
reads, so two operators claiming at once go one after the other and the second sees the first one's
claim. Callers own the transaction. Each transition records an `event` message the buyer sees.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import psycopg

from prosa_agent.conversations import append_event

STATUSES = ("bot", "waiting", "assigned", "closed")
PREVIEW_CHARS = 160

_COLUMNS = "id, status, handoff_reason, handoff_at, assigned_to, assigned_at, closed_at, created_at"

# The widget's "talk to a person" button sends no reason; the event then says only that the customer asked.
DEFAULT_HANDOFF_REASON = "Customer asked for a person"


class HandoffNotFound(Exception):
    pass


class HandoffConflict(Exception):
    """The conversation is not in a state that allows this (closed, or held by someone else)."""

    def __init__(self, message: str, handoff: Handoff) -> None:
        super().__init__(message)
        self.handoff = handoff


@dataclass(frozen=True)
class Handoff:
    id: uuid.UUID
    status: str
    reason: str | None
    handoff_at: datetime | None
    assigned_to: str | None
    assigned_at: datetime | None
    closed_at: datetime | None
    created_at: datetime

    def to_json(self) -> dict[str, Any]:
        def iso(d: datetime | None) -> str | None:
            return d.isoformat() if d else None

        return {
            "id": str(self.id),
            "status": self.status,
            "reason": self.reason,
            "handoffAt": iso(self.handoff_at),
            "assignedTo": self.assigned_to,
            "assignedAt": iso(self.assigned_at),
            "closedAt": iso(self.closed_at),
            "createdAt": iso(self.created_at),
        }


def _row(conn: psycopg.Connection, conversation_id: uuid.UUID, lock: bool) -> Handoff:
    row = conn.execute(
        f"SELECT {_COLUMNS} FROM agent.conversations WHERE id = %s AND channel = 'widget'"
        + (" FOR UPDATE" if lock else ""),
        (conversation_id,),
    ).fetchone()
    if row is None:
        raise HandoffNotFound(f"conversation {conversation_id} is not a widget conversation")
    return Handoff(*row)


def load(conn: psycopg.Connection, conversation_id: uuid.UUID) -> Handoff:
    return _row(conn, conversation_id, lock=False)


def _update(
    conn: psycopg.Connection, conversation_id: uuid.UUID, sets: str, params: tuple[Any, ...]
) -> Handoff:
    row = conn.execute(
        f"UPDATE agent.conversations SET {sets} WHERE id = %s RETURNING {_COLUMNS}",
        (*params, conversation_id),
    ).fetchone()
    assert row is not None
    return Handoff(*row)


def request(
    conn: psycopg.Connection,
    conversation_id: uuid.UUID,
    reason: str,
    source: Literal["customer", "assistant"],
) -> Handoff:
    current = _row(conn, conversation_id, lock=True)
    if current.status == "closed":
        raise HandoffConflict("this conversation is closed", current)
    if current.status != "bot":
        return current
    if source == "customer":
        event = "The customer asked for a person"
        append_event(
            conn, conversation_id, event if reason == DEFAULT_HANDOFF_REASON else f"{event}: {reason}"
        )
    else:
        append_event(conn, conversation_id, f"The assistant handed the conversation to a person: {reason}")
    return _update(
        conn, conversation_id, "status = 'waiting', handoff_reason = %s, handoff_at = now()", (reason,)
    )


def claim(conn: psycopg.Connection, conversation_id: uuid.UUID, operator: str) -> Handoff:
    current = _row(conn, conversation_id, lock=True)
    if current.status == "assigned" and current.assigned_to == operator:
        return current
    if current.status != "waiting":
        raise HandoffConflict(_not_claimable(current), current)
    append_event(conn, conversation_id, f"{operator} joined the conversation")
    return _update(
        conn, conversation_id, "status = 'assigned', assigned_to = %s, assigned_at = now()", (operator,)
    )


def release(conn: psycopg.Connection, conversation_id: uuid.UUID, operator: str) -> Handoff:
    _held_by(conn, conversation_id, operator)
    append_event(conn, conversation_id, f"{operator} returned the conversation to the queue")
    return _update(conn, conversation_id, "status = 'waiting', assigned_to = NULL, assigned_at = NULL", ())


def close(conn: psycopg.Connection, conversation_id: uuid.UUID, operator: str) -> Handoff:
    current = _row(conn, conversation_id, lock=True)
    if current.status != "waiting":
        _check_holder(current, operator)
    append_event(conn, conversation_id, f"{operator} closed the conversation")
    return _update(conn, conversation_id, "status = 'closed', closed_at = now()", ())


def reply(conn: psycopg.Connection, conversation_id: uuid.UUID, operator: str, text: str) -> int:
    _held_by(conn, conversation_id, operator)
    row = conn.execute(
        "INSERT INTO agent.messages (conversation_id, role, content, author) VALUES (%s, 'operator', %s, %s)"
        " RETURNING id",
        (conversation_id, text, operator),
    ).fetchone()
    assert row is not None
    return int(row[0])


def queue(conn: psycopg.Connection, status: str, limit: int = 50) -> list[dict[str, Any]]:
    """Widget conversations in `status`, longest waiting first. `waitingMessages` counts the buyer's
    messages since a person last replied (all of them when no one has)."""
    rows = conn.execute(
        """
        SELECT c.id, c.status, c.handoff_reason, c.handoff_at, c.assigned_to, c.created_at,
               (SELECT m.content FROM agent.messages m
                 WHERE m.conversation_id = c.id AND m.role = 'user' ORDER BY m.id DESC LIMIT 1),
               (SELECT count(*) FROM agent.messages m
                 WHERE m.conversation_id = c.id AND m.role = 'user'
                   AND m.id > coalesce((SELECT max(o.id) FROM agent.messages o
                                         WHERE o.conversation_id = c.id AND o.role = 'operator'), 0))
          FROM agent.conversations c
         WHERE c.channel = 'widget' AND c.status = %s
         ORDER BY c.handoff_at NULLS LAST, c.created_at
         LIMIT %s
        """,
        (status, limit),
    ).fetchall()
    return [
        {
            "id": str(cid),
            "status": st,
            "reason": reason,
            "handoffAt": handoff_at.isoformat() if handoff_at else None,
            "assignedTo": assigned_to,
            "createdAt": created_at.isoformat(),
            "lastCustomerMessage": (last or "")[:PREVIEW_CHARS],
            "waitingMessages": int(waiting),
        }
        for cid, st, reason, handoff_at, assigned_to, created_at, last, waiting in rows
    ]


def tool_trace(conn: psycopg.Connection, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    """The assistant's tool calls in this conversation, so the person taking over sees what it looked up."""
    rows = conn.execute(
        """
        SELECT call ->> 'name', call -> 'arguments', a.created_at,
               coalesce((SELECT t.is_error FROM agent.messages t
                          WHERE t.conversation_id = a.conversation_id AND t.role = 'tool'
                            AND t.tool_call_id = call ->> 'id' LIMIT 1), false)
          FROM agent.messages a, jsonb_array_elements(a.tool_calls) AS call
         WHERE a.conversation_id = %s AND a.role = 'assistant' AND a.tool_calls IS NOT NULL
         ORDER BY a.id
        """,
        (conversation_id,),
    ).fetchall()
    return [
        {"name": name, "arguments": arguments, "isError": is_error, "at": at.isoformat()}
        for name, arguments, at, is_error in rows
    ]


def _held_by(conn: psycopg.Connection, conversation_id: uuid.UUID, operator: str) -> Handoff:
    current = _row(conn, conversation_id, lock=True)
    _check_holder(current, operator)
    return current


def _check_holder(current: Handoff, operator: str) -> None:
    if current.status == "assigned" and current.assigned_to == operator:
        return
    if current.status == "assigned":
        raise HandoffConflict(f"{current.assigned_to} has this conversation", current)
    if current.status == "closed":
        raise HandoffConflict("this conversation is closed", current)
    raise HandoffConflict("claim this conversation first", current)


def _not_claimable(current: Handoff) -> str:
    if current.status == "assigned":
        return f"{current.assigned_to} has this conversation"
    if current.status == "closed":
        return "this conversation is closed"
    return "the assistant is still answering this conversation; the customer has not asked for a person"
