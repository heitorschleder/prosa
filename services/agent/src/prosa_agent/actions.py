"""Actions the model proposes and an operator confirms.

The model can only create a PENDING action. `confirm` is called by the operator's request, never
by the model, and executes the refund at most once:

- the action row is locked (`SELECT … FOR UPDATE`) for the whole call, so concurrent confirms
  queue and the later ones see EXECUTED;
- the Vintém request carries `Idempotency-Key: prosa-action-<id>`, so a retry after a lost
  answer replays the first refund instead of making a second one;
- an action that was attempted is never expired: its refund may have landed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from prosa_agent.clients import DownstreamError, DownstreamUnavailable, VintemClient
from prosa_agent.conversations import append_event
from prosa_agent.money import format_brl


@dataclass(frozen=True)
class Action:
    id: uuid.UUID
    conversation_id: uuid.UUID
    kind: str
    payment_id: uuid.UUID
    amount_minor: int
    currency: str
    summary: str
    status: str
    attempts: int
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    expires_at: datetime
    decided_at: datetime | None

    def to_json(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "conversationId": str(self.conversation_id),
            "kind": self.kind,
            "paymentId": str(self.payment_id),
            "amountMinor": self.amount_minor,
            "currency": self.currency,
            "summary": self.summary,
            "status": self.status,
            "attempts": self.attempts,
            "error": self.error,
            "payment": self.result,
            "createdAt": self.created_at.isoformat(),
            "expiresAt": self.expires_at.isoformat(),
            "decidedAt": self.decided_at.isoformat() if self.decided_at else None,
        }


class ActionNotFound(Exception):
    pass


class ActionClosed(Exception):
    """The action is rejected, expired or failed (or executed, for reject) and cannot change."""

    def __init__(self, action: Action, message: str) -> None:
        super().__init__(message)
        self.action = action


_COLUMNS = (
    "id, conversation_id, kind, payment_id, amount_minor, currency, summary, status, attempts, result,"
    " error, created_at, expires_at, decided_at"
)


def load_action(conn: psycopg.Connection, action_id: uuid.UUID) -> Action:
    with conn.cursor(row_factory=class_row(Action)) as cur:
        action = cur.execute(f"SELECT {_COLUMNS} FROM agent.actions WHERE id = %s", (action_id,)).fetchone()
    if action is None:
        raise ActionNotFound(f"action {action_id} does not exist")
    return action


def actions_for(conn: psycopg.Connection, conversation_id: uuid.UUID) -> list[Action]:
    with conn.cursor(row_factory=class_row(Action)) as cur:
        return cur.execute(
            f"SELECT {_COLUMNS} FROM agent.actions WHERE conversation_id = %s ORDER BY created_at, id",
            (conversation_id,),
        ).fetchall()


class ActionStore:
    def __init__(self, vintem: VintemClient, ttl_s: int) -> None:
        self._vintem = vintem
        self._ttl_s = ttl_s

    def propose(
        self,
        conn: psycopg.Connection,
        conversation_id: uuid.UUID,
        payment: dict[str, Any],
        amount_minor: int,
        summary: str,
    ) -> Action:
        """Store a pending refund, or return the one already pending for this payment."""
        with conn.cursor(row_factory=class_row(Action)) as cur:
            created = cur.execute(
                f"INSERT INTO agent.actions (id, conversation_id, kind, payment_id, amount_minor, currency,"
                f" summary, expires_at) VALUES (%s, %s, 'refund', %s, %s, %s, %s,"
                f" now() + make_interval(secs => %s))"
                f" ON CONFLICT (payment_id) WHERE status = 'PENDING' DO NOTHING RETURNING {_COLUMNS}",
                (
                    uuid.uuid4(),
                    conversation_id,
                    payment["id"],
                    amount_minor,
                    payment["currency"],
                    summary,
                    self._ttl_s,
                ),
            ).fetchone()
            if created is not None:
                return created
        existing = self.pending_for(conn, payment["id"])
        if existing is None:  # closed between the insert and the read; the caller may simply retry
            raise RuntimeError(f"pending action for payment {payment['id']} changed concurrently")
        return existing

    def pending_for(self, conn: psycopg.Connection, payment_id: str) -> Action | None:
        with conn.cursor(row_factory=class_row(Action)) as cur:
            return cur.execute(
                f"SELECT {_COLUMNS} FROM agent.actions WHERE payment_id = %s AND status = 'PENDING'",
                (payment_id,),
            ).fetchone()

    def get(self, conn: psycopg.Connection, action_id: uuid.UUID) -> Action:
        with conn.cursor(row_factory=class_row(Action)) as cur:
            action = cur.execute(
                f"SELECT {_COLUMNS} FROM agent.actions WHERE id = %s", (action_id,)
            ).fetchone()
        if action is None:
            raise ActionNotFound(f"action {action_id} does not exist")
        return action

    def confirm(self, conn: psycopg.Connection, action_id: uuid.UUID) -> Action:
        unavailable: DownstreamUnavailable | None = None
        closed: ActionClosed | None = None
        with conn.transaction():
            action = self._lock(conn, action_id)
            if action.status == "EXECUTED":
                return action
            if action.status != "PENDING":
                raise ActionClosed(action, f"action {action_id} is {action.status} and cannot be confirmed")
            past_expiry = conn.execute("SELECT now() >= %s", (action.expires_at,)).fetchone()
            if action.attempts == 0 and past_expiry is not None and past_expiry[0]:
                action = self._close(conn, action, "EXPIRED", None, None)
                append_event(
                    conn,
                    action.conversation_id,
                    f"Action {action.id} expired before the operator confirmed it; nothing was refunded.",
                )
                closed = ActionClosed(
                    action, f"action {action_id} expired; ask the assistant to propose it again"
                )
            else:
                conn.execute("UPDATE agent.actions SET attempts = attempts + 1 WHERE id = %s", (action_id,))
                try:
                    result = self._vintem.refund(
                        str(action.payment_id), action.amount_minor, f"prosa-action-{action.id}"
                    )
                except DownstreamUnavailable as e:
                    unavailable = e  # keep the attempt count: the refund may have landed
                except DownstreamError as e:
                    action = self._close(conn, action, "FAILED", None, f"{e.code}: {e.detail}")
                    append_event(
                        conn,
                        action.conversation_id,
                        f"The operator confirmed action {action.id}, but Vintém refused the refund"
                        f" ({e.code}: {e.detail}). Nothing was refunded.",
                    )
                else:
                    action = self._close(conn, action, "EXECUTED", result, None)
                    refunded = format_brl(action.amount_minor)
                    total = format_brl(int(result.get("refundedMinor", 0)))
                    append_event(
                        conn,
                        action.conversation_id,
                        f"The operator confirmed action {action.id}: Vintém refunded {refunded} on payment"
                        f" {action.payment_id}. The payment is now {result.get('status')}, with {total}"
                        " refunded in total.",
                    )
        if unavailable is not None:
            raise unavailable
        if closed is not None:
            raise closed
        return action

    def reject(self, conn: psycopg.Connection, action_id: uuid.UUID) -> Action:
        with conn.transaction():
            action = self._lock(conn, action_id)
            if action.status == "REJECTED":
                return action
            if action.status != "PENDING":
                raise ActionClosed(action, f"action {action_id} is {action.status} and cannot be rejected")
            if action.attempts > 0:
                raise ActionClosed(
                    action, f"action {action_id} was already sent to Vintém; confirm it to see the outcome"
                )
            action = self._close(conn, action, "REJECTED", None, None)
            append_event(
                conn,
                action.conversation_id,
                f"The operator rejected action {action.id} (refund of {format_brl(action.amount_minor)}"
                f" on payment {action.payment_id}). Nothing was refunded.",
            )
        return action

    def _lock(self, conn: psycopg.Connection, action_id: uuid.UUID) -> Action:
        with conn.cursor(row_factory=class_row(Action)) as cur:
            action = cur.execute(
                f"SELECT {_COLUMNS} FROM agent.actions WHERE id = %s FOR UPDATE", (action_id,)
            ).fetchone()
        if action is None:
            raise ActionNotFound(f"action {action_id} does not exist")
        return action

    def _close(
        self,
        conn: psycopg.Connection,
        action: Action,
        status: str,
        result: dict[str, Any] | None,
        error: str | None,
    ) -> Action:
        with conn.cursor(row_factory=class_row(Action)) as cur:
            closed = cur.execute(
                f"UPDATE agent.actions SET status = %s, result = %s, error = %s, decided_at = now()"
                f" WHERE id = %s RETURNING {_COLUMNS}",
                (status, Jsonb(result) if result is not None else None, error, action.id),
            ).fetchone()
        assert closed is not None
        return closed
