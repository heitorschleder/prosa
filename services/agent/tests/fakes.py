"""In-memory stand-ins for Vintém, Balaio, the knowledge service and the chat model."""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from typing import Any

import httpx

from prosa_agent.actions import ActionStore
from prosa_agent.clients import BalaioClient, KnowledgeClient, VintemClient
from prosa_agent.customer_tools import CustomerToolbox
from prosa_agent.llm import ChatMessage, ToolCall, ToolSpec
from prosa_agent.tools import Toolbox


def _problem(status: int, code: str, detail: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "type": f"https://vintem.dev/problems/{code}",
            "title": code,
            "status": status,
            "detail": detail,
        },
        headers={"content-type": "application/problem+json"},
    )


def payment(
    *,
    status: str = "CAPTURED",
    amount: int = 12_000,
    captured: int | None = None,
    refunded: int = 0,
    method: str = "CARD",
    description: str = "Balaio order 00000000-0000-4000-a000-000000000001 payment 1",
    payment_id: str | None = None,
) -> dict[str, Any]:
    if captured is None:
        captured = amount if status in ("CAPTURED", "PAID", "PARTIALLY_REFUNDED", "REFUNDED") else 0
    return {
        "id": payment_id or str(uuid.uuid4()),
        "method": method,
        "status": status,
        "merchantId": "00000000-0000-4000-8000-000000000001",
        "amountMinor": amount,
        "currency": "BRL",
        "capturedMinor": captured,
        "refundedMinor": refunded,
        "description": description,
        "declineReason": None,
        "card": {"last4": "4242"} if method == "CARD" else None,
        "pix": None,
        "createdAt": "2026-11-30T01:00:00Z",
        "updatedAt": "2026-11-30T01:00:00Z",
    }


class FakeVintem:
    """Enough of the payments API for the agent: get, list, refund with idempotency keys."""

    def __init__(self, api_key: str = "vk_test_fake") -> None:
        self.api_key = api_key
        self.payments: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []  # newest first
        self.refund_requests: list[tuple[str, int, str]] = []
        self.list_requests = 0
        self.unavailable = False
        self.unavailable_after_refund = 0  # refund lands, but the answer is lost (503) this many times
        self._replies: dict[str, httpx.Response] = {}
        self._lock = threading.Lock()

    def add(self, p: dict[str, Any]) -> dict[str, Any]:
        self.payments[p["id"]] = p
        self.order.insert(0, p["id"])
        return p

    @property
    def refunds_applied(self) -> int:
        return len(self._replies)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(lambda request: self.handle(request))

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.unavailable:
            raise httpx.ConnectError("connection refused", request=request)
        if request.headers.get("authorization") != f"Bearer {self.api_key}":
            return _problem(401, "unauthenticated", "missing or unknown API key")
        parts = request.url.path.strip("/").split("/")
        if request.method == "GET" and parts == ["payments"]:
            self.list_requests += 1
            limit = int(request.url.params.get("limit", "20"))
            after = request.url.params.get("startingAfter")
            start = self.order.index(after) + 1 if after else 0
            page = self.order[start : start + limit]
            return httpx.Response(
                200,
                json={"data": [self.payments[i] for i in page], "hasMore": start + limit < len(self.order)},
            )
        if len(parts) >= 2 and parts[0] == "payments":
            found = self.payments.get(parts[1])
            if found is None:
                return _problem(404, "not-found", f"payment {parts[1]} does not exist")
            if request.method == "GET" and len(parts) == 2:
                return httpx.Response(200, json=found)
            if request.method == "POST" and parts[2:] == ["refunds"]:
                return self._refund(found, request)
        return _problem(404, "not-found", request.url.path)

    def _refund(self, p: dict[str, Any], request: httpx.Request) -> httpx.Response:
        key = request.headers.get("idempotency-key")
        if not key:
            return _problem(400, "idempotency-key-required", "Idempotency-Key header is required")
        amount = int(json.loads(request.content)["amountMinor"])
        with self._lock:
            self.refund_requests.append((p["id"], amount, key))
            reply = self._replies.get(key)
            if reply is None:
                if p["status"] not in ("CAPTURED", "PAID", "PARTIALLY_REFUNDED"):
                    return _problem(409, "invalid-state", f"payment is {p['status']} and cannot be refunded")
                available = p["capturedMinor"] - p["refundedMinor"]
                if amount > available:
                    return _problem(422, "amount-exceeds-available", f"{amount} > available {available}")
                p["refundedMinor"] += amount
                p["status"] = "REFUNDED" if p["refundedMinor"] == p["capturedMinor"] else "PARTIALLY_REFUNDED"
                reply = httpx.Response(200, json=dict(p))
                self._replies[key] = reply
            if self.unavailable_after_refund > 0:
                self.unavailable_after_refund -= 1
                return _problem(503, "ledger-unavailable", "ledger is down; retry with the same key")
            return httpx.Response(200, json=json.loads(reply.content))


class FakeBalaio:
    """Orders service and shipping service behind one transport."""

    def __init__(self) -> None:
        self.orders: dict[str, dict[str, Any]] = {}
        self.shipments: dict[str, list[dict[str, Any]]] = {}
        self.tracking: dict[str, dict[str, Any]] = {}
        # Support passes (Balaio ADR 0019): pass -> (buyer name, that buyer's order ids, newest first).
        self.passes: dict[str, tuple[str, list[str]]] = {}
        self.unavailable = False
        self.requests = 0

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(lambda request: self.handle(request))

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        if self.unavailable:
            raise httpx.ConnectError("connection refused", request=request)
        parts = request.url.path.strip("/").split("/")
        if request.url.host == "orders" and parts == ["support", "orders"]:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            if scheme != "Bearer" or token not in self.passes:
                return _problem(401, "unauthenticated", "the support pass is missing, unknown or ended")
            name, ids = self.passes[token]
            return httpx.Response(200, json={"buyerName": name, "orders": [self.orders[i] for i in ids[:5]]})
        if request.url.host == "orders" and len(parts) == 2 and parts[0] == "orders":
            order = self.orders.get(parts[1])
            if order is None:
                return _problem(404, "not-found", f"order {parts[1]} does not exist")
            return httpx.Response(200, json=order)
        if request.url.host == "shipping" and len(parts) == 3 and parts[2] == "shipments":
            return httpx.Response(200, json=self.shipments.get(parts[1], []))
        if request.url.host == "shipping" and len(parts) == 2 and parts[0] == "tracking":
            view = self.tracking.get(parts[1])
            if view is None:
                return _problem(404, "not-found", f"no shipment has tracking code {parts[1]}")
            return httpx.Response(200, json=view)
        return _problem(404, "not-found", request.url.path)


class FakeKnowledge:
    def __init__(self, hits: list[dict[str, Any]] | None = None) -> None:
        self.hits = hits or []
        self.queries: list[dict[str, str]] = []
        self.unavailable = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(lambda request: self.handle(request))

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.unavailable:
            return httpx.Response(
                503,
                json={"title": "Embedding service unavailable", "status": 503, "detail": "Ollama is down"},
                headers={"content-type": "application/problem+json"},
            )
        self.queries.append(dict(request.url.params))
        return httpx.Response(200, json={"query": request.url.params["q"], "hits": self.hits})


Step = ChatMessage | Callable[[list[ChatMessage]], ChatMessage]


class ScriptedModel:
    """Returns pre-written assistant turns in order and records what it was shown."""

    name = "scripted"

    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.seen: list[list[ChatMessage]] = []
        self.tools_seen: list[list[ToolSpec]] = []

    def complete(self, system: str, messages: list[ChatMessage], tools: list[ToolSpec]) -> ChatMessage:
        self.seen.append(list(messages))
        self.tools_seen.append(tools)
        if not self.steps:
            raise AssertionError("the model was called more often than scripted")
        step = self.steps.pop(0)
        return step(messages) if callable(step) else step


def say(text: str) -> ChatMessage:
    return ChatMessage(role="assistant", content=text)


def call(name: str, **arguments: Any) -> ChatMessage:
    return ChatMessage(
        role="assistant",
        content="",
        tool_calls=[ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=name, arguments=arguments)],
    )


class World:
    def __init__(self) -> None:
        self.vintem = FakeVintem()
        self.balaio = FakeBalaio()
        self.knowledge = FakeKnowledge(
            hits=[
                {
                    "source": "vintem",
                    "path": "adr/0007-webhooks.md",
                    "title": "Webhooks",
                    "heading": "Webhooks > Decision",
                    "text": "x" * 3000,
                    "score": 0.03,
                }
            ]
        )
        vintem = VintemClient("http://vintem", self.vintem.api_key, 5, transport=self.vintem.transport())
        self.toolbox = Toolbox(
            vintem=vintem,
            balaio=BalaioClient("http://orders", "http://shipping", 5, transport=self.balaio.transport()),
            knowledge=KnowledgeClient("http://knowledge", 5, transport=self.knowledge.transport()),
            actions=ActionStore(vintem, ttl_s=600),
            refund_limit_minor=50_000,
        )
        self.customer_toolbox = CustomerToolbox(
            balaio=BalaioClient("http://orders", "http://shipping", 5, transport=self.balaio.transport()),
            knowledge=KnowledgeClient("http://knowledge", 5, transport=self.knowledge.transport()),
        )


def add_buyer_order(w: World, order_id: str) -> None:
    """A confirmed order bought by ana.souza@example.com, with one package in transit (code BL9)."""
    w.balaio.orders[order_id] = {
        "id": order_id,
        "status": "CONFIRMED",
        "buyer": {"name": "Ana Souza", "email": "Ana.Souza@example.com"},
        "shippingAddress": {"street": "Rua XV", "number": "10", "city": "Curitiba", "state": "PR"},
        "lines": [
            {
                "title": "Leiteira",
                "quantity": 1,
                "sellerName": "Casa Aroma",
                "unitPriceMinor": 8_000,
                "sku": "L1",
            }
        ],
        "totalMinor": 8_000,
        "currency": "BRL",
        "payment": {
            "id": "00000000-0000-4000-a000-0000000000d1",
            "method": "PIX",
            "status": "PAID",
            "pix": {"copyPaste": "000201...", "expiresAt": "2026-11-30T02:00:00Z"},
        },
        "createdAt": "2026-11-30T01:00:00Z",
    }
    w.balaio.shipments[order_id] = [
        {"trackingCode": "BL9", "sellerName": "Casa Aroma", "status": "IN_TRANSIT"}
    ]
    w.balaio.tracking["BL9"] = {
        "trackingCode": "BL9",
        "status": "IN_TRANSIT",
        "sellerName": "Casa Aroma",
        "destination": {"city": "Curitiba", "state": "PR"},
        "items": [{"title": "Leiteira", "quantity": 1}],
        "timeline": [{"status": s, "at": f"2026-11-30T0{i}:00:00Z"} for i, s in enumerate("ABCDEFG")],
        "currentPosition": {"lat": -25.4, "lng": -49.2, "recordedAt": "2026-11-30T06:00:00Z"},
        "updatedAt": "2026-11-30T06:00:00Z",
    }
