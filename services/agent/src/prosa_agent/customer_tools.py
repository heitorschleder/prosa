"""The tools a buyer's conversation in the chat widget may use.

The person on the other side is not authenticated, so the toolbox is the trust boundary: no payment
lookups, no refunds, and an order is shown only to someone who knows both its number and the email it
was bought with. A wrong email and an unknown order give the same answer, and a conversation that
keeps guessing is cut off.
"""

from __future__ import annotations

import re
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

# Balaio's shipment states (ADR 0009 there), in words a 7B model will not misread: "READY_FOR_PICKUP"
# alone reads like "come and collect it".
SHIPMENT_STATUS_MEANING = {
    "READY_FOR_PICKUP": "Packed by the seller and waiting for a courier to collect it."
    " The customer does not pick it up.",
    "ASSIGNED": "A courier accepted the delivery and is on the way to the seller to collect it.",
    "PICKED_UP": "The courier collected the package and is taking it to the customer.",
    "DELIVERED": "Delivered to the customer's address.",
    "DELIVERY_FAILED": "The courier could not deliver it. A person from support should help.",
}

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


PROMISE_REASON = "its reply said a person would help"

# A small model sometimes tells the buyer that a person will help without calling handoff_to_human,
# which leaves them waiting for no one. A reply that reads like that promise queues the conversation
# anyway (see Agent.respond). False positives cost an operator a look; false negatives cost a buyer
# who waits for nobody, so the patterns lean towards matching. English and Portuguese only.
_PROMISES = re.compile(
    "|".join(
        [
            r"\b(will|'ll|is going to) (contact|get back to|reach out to|answer|reply to) you",
            r"\b(a|an|our) (person|human|support agent|agent|team member|specialist)s? (will|is going to)",
            r"\b(pass|hand|transfer|forward|escalat)\w* .{0,40}\bto (a|an|our)"
            r" (person|human|agent|team|specialist)",
            r"\bentrar(á|a|ão|ao) em contato",
            r"\b(assistente|atendente|suporte|agente) humano",
            r"\bencaminh\w* .{0,60}(pessoa|humano|atendente|equipe|especialista)",
            r"\b(pessoa|atendente|membro da (nossa )?equipe|especialista)s?"
            r" (vai|irá|ira|vão|irão) (responder|atender|ajudar)",
        ]
    ),
    re.IGNORECASE,
)


def promises_a_person(text: str) -> bool:
    return _PROMISES.search(text) is not None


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
            shipment: dict[str, Any] = {
                "trackingCode": view["trackingCode"],
                "sellerName": view.get("sellerName"),
                "status": view["status"],
                "destination": view.get("destination"),
                "timeline": view.get("timeline", [])[-TIMELINE_EVENTS:],
                "updatedAt": view.get("updatedAt"),
            }
            if view["status"] in SHIPMENT_STATUS_MEANING:
                shipment["statusMeaning"] = SHIPMENT_STATUS_MEANING[view["status"]]
            shipments.append(shipment)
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
