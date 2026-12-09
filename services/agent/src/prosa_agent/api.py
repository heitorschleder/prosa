"""HTTP API: the operator's copilot chat and action confirmations, the handoff queue, and the chat
widget's API.

Every route except /health and /widget/* needs `Authorization: Bearer <OPERATOR_TOKEN>`. The widget's
routes authenticate the buyer by visitor token instead (see widget_api). Errors are
application/problem+json.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import anthropic
import psycopg
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, StringConstraints

from prosa_agent.actions import ActionClosed, ActionNotFound, ActionStore, actions_for, load_action
from prosa_agent.agent import Agent, ConversationChanged, ConversationNotFound
from prosa_agent.claude_chat import ClaudeChat
from prosa_agent.clients import BalaioClient, DownstreamUnavailable, KnowledgeClient, VintemClient
from prosa_agent.config import Settings
from prosa_agent.conversations import ConversationStore
from prosa_agent.customer_tools import CustomerToolbox
from prosa_agent.db import connect, migrate
from prosa_agent.handoff_api import handoff_router
from prosa_agent.handoffs import HandoffConflict, HandoffNotFound
from prosa_agent.llm import ChatModel, ModelRejected, ModelUnavailable
from prosa_agent.ollama_chat import OllamaChat
from prosa_agent.problems import problem
from prosa_agent.prompts import CUSTOMER_SYSTEM
from prosa_agent.tools import Toolbox
from prosa_agent.widget_api import widget_router

RETRY_AFTER_S = 5
# The widget's API (visitor tokens) and the static widget and console files need no operator token.
OPEN_PREFIXES = ("/widget/", "/console")


class NewMessage(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


def model_from_settings(settings: Settings) -> ChatModel:
    if settings.provider == "claude":
        return ClaudeChat(settings.claude_model, anthropic.Anthropic(timeout=settings.chat_timeout_s))
    return OllamaChat(settings.ollama_url, settings.chat_model, settings.chat_timeout_s)


def toolbox_from_settings(settings: Settings) -> Toolbox:
    vintem = VintemClient(settings.vintem_url, settings.vintem_api_key, settings.http_timeout_s)
    return Toolbox(
        vintem=vintem,
        balaio=BalaioClient(
            settings.balaio_orders_url, settings.balaio_shipping_url, settings.http_timeout_s
        ),
        knowledge=KnowledgeClient(settings.knowledge_url, settings.http_timeout_s),
        actions=ActionStore(vintem, settings.action_ttl_s),
        refund_limit_minor=settings.refund_limit_minor,
    )


def customer_toolbox_from_settings(settings: Settings) -> CustomerToolbox:
    return CustomerToolbox(
        balaio=BalaioClient(
            settings.balaio_orders_url, settings.balaio_shipping_url, settings.http_timeout_s
        ),
        knowledge=KnowledgeClient(settings.knowledge_url, settings.http_timeout_s),
    )


def create_app(
    settings: Settings,
    model: ChatModel | None = None,
    toolbox: Toolbox | None = None,
    customer_toolbox: CustomerToolbox | None = None,
) -> FastAPI:
    tools = toolbox or toolbox_from_settings(settings)
    actions = tools.actions
    store = ConversationStore()
    chat_model = model or model_from_settings(settings)
    # Forced search adds a tool call the model did not make; Claude follows the prompt, and an assistant
    # turn without Claude's own thinking blocks is not something to replay to it (ADR 0011).
    agent = Agent(
        chat_model,
        tools,
        store,
        settings.max_tool_rounds,
        force_search=settings.provider == "ollama",
        cite_sources=True,
    )
    customer_tools = customer_toolbox or customer_toolbox_from_settings(settings)
    widget_agent = Agent(
        chat_model,
        customer_tools,
        store,
        settings.max_tool_rounds,
        system=CUSTOMER_SYSTEM,
        channel="widget",
        max_bot_turns=settings.widget_max_bot_turns,
        # Same reason as force_search above: a made-up tool call is never replayed to Claude (ADR 0011, 0013).
        forced_call=customer_tools.forced_call if settings.provider == "ollama" else None,
    )
    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=5,
        kwargs={"application_name": "prosa-agent"},
        check=ConnectionPool.check_connection,
        open=False,
        timeout=settings.db_pool_timeout_s,
    )
    expected_auth = f"Bearer {settings.operator_token}".encode()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        with connect(settings.database_url) as conn:
            migrate(conn)
        pool.open(wait=True)
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="Prosa agent", lifespan=lifespan)

    @app.middleware("http")
    async def operator_only(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if path != "/health" and not path.startswith(OPEN_PREFIXES):
            given = request.headers.get("authorization", "").encode()
            if not secrets.compare_digest(given, expected_auth):
                return problem(401, "Unauthenticated", "send Authorization: Bearer <operator token>")
        return await call_next(request)

    @app.exception_handler(ModelUnavailable)
    async def on_model(_: Request, exc: ModelUnavailable) -> JSONResponse:
        return problem(503, "Chat model unavailable", str(exc))

    @app.exception_handler(ModelRejected)
    async def on_model_rejected(_: Request, exc: ModelRejected) -> JSONResponse:
        return problem(
            502,
            "Chat model rejected the request",
            f"{exc}. If the conversation is very long, start a new one.",
        )

    @app.exception_handler(ConversationChanged)
    async def on_changed(_: Request, exc: ConversationChanged) -> JSONResponse:
        return problem(409, "Conversation changed", str(exc))

    @app.exception_handler(HandoffConflict)
    async def on_handoff_conflict(_: Request, exc: HandoffConflict) -> JSONResponse:
        return problem(409, "Handoff conflict", str(exc), handoff=exc.handoff.to_json())

    @app.exception_handler(ConversationNotFound)
    @app.exception_handler(HandoffNotFound)
    @app.exception_handler(ActionNotFound)
    async def on_not_found(_: Request, exc: Exception) -> JSONResponse:
        return problem(404, "Not found", str(exc))

    @app.exception_handler(ActionClosed)
    async def on_closed(_: Request, exc: ActionClosed) -> JSONResponse:
        return problem(409, "Action closed", str(exc), action=exc.action.to_json())

    @app.exception_handler(DownstreamUnavailable)
    async def on_downstream(_: Request, exc: DownstreamUnavailable) -> JSONResponse:
        response = problem(
            503,
            "Downstream unavailable",
            f"{exc}. Nothing is lost: confirm again shortly; the refund is retried with the same key.",
        )
        response.headers["Retry-After"] = str(RETRY_AFTER_S)
        return response

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(psycopg.OperationalError)
    async def on_database(_: Request, exc: Exception) -> JSONResponse:
        return problem(503, "Database unavailable", f"database unavailable: {exc}")

    @app.exception_handler(RequestValidationError)
    async def on_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return problem(422, "Invalid request", "; ".join(messages))

    app.include_router(widget_router(pool, widget_agent, store))
    app.include_router(handoff_router(pool, store))

    @app.get("/health")
    def health() -> dict[str, str]:
        with pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.post("/conversations", status_code=201)
    def create_conversation() -> dict[str, str]:
        with pool.connection() as conn:
            return {"id": str(store.create(conn))}

    @app.get("/conversations/{conversation_id}")
    def get_conversation(conversation_id: uuid.UUID) -> dict[str, Any]:
        with pool.connection() as conn:
            if not store.exists(conn, conversation_id):
                raise ConversationNotFound(f"conversation {conversation_id} does not exist")
            return {
                "id": str(conversation_id),
                "messages": store.transcript(conn, conversation_id),
                "actions": [a.to_json() for a in actions_for(conn, conversation_id)],
            }

    @app.post("/conversations/{conversation_id}/messages")
    def post_message(conversation_id: uuid.UUID, message: NewMessage) -> dict[str, Any]:
        turn = agent.respond(pool.connection, conversation_id, message.text)
        return {
            "reply": turn.reply,
            "toolCalls": turn.tool_calls,
            "actions": [a.to_json() for a in turn.actions],
        }

    @app.get("/actions/{action_id}")
    def get_action(action_id: uuid.UUID) -> dict[str, Any]:
        with pool.connection() as conn:
            return load_action(conn, action_id).to_json()

    @app.post("/actions/{action_id}/confirm")
    def confirm(action_id: uuid.UUID) -> dict[str, Any]:
        with pool.connection() as conn:
            return actions.confirm(conn, action_id).to_json()

    @app.post("/actions/{action_id}/reject")
    def reject(action_id: uuid.UUID) -> dict[str, Any]:
        with pool.connection() as conn:
            return actions.reject(conn, action_id).to_json()

    if settings.static_dir:
        # After the routes, so /widget/api/* reaches the widget router first.
        static = Path(settings.static_dir)
        app.mount("/widget", StaticFiles(directory=static / "widget"), name="widget")
        app.mount("/console", StaticFiles(directory=static / "console", html=True), name="console")

    return app


def create_app_from_env() -> FastAPI:
    """Entry point for `uvicorn --factory prosa_agent.api:create_app_from_env`."""
    return create_app(Settings.from_env())
