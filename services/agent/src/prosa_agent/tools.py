"""The tools the model may call. Reads run immediately; the one write only proposes an action.

Every argument is checked here, whatever the model's schema compliance: ids must be UUIDs before
they go into a URL, amounts must be integer centavos, and a refund proposal is checked against the
payment as Vintém reports it right now.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from prosa_agent.actions import ActionStore
from prosa_agent.clients import (
    BalaioClient,
    DownstreamError,
    DownstreamUnavailable,
    KnowledgeClient,
    NotFound,
    VintemClient,
)
from prosa_agent.db import ConnectionFactory
from prosa_agent.llm import ToolSpec
from prosa_agent.money import format_brl

SEARCH_HITS = 4
PASSAGE_CHARS = 1200
TIMELINE_EVENTS = 5
# Balaio's payments are found in Vintém by description; give up after this many pages of 100.
PAYMENT_SCAN_PAGES = 5
REFUNDABLE = ("CAPTURED", "PAID", "PARTIALLY_REFUNDED")


@dataclass(frozen=True)
class ToolResult:
    content: dict[str, Any]
    is_error: bool = False
    action_id: uuid.UUID | None = None
    # Set by the customer channel's handoff tool; the agent loop moves the conversation to the queue.
    handoff_reason: str | None = None


class ToolInputError(Exception):
    pass


def closed_schema(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


UUID_SCHEMA = {
    "type": "string",
    "format": "uuid",
    "description": "A UUID such as 3f2b9c1e-8d4a-4f6b-9e2c-1a7d5b8c9e0f",
}

SEARCH_DOCS = ToolSpec(
    "search_docs",
    "Search the Vintém (payments) and Balaio (marketplace) documentation. Use it for how-to and policy"
    " questions. Returns passages with the document path to cite.",
    closed_schema(
        {
            "query": {"type": "string", "description": "The question or keywords, in English."},
            "product": {
                "type": "string",
                "enum": ["vintem", "balaio"],
                "description": "Limit to one product.",
            },
        },
        ["query"],
    ),
)

SPECS = [
    SEARCH_DOCS,
    ToolSpec(
        "get_payment",
        "Look up a Vintém payment by id: status, amounts in centavos and how much can still be refunded.",
        closed_schema({"payment_id": UUID_SCHEMA}, ["payment_id"]),
    ),
    ToolSpec(
        "track_order",
        "Look up a Balaio order by id: order status, items, payment status, the Vintém payment id, and each"
        " package's delivery status, timeline and live position.",
        closed_schema({"order_id": UUID_SCHEMA}, ["order_id"]),
    ),
    ToolSpec(
        "propose_refund",
        "Propose refunding part or all of a Vintém payment. This does NOT refund: it creates an action the"
        " operator must confirm. Amount in integer centavos (R$ 25,00 = 2500).",
        closed_schema(
            {
                "payment_id": UUID_SCHEMA,
                "amount_minor": {
                    "type": "integer",
                    "description": "Centavos, more than 0, e.g. 2500 for R$ 25,00.",
                },
                "reason": {"type": "string", "description": "Why, in a few words, for the operator."},
            },
            ["payment_id", "amount_minor", "reason"],
        ),
    ),
]


class Toolbox:
    def __init__(
        self,
        vintem: VintemClient,
        balaio: BalaioClient,
        knowledge: KnowledgeClient,
        actions: ActionStore,
        refund_limit_minor: int,
    ) -> None:
        self._vintem = vintem
        self._balaio = balaio
        self._knowledge = knowledge
        self._actions = actions
        self._refund_limit_minor = refund_limit_minor

    @property
    def actions(self) -> ActionStore:
        return self._actions

    def specs(self) -> list[ToolSpec]:
        return SPECS

    def run(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, name: str, arguments: dict[str, Any]
    ) -> ToolResult:
        try:
            if name == "search_docs":
                return search_docs(self._knowledge, arguments)
            if name == "get_payment":
                return ToolResult(_payment_view(self._vintem.get_payment(uuid_arg(arguments, "payment_id"))))
            if name == "track_order":
                return self._track_order(uuid_arg(arguments, "order_id"))
            if name == "propose_refund":
                return self._propose_refund(db, conversation_id, arguments)
            raise ToolInputError(f"unknown tool {name!r}; available: {', '.join(s.name for s in SPECS)}")
        except ToolInputError as e:
            return error_result(str(e))
        except NotFound as e:
            return error_result(f"not found: {e.detail}")
        except DownstreamUnavailable as e:
            return error_result(f"{e}. Tell the operator to try again in a moment.")
        except DownstreamError as e:
            return error_result(str(e))
        except (KeyError, TypeError, ValueError) as e:
            return error_result(
                f"{name} got an unexpected response from a downstream service ({type(e).__name__}: {e})"
            )

    def _track_order(self, order_id: str) -> ToolResult:
        order = self._balaio.get_order(order_id)
        shipments = []
        for s in self._balaio.order_shipments(order_id):
            view = self._balaio.tracking(s["trackingCode"])
            shipments.append(
                {
                    "trackingCode": view["trackingCode"],
                    "sellerName": view.get("sellerName"),
                    "status": view["status"],
                    "destination": view.get("destination"),
                    "timeline": view.get("timeline", [])[-TIMELINE_EVENTS:],
                    "currentPosition": view.get("currentPosition"),
                    "updatedAt": view.get("updatedAt"),
                }
            )
        attempt = order.get("payment")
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
            "payment": (
                {k: attempt.get(k) for k in ("method", "status", "declineReason")} if attempt else None
            ),
            "vintemPaymentId": self._find_vintem_payment(order["id"], attempt["id"]) if attempt else None,
            "shipments": shipments,
        }
        for key in ("cancelReason", "declineReason", "expiresAt"):
            if order.get(key):
                content[key] = order[key]
        if not shipments and order["status"] == "CONFIRMED":
            content["note"] = "No packages yet: shipping creates them shortly after the order is confirmed."
        return ToolResult(content)

    def _find_vintem_payment(self, order_id: str, attempt_id: str) -> str | None:
        description = f"Balaio order {order_id} payment {attempt_id}"
        after: str | None = None
        for _ in range(PAYMENT_SCAN_PAGES):
            page = self._vintem.list_payments(limit=100, starting_after=after)
            for p in page["data"]:
                if p["description"] == description:
                    found: str = p["id"]
                    return found
            if not page["hasMore"] or not page["data"]:
                return None
            after = page["data"][-1]["id"]
        return None

    def _propose_refund(
        self, db: ConnectionFactory, conversation_id: uuid.UUID, arguments: dict[str, Any]
    ) -> ToolResult:
        payment_id = uuid_arg(arguments, "payment_id")
        amount = arguments.get("amount_minor")
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ToolInputError("amount_minor must be an integer number of centavos (R$ 25,00 = 2500)")
        if amount <= 0:
            raise ToolInputError("amount_minor must be positive")
        text_arg(arguments, "reason", 500)
        with db() as conn:
            existing = self._actions.pending_for(conn, payment_id)
        if existing is not None:
            return _proposal(
                existing.id,
                existing.summary,
                note="A refund for this payment is already waiting for the operator; this is it.",
            )
        payment = self._vintem.get_payment(payment_id)
        if payment["status"] not in REFUNDABLE:
            raise ToolInputError(
                f"payment {payment_id} is {payment['status']}; only captured or paid payments can be refunded"
            )
        refundable = int(payment["capturedMinor"]) - int(payment["refundedMinor"])
        if amount > refundable:
            raise ToolInputError(f"only {format_brl(refundable)} is refundable on payment {payment_id}")
        if amount > self._refund_limit_minor:
            limit = format_brl(self._refund_limit_minor)
            raise ToolInputError(
                f"{format_brl(amount)} is above the assistant's limit of {limit};"
                " an operator must refund it in the Vintém dashboard"
            )
        captured = format_brl(int(payment["capturedMinor"]))
        left = format_brl(refundable - amount)
        summary = (
            f"Refund {format_brl(amount)} of {captured} on {_method(payment)} payment {payment_id}"
            f" ({payment['description']}). {left} stays refundable."
        )
        with db() as conn, conn.transaction():
            action = self._actions.propose(conn, conversation_id, payment, amount, summary)
        if action.amount_minor != amount:  # another turn proposed one for this payment meanwhile
            return _proposal(
                action.id,
                action.summary,
                note="A refund for this payment is already waiting for the operator; this is it.",
            )
        return _proposal(action.id, action.summary)


def search_docs(knowledge: KnowledgeClient, arguments: dict[str, Any]) -> ToolResult:
    query = text_arg(arguments, "query", 500)
    product = arguments.get("product")
    if product is not None and product not in ("vintem", "balaio"):
        raise ToolInputError("product must be vintem or balaio, or left out")
    hits = knowledge.search(query, k=SEARCH_HITS, source=product)
    return ToolResult(
        {
            "passages": [
                {
                    "path": f"{h['source']}/{h['path']}",
                    "section": h["heading"],
                    "text": h["text"][:PASSAGE_CHARS],
                }
                for h in hits
            ]
        }
    )


def _proposal(action_id: uuid.UUID, summary: str, note: str | None = None) -> ToolResult:
    content: dict[str, Any] = {
        "actionId": str(action_id),
        "status": "PENDING_CONFIRMATION",
        "summary": summary,
        "nextStep": "Nothing has been refunded. Ask the operator to confirm or reject this action.",
    }
    if note:
        content["note"] = note
    return ToolResult(content, action_id=action_id)


def _payment_view(p: dict[str, Any]) -> dict[str, Any]:
    refundable = int(p["capturedMinor"]) - int(p["refundedMinor"]) if p["status"] in REFUNDABLE else 0
    view = {
        k: p.get(k)
        for k in (
            "id",
            "method",
            "status",
            "amountMinor",
            "capturedMinor",
            "refundedMinor",
            "currency",
            "description",
            "declineReason",
            "createdAt",
        )
    }
    view["refundableMinor"] = refundable
    if p.get("card"):
        view["cardLast4"] = p["card"].get("last4")
    return view


def _method(p: dict[str, Any]) -> str:
    if p["method"] == "CARD" and p.get("card"):
        return f"card •••• {p['card']['last4']}"
    return "Pix" if p["method"] == "PIX" else str(p["method"]).lower()


def error_result(message: str) -> ToolResult:
    return ToolResult({"error": message}, is_error=True)


def uuid_arg(arguments: dict[str, Any], key: str) -> str:
    value = arguments.get(key)
    if value is None:
        raise ToolInputError(f"{key} is required")
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise ToolInputError(f"{key} must be a UUID, got {str(value)[:60]!r}") from None


def text_arg(arguments: dict[str, Any], key: str, max_chars: int) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{key} is required")
    return value.strip()[:max_chars]
