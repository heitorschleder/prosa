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
from prosa_agent.grounding import has_id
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
TOO_MANY = "Too many failed lookups in this conversation. Call handoff_to_human so a person can help."
NOT_SIGNED_IN = (
    "The customer is not signed in to Balaio. Ask for the order number and the email used at checkout,"
    " then call track_my_order with both."
)
NEEDS_EMAIL = (
    "That order is not one of the signed-in customer's recent orders. Ask for the email used at checkout"
    " and call track_my_order with the order number and that email."
)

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
        " status. Call it with no arguments first: if the customer is signed in to Balaio it returns their"
        " newest order and lists the others. Otherwise it says so; then ask the customer for the order"
        " number and the email used at checkout and call it with both.",
        closed_schema(
            {
                "order_id": UUID_SCHEMA,
                "email": {"type": "string", "description": "The email the customer used at checkout."},
            },
            [],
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


PROMISE_REASON = "it told the customer a person would help"

# A small model sometimes tells the buyer that a person will help without calling handoff_to_human,
# which leaves them waiting for no one. A reply that makes that promise queues the conversation anyway
# (see Agent.respond). Each sentence is checked on its own; only statements count (no questions, offers
# or negations), and the subject must be support ("someone from our team will", "vou te passar"), so
# "the courier will contact you" does not end the bot's part. English and Portuguese only.
_SUPPORT = (
    r"(person|human|support agent|agent|team member|specialist|member of (our|the) (support )?team"
    r"|someone (from|on) (our|the) (support )?team|pessoa|atendente|assistente|especialista"
    r"|membro da (nossa )?equipe|algu[eé]m d[ao] (nossa )?(equipe|suporte))"
)
_PROMISES = re.compile(
    "|".join(
        [
            rf"\b{_SUPPORT}s?\b.{{0,40}}\b(will|'ll|is going to|entrar(á|a|ão|ao) em contato|vai|irá|ira"
            r"|vão|irão|ser[áa] contatad)",
            r"\bI('ll| will| have|'ve| am going to)\b.{0,20}"
            r"\b(pass|hand|transfer|forward|escalat|connect)\w*",
            r"\b(vou|irei|estou)\b.{0,20}\b(encaminh|pass|transfer|conect)\w*",
        ]
    ),
    re.IGNORECASE,
)
_NOT_A_PROMISE = re.compile(
    r"\?\s*$|^\s*(if|se)\b|would you like|do you want|se quiser|\b(not|cannot|can't|won't|não|nao|nunca)\b",
    re.IGNORECASE,
)


# A message about the buyer's own order, in English or Portuguese ("where is my order?", "cadê o pedido").
_ABOUT_AN_ORDER = re.compile(
    r"\b(orders?|package|parcel|deliver\w*|shipping|shipment|track\w*|arriv\w*"
    r"|pedidos?|encomendas?|entregas?|pacotes?|rastre\w*|cheg\w*|cad[eê])\b",
    re.IGNORECASE,
)


def promises_a_person(text: str) -> bool:
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    return any(_PROMISES.search(s) and not _NOT_A_PROMISE.search(s) for s in sentences)


class CustomerToolbox:
    def __init__(
        self, balaio: BalaioClient, knowledge: KnowledgeClient, max_failed_lookups: int = MAX_FAILED_LOOKUPS
    ) -> None:
        self._balaio = balaio
        self._knowledge = knowledge
        self._max_failed_lookups = max_failed_lookups

    def specs(self) -> list[ToolSpec]:
        return SPECS

    def forced_call(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, text: str
    ) -> tuple[str, dict[str, Any]] | None:
        """`track_my_order` with no arguments for a signed-in buyer's question about an order that the model
        answered without looking (qwen2.5:7b asked for the order number instead, ADR 0013). A message that
        names an order id is left to the model."""
        if not _ABOUT_AN_ORDER.search(text) or has_id(text):
            return None
        with db() as conn:
            row = conn.execute(
                "SELECT buyer_pass FROM agent.conversations WHERE id = %s", (conversation_id,)
            ).fetchone()
        return ("track_my_order", {}) if row is not None and row[0] else None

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
            return error_result(f"{e}. Tell the customer to try again in a moment.")
        except DownstreamError as e:
            return error_result(str(e))
        except (KeyError, TypeError, ValueError) as e:
            return error_result(
                f"{name} got an unexpected response from a downstream service ({type(e).__name__})"
            )

    def _track(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, arguments: dict[str, Any]
    ) -> ToolResult:
        with db() as conn:
            row = conn.execute(
                "SELECT failed_lookups, buyer_pass FROM agent.conversations WHERE id = %s", (conversation_id,)
            ).fetchone()
        failed, support_pass = (row[0], row[1]) if row is not None else (0, None)
        # A signed-in buyer (Balaio ADR 0019) reaches their own orders with the pass; nothing is guessed, so
        # nothing counts as a failed lookup.
        mine = self._balaio.support_orders(support_pass) if support_pass else None
        if arguments.get("order_id") is None:
            if mine is None:
                return error_result(NOT_SIGNED_IN)
            orders = mine["orders"]
            if not orders:
                return ToolResult(
                    {"signedIn": True, "orders": [], "note": "This customer has no orders yet."}
                )
            return ToolResult(
                {
                    "signedIn": True,
                    "order": self._view(orders[0]),
                    "otherRecentOrders": [
                        {
                            "orderId": o["id"],
                            "status": o["status"],
                            "createdAt": o.get("createdAt"),
                            "totalMinor": o["totalMinor"],
                        }
                        for o in orders[1:]
                    ],
                }
            )
        order_id = uuid_arg(arguments, "order_id")
        if mine is not None:
            own = next((o for o in mine["orders"] if o["id"] == order_id), None)
            if own is not None:
                return ToolResult(self._view(own))
            if not arguments.get("email"):
                return error_result(NEEDS_EMAIL)
        email = text_arg(arguments, "email", 320).lower()
        if failed >= self._max_failed_lookups:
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
