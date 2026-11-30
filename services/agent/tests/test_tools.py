import uuid
from contextlib import nullcontext
from typing import Any

import httpx
import psycopg
import pytest
from fakes import World, payment

from prosa_agent.conversations import ConversationStore
from prosa_agent.money import format_brl

ORDER = "00000000-0000-4000-a000-0000000000a1"
ATTEMPT = "00000000-0000-4000-a000-0000000000b1"


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def conversation(conn: psycopg.Connection) -> uuid.UUID:
    cid = ConversationStore().create(conn)
    conn.commit()
    return cid


def run(world: World, conn: psycopg.Connection, cid: uuid.UUID, name: str, **args: Any) -> Any:
    return world.toolbox.run(lambda: nullcontext(conn), cid, name, args)


def test_format_brl() -> None:
    assert format_brl(123_456) == "R$ 1.234,56"
    assert format_brl(5) == "R$ 0,05"
    assert format_brl(12_000) == "R$ 120,00"


def test_specs_are_closed_schemas(world: World) -> None:
    names = [s.name for s in world.toolbox.specs()]
    assert names == ["search_docs", "get_payment", "track_order", "propose_refund"]
    for spec in world.toolbox.specs():
        assert spec.parameters["additionalProperties"] is False


def test_search_docs_trims_passages(world: World, conn: psycopg.Connection, conversation: uuid.UUID) -> None:
    result = run(world, conn, conversation, "search_docs", query="how are webhooks retried", product="vintem")
    assert not result.is_error
    hit = result.content["passages"][0]
    assert hit["path"] == "vintem/adr/0007-webhooks.md"
    assert len(hit["text"]) <= 1200
    assert world.knowledge.queries == [{"q": "how are webhooks retried", "k": "4", "source": "vintem"}]


def test_search_docs_rejects_unknown_product(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    result = run(world, conn, conversation, "search_docs", query="x", product="acme")
    assert result.is_error
    assert "vintem or balaio" in result.content["error"]


def test_get_payment_reports_refundable_amount(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    p = world.vintem.add(payment(status="PARTIALLY_REFUNDED", amount=12_000, refunded=2_000))
    result = run(world, conn, conversation, "get_payment", payment_id=p["id"])
    assert result.content["refundableMinor"] == 10_000
    assert result.content["status"] == "PARTIALLY_REFUNDED"
    declined = world.vintem.add(payment(status="DECLINED"))
    assert (
        run(world, conn, conversation, "get_payment", payment_id=declined["id"]).content["refundableMinor"]
        == 0
    )


@pytest.mark.parametrize("bad", ["42", "../payments", ""])
def test_ids_must_be_uuids(world: World, conn: psycopg.Connection, conversation: uuid.UUID, bad: str) -> None:
    result = run(world, conn, conversation, "get_payment", payment_id=bad)
    assert result.is_error
    assert "UUID" in result.content["error"]
    assert world.vintem.list_requests == 0


def test_unknown_tool_and_missing_argument(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    assert "unknown tool" in run(world, conn, conversation, "delete_everything").content["error"]
    assert "payment_id" in run(world, conn, conversation, "get_payment").content["error"]


def test_downstream_unavailable_is_a_tool_error(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    world.vintem.unavailable = True
    result = run(world, conn, conversation, "get_payment", payment_id=str(uuid.uuid4()))
    assert result.is_error
    assert "Vintém is unavailable" in result.content["error"]
    missing = run(world, conn, conversation, "track_order", order_id=str(uuid.uuid4()))
    assert missing.is_error
    assert "not found" in missing.content["error"]


def _paid_order(world: World) -> dict[str, Any]:
    world.balaio.orders[ORDER] = {
        "id": ORDER,
        "status": "CONFIRMED",
        "buyer": {"name": "Ana", "email": "ana@example.com"},
        "shippingAddress": {"street": "Rua XV", "number": "10", "city": "Curitiba", "state": "PR"},
        "lines": [{"title": "Leiteira", "quantity": 1, "sellerName": "Casa Aroma", "unitPriceMinor": 8_000}],
        "totalMinor": 8_000,
        "currency": "BRL",
        "payment": {"id": ATTEMPT, "method": "CARD", "status": "CAPTURED"},
        "createdAt": "2026-11-30T01:00:00Z",
    }
    world.balaio.shipments[ORDER] = [
        {"trackingCode": "BL7", "sellerName": "Casa Aroma", "status": "PICKED_UP"}
    ]
    world.balaio.tracking["BL7"] = {
        "trackingCode": "BL7",
        "status": "PICKED_UP",
        "sellerName": "Casa Aroma",
        "destination": {"city": "Curitiba", "state": "PR"},
        "items": [{"title": "Leiteira", "quantity": 1}],
        "timeline": [{"status": s, "at": f"2026-11-30T0{i}:00:00Z"} for i, s in enumerate("ABCDEFG")],
        "currentPosition": {"lat": -25.4, "lng": -49.2, "recordedAt": "2026-11-30T06:00:00Z"},
        "updatedAt": "2026-11-30T06:00:00Z",
    }
    for _ in range(150):  # newer payments push the order's one to the second page
        world.vintem.add(payment())
    p = world.vintem.add(payment(description=f"Balaio order {ORDER} payment {ATTEMPT}", amount=8_000))
    world.vintem.order.remove(p["id"])
    world.vintem.order.insert(150, p["id"])
    return p


def test_track_order_joins_order_shipments_and_payment(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    p = _paid_order(world)
    result = run(world, conn, conversation, "track_order", order_id=ORDER)
    assert not result.is_error
    c = result.content
    assert c["status"] == "CONFIRMED"
    assert c["vintemPaymentId"] == p["id"]
    assert c["lines"] == [{"title": "Leiteira", "quantity": 1, "sellerName": "Casa Aroma"}]
    shipment = c["shipments"][0]
    assert shipment["status"] == "PICKED_UP"
    assert shipment["destination"] == {"city": "Curitiba", "state": "PR"}
    assert len(shipment["timeline"]) == 5
    assert shipment["currentPosition"]["lat"] == -25.4
    flat = repr(c)
    assert "ana@example.com" not in flat
    assert "Rua XV" not in flat


def test_track_order_gives_up_after_five_pages(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    _paid_order(world)
    for _ in range(500):
        world.vintem.add(payment())
    result = run(world, conn, conversation, "track_order", order_id=ORDER)
    assert result.content["vintemPaymentId"] is None
    assert world.vintem.list_requests == 5


def test_propose_refund_stores_pending_action_without_refunding(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    p = world.vintem.add(payment(amount=12_000, refunded=2_000, status="PARTIALLY_REFUNDED"))
    result = run(
        world, conn, conversation, "propose_refund", payment_id=p["id"], amount_minor=2_500, reason="late"
    )
    assert not result.is_error
    assert result.content["status"] == "PENDING_CONFIRMATION"
    assert result.action_id is not None
    assert result.content["summary"] == (
        f"Refund R$ 25,00 of R$ 120,00 on card •••• 4242 payment {p['id']} "
        f"({p['description']}). R$ 75,00 stays refundable."
    )
    assert world.vintem.refund_requests == []


@pytest.mark.parametrize(
    ("amount", "message"),
    [
        (0, "positive"),
        (-5, "positive"),
        (25.5, "integer"),
        (True, "integer"),
        (10_001, "R$ 100,00 is refundable"),
        (60_000, "above the assistant's limit of R$ 500,00"),
    ],
)
def test_propose_refund_validation(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID, amount: Any, message: str
) -> None:
    refunded = 90_000 if amount == 10_001 else 0
    p = world.vintem.add(
        payment(amount=100_000, refunded=refunded, status="PARTIALLY_REFUNDED" if refunded else "CAPTURED")
    )
    result = run(
        world, conn, conversation, "propose_refund", payment_id=p["id"], amount_minor=amount, reason="r"
    )
    assert result.is_error
    assert message in result.content["error"]
    assert conn.execute("SELECT count(*) FROM agent.actions").fetchone() == (0,)


@pytest.mark.parametrize("status", ["AUTHORIZED", "DECLINED", "PENDING", "REFUNDED", "VOIDED"])
def test_propose_refund_needs_refundable_status(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID, status: str
) -> None:
    p = world.vintem.add(payment(status=status))
    result = run(
        world, conn, conversation, "propose_refund", payment_id=p["id"], amount_minor=100, reason="r"
    )
    assert result.is_error
    assert status in result.content["error"]


def test_second_proposal_for_same_payment_returns_the_pending_one(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    p = world.vintem.add(payment())
    first = run(world, conn, conversation, "propose_refund", payment_id=p["id"], amount_minor=100, reason="r")
    second = run(
        world, conn, conversation, "propose_refund", payment_id=p["id"], amount_minor=900, reason="r"
    )
    assert second.action_id == first.action_id
    assert "already waiting" in second.content["note"]
    assert second.content["summary"] == first.content["summary"]


def test_schemas_use_only_keywords_strict_tools_accept(world: World) -> None:
    def keys(node: Any) -> set[str]:
        if isinstance(node, dict):
            return set(node) | {k for v in node.values() for k in keys(v)}
        return set()

    for spec in world.toolbox.specs():
        assert not keys(spec.parameters) & {"minimum", "maximum", "exclusiveMinimum", "multipleOf"}, spec.name


def test_malformed_downstream_answer_is_a_tool_error(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    world.knowledge.hits = [{"unexpected": "shape"}]
    result = run(world, conn, conversation, "search_docs", query="webhooks")
    assert result.is_error
    assert "unexpected response" in result.content["error"]


def test_non_json_answer_is_unavailable(
    world: World, conn: psycopg.Connection, conversation: uuid.UUID
) -> None:
    world.balaio.orders[ORDER] = {}
    world.balaio.handle = lambda request: httpx.Response(200, text="<html>proxy error</html>")  # type: ignore[method-assign]
    result = run(world, conn, conversation, "track_order", order_id=ORDER)
    assert result.is_error
    assert "unavailable" in result.content["error"]
