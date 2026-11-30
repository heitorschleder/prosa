"""The operators' side of the handoff queue, under /handoffs (operator token, checked by the app's
middleware). Operators name themselves in each request; the name is shown to the buyer and decides who
holds a conversation. It is not verified: the sandbox has one shared operator token."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, StringConstraints

from prosa_agent import handoffs
from prosa_agent.conversations import ConversationStore

OperatorName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class OperatorBody(BaseModel):
    operator: OperatorName


class OperatorMessage(BaseModel):
    operator: OperatorName
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def handoff_router(pool: ConnectionPool, store: ConversationStore) -> APIRouter:
    router = APIRouter(prefix="/handoffs")

    @router.get("")
    def queue(
        status: Annotated[Literal["waiting", "assigned", "closed"], Query()] = "waiting",
    ) -> dict[str, Any]:
        with pool.connection() as conn:
            return {"data": handoffs.queue(conn, status)}

    @router.get("/{conversation_id}")
    def detail(conversation_id: uuid.UUID) -> dict[str, Any]:
        with pool.connection() as conn:
            h = handoffs.load(conn, conversation_id)
            return {
                "handoff": h.to_json(),
                "messages": store.customer_view(conn, conversation_id),
                "toolCalls": handoffs.tool_trace(conn, conversation_id),
            }

    @router.post("/{conversation_id}/claim")
    def claim(conversation_id: uuid.UUID, body: OperatorBody) -> dict[str, Any]:
        with pool.connection() as conn, conn.transaction():
            return handoffs.claim(conn, conversation_id, body.operator).to_json()

    @router.post("/{conversation_id}/release")
    def release(conversation_id: uuid.UUID, body: OperatorBody) -> dict[str, Any]:
        with pool.connection() as conn, conn.transaction():
            return handoffs.release(conn, conversation_id, body.operator).to_json()

    @router.post("/{conversation_id}/close")
    def close(conversation_id: uuid.UUID, body: OperatorBody) -> dict[str, Any]:
        with pool.connection() as conn, conn.transaction():
            return handoffs.close(conn, conversation_id, body.operator).to_json()

    @router.post("/{conversation_id}/messages")
    def reply(conversation_id: uuid.UUID, body: OperatorMessage) -> dict[str, int]:
        with pool.connection() as conn, conn.transaction():
            return {"messageId": handoffs.reply(conn, conversation_id, body.operator, body.text)}

    return router
