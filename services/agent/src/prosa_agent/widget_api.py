"""The chat widget's API, under /widget/api. Open to anyone: a buyer is identified only by the visitor
token handed out when their conversation is created.

The token is 32 random bytes; the database keeps its sha256. A wrong, missing or other conversation's
token answers 404, the same as an unknown id, so the API does not confirm which conversations exist.
Error bodies carry a `code` the widget switches on.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, StringConstraints

from prosa_agent import handoffs
from prosa_agent.agent import Agent, BotInactive, BotTurnLimit, ConversationChanged
from prosa_agent.conversations import ConversationStore
from prosa_agent.handoffs import HandoffConflict
from prosa_agent.llm import ModelRejected, ModelUnavailable
from prosa_agent.problems import problem


class NewMessage(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class HandoffRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] | None = None


class VisitorUnknown(Exception):
    pass


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


BUYER_PASS_HEADER = "x-balaio-buyer-pass"
_BUYER_PASS = re.compile(r"sp_[A-Za-z0-9_-]{20,100}")


def _buyer_pass(request: Request) -> str | None:
    """The signed-in Balaio buyer's support pass the widget sent (Balaio ADR 0019, ADR 0013 here).

    Balaio decides whether it is valid when a tool uses it; a malformed value counts as no pass.
    """
    value = request.headers.get(BUYER_PASS_HEADER, "").strip()
    return value if _BUYER_PASS.fullmatch(value) else None


def widget_router(pool: ConnectionPool, agent: Agent, store: ConversationStore) -> APIRouter:
    router = APIRouter(prefix="/widget/api")

    def authorize(request: Request, conversation_id: uuid.UUID) -> None:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        with pool.connection() as conn:
            row = conn.execute(
                "SELECT visitor_token_hash FROM agent.conversations WHERE id = %s AND channel = 'widget'",
                (conversation_id,),
            ).fetchone()
        if (
            row is None
            or scheme != "Bearer"
            or not token
            or not hmac.compare_digest(bytes(row[0]), _token_hash(token))
        ):
            raise VisitorUnknown

    def snapshot(conversation_id: uuid.UUID, after: int) -> dict[str, Any]:
        with pool.connection() as conn:
            h = handoffs.load(conn, conversation_id)
            return {
                "id": str(conversation_id),
                "status": h.status,
                "assignedTo": h.assigned_to,
                "messages": store.customer_view(conn, conversation_id, after),
            }

    def not_found() -> JSONResponse:
        return problem(404, "Not found", "no such conversation for this visitor", code="not-found")

    def closed() -> JSONResponse:
        return problem(
            409,
            "Conversation closed",
            "This conversation is closed. Start a new one.",
            code="conversation-closed",
        )

    def remember_buyer(conversation_id: uuid.UUID, buyer_pass: str | None) -> None:
        # Every message carries the page's current pass, so signing out on Balaio clears it here too.
        with pool.connection() as conn:
            conn.execute(
                "UPDATE agent.conversations SET buyer_pass = %s WHERE id = %s", (buyer_pass, conversation_id)
            )

    @router.post("/conversations", status_code=201)
    def create(request: Request) -> dict[str, Any]:
        token = secrets.token_urlsafe(32)
        with pool.connection() as conn:
            cid = store.create(conn, channel="widget", visitor_token_hash=_token_hash(token))
        remember_buyer(cid, _buyer_pass(request))
        return {"id": str(cid), "token": token, "status": "bot", "assignedTo": None, "messages": []}

    @router.get("/conversations/{conversation_id}", response_model=None)
    def read(
        request: Request, conversation_id: uuid.UUID, after: Annotated[int, Query(ge=0)] = 0
    ) -> dict[str, Any] | JSONResponse:
        try:
            authorize(request, conversation_id)
        except VisitorUnknown:
            return not_found()
        return snapshot(conversation_id, after)

    @router.post("/conversations/{conversation_id}/messages", response_model=None)
    def post_message(
        request: Request, conversation_id: uuid.UUID, message: NewMessage
    ) -> dict[str, Any] | JSONResponse:
        try:
            authorize(request, conversation_id)
        except VisitorUnknown:
            return not_found()
        remember_buyer(conversation_id, _buyer_pass(request))
        with pool.connection() as conn:
            before = store.last_message_id(conn, conversation_id)
            status = handoffs.load(conn, conversation_id).status
        if status == "closed":
            return closed()
        if status == "bot":
            try:
                agent.respond(pool.connection, conversation_id, message.text)
                return snapshot(conversation_id, before)
            except BotInactive:
                pass  # a handoff landed between the status read and the turn: store it for the person
            except BotTurnLimit:
                return problem(
                    429,
                    "Answer limit reached",
                    "This conversation reached its limit of answers from the assistant."
                    " You can talk to a person.",
                    code="bot-turn-limit",
                )
            except ModelUnavailable as e:
                return problem(503, "Assistant unavailable", str(e), code="model-unavailable")
            except ModelRejected as e:
                return problem(502, "Assistant could not answer", str(e), code="model-unavailable")
            except ConversationChanged as e:
                return problem(409, "Conversation changed", str(e), code="conversation-changed")
        with pool.connection() as conn, conn.transaction():
            state = store.state(conn, conversation_id, "widget", lock=True)
            assert state is not None
            if state.status == "closed":
                return closed()
            conn.execute(
                "INSERT INTO agent.messages (conversation_id, role, content) VALUES (%s, 'user', %s)",
                (conversation_id, message.text),
            )
        return snapshot(conversation_id, before)

    @router.post("/conversations/{conversation_id}/handoff", response_model=None)
    def handoff(
        request: Request, conversation_id: uuid.UUID, body: HandoffRequest
    ) -> dict[str, Any] | JSONResponse:
        try:
            authorize(request, conversation_id)
        except VisitorUnknown:
            return not_found()
        with pool.connection() as conn:
            before = store.last_message_id(conn, conversation_id)
            try:
                with conn.transaction():
                    handoffs.request(
                        conn,
                        conversation_id,
                        body.reason or handoffs.DEFAULT_HANDOFF_REASON,
                        source="customer",
                    )
            except HandoffConflict:
                return closed()
        return snapshot(conversation_id, before)

    return router
