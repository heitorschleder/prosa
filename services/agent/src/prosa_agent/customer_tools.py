"""The tools a buyer's conversation in the chat widget may use.

The person on the other side is not authenticated, so the toolbox is the trust boundary: no payment
lookups, no refunds, and an order is shown only to someone who knows both its number and the email it
was bought with. A wrong email and an unknown order give the same answer, and a conversation that
keeps guessing is cut off.
"""

from __future__ import annotations

import uuid
from typing import Any

from prosa_agent.clients import (
    BalaioClient,
    DownstreamError,
    DownstreamUnavailable,
    KnowledgeClient,
    NotFound,
)
from prosa_agent.db import ConnectionFactory
from prosa_agent.llm import ToolSpec
from prosa_agent.tools import (
    SEARCH_DOCS,
    TIMELINE_EVENTS,
    UUID_SCHEMA,
    ToolInputError,
    ToolResult,
    closed_schema,
    error_result,
    search_docs,
    text_arg,
    uuid_arg,
)

MAX_FAILED_LOOKUPS = 5
HANDOFF_REASON_CHARS = 300
NO_MATCH = (
    "No order with that number and email. Ask the customer to check both; they are in the order confirmation."
)
TOO_MANY = "Too many failed lookups in this conversation. Offer to hand the customer to a person."

SPECS = [
    SEARCH_DOCS,
    ToolSpec(
        "track_my_order",
        "Look up the customer's own Balaio order: status, items, payment status and each package's delivery"
        " status. Needs the order number and the email used at checkout, both from the customer.",
        closed_schema(
            {
                "order_id": UUID_SCHEMA,
                "email": {"type": "string", "description": "The email the customer used at checkout."},
            },
            ["order_id", "email"],
        ),
    ),
    ToolSpec(
        "handoff_to_human",
        "Hand the conversation to a support person. Use it for refunds, cancellations, changes to an order,"
        " complaints, anything you cannot answer from the tools, or whenever the customer asks for a person.",
        closed_schema(
            {"reason": {"type": "string", "description": "What the customer needs, in one sentence."}},
            ["reason"],
        ),
    ),
]


class CustomerToolbox:
    def __init__(
        self, balaio: BalaioClient, knowledge: KnowledgeClient, max_failed_lookups: int = MAX_FAILED_LOOKUPS
    ) -> None:
        self._balaio = balaio
        self._knowledge = knowledge
        self._max_failed_lookups = max_failed_lookups

    def specs(self) -> list[ToolSpec]:
        return SPECS

    def run(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, name: str, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            if name == "search_docs":
                return search_docs(self._knowledge, arguments)
            if name == "track_my_order":
                return self._track(db, conversation_id, arguments)
            if name == "handoff_to_human":
                reason = text_arg(arguments, "reason", HANDOFF_REASON_CHARS)
                return ToolResult(
                    {
                        "status": "HANDED_OFF",
                        "nextStep": "Tell the customer a person will answer here; do not answer further"
                        " questions yourself.",
                    },
                    handoff_reason=reason,
                )
            raise ToolInputError(f"unknown tool {name!r}; available: {', '.join(s.name for s in SPECS)}")
        except ToolInputError as e:
            return error_result(str(e))
        except DownstreamUnavailable as e:
            return error_result(f"{e}. Tell the customer to try again in a moment, or offer a person.")
        except DownstreamError as e:
            return error_result(str(e))
        except (KeyError, TypeError, ValueError) as e:
            return error_result(
                f"{name} got an unexpected response from a downstream service ({type(e).__name__})"
            )

    def _track(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, arguments: dict[str, Any]
    ) -> ToolResult:
        order_id = uuid_arg(arguments, "order_id")
        email = text_arg(arguments, "email", 320).lower()
        with db() as conn:
            row = conn.execute(
                "SELECT failed_lookups FROM agent.conversations WHERE id = %s", (conversation_id,)
            ).fetchone()
        if row is not None and row[0] >= self._max_failed_lookups:
            return error_result(TOO_MANY)
        try:
            order = self._balaio.get_order(order_id)
        except NotFound:
            order = None
        if order is None or str(order["buyer"]["email"]).strip().lower() != email:
            with db() as conn, conn.transaction():
                conn.execute(
                    "UPDATE agent.conversations SET failed_lookups = failed_lookups + 1 WHERE id = %s",
                    (conversation_id,),
                )
            return error_result(NO_MATCH)
        return ToolResult(self._view(order))

    def _view(self, order: dict[str, Any]) -> dict[str, Any]:
        shipments = []
        for s in self._balaio.order_shipments(order["id"]):
            view = self._balaio.tracking(s["trackingCode"])
            shipments.append(
                {
                    "trackingCode": view["trackingCode"],
                    "sellerName": view.get("sellerName"),
                    "status": view["status"],
                    "destination": view.get("destination"),
                    "timeline": view.get("timeline", [])[-TIMELINE_EVENTS:],
                    "updatedAt": view.get("updatedAt"),
                }
            )
        payment = order.get("payment")
        content: dict[str, Any] = {
            "orderId": order["id"],
            "status": order["status"],
            "totalMinor": order["totalMinor"],
            "currency": order["currency"],
            "createdAt": order.get("createdAt"),
            "lines": [
                {"title": li["title"], "quantity": li["quantity"], "sellerName": li["sellerName"]}
                for li in order.get("lines", [])
            ],
            "paymentStatus": payment.get("status") if payment else None,
            "shipments": shipments,
        }
        for key in ("cancelReason", "declineReason"):
            if order.get(key):
                content[key] = order[key]
        return content
