import json
import uuid
from contextlib import nullcontext
from typing import Any

import psycopg
import pytest
from fakes import World
from test_handoffs import make_widget_conversation

from prosa_agent.tools import ToolResult

ORDER = "00000000-0000-4000-a000-0000000000c1"
OTHER = "00000000-0000-4000-a000-0000000000c2"
NO_MATCH = (
    "No order with that number and email. Ask the customer to check both; they are in the order confirmation."
)


@pytest.fixture
def world() -> World:
    w = World()
    w.balaio.orders[ORDER] = {
        "id": ORDER,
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
    w.balaio.shipments[ORDER] = [{"trackingCode": "BL9", "sellerName": "Casa Aroma", "status": "IN_TRANSIT"}]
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
    return w


@pytest.fixture
def cid(conn: psycopg.Connection) -> uuid.UUID:
    return make_widget_conversation(conn)


def run(world: World, conn: psycopg.Connection, cid: uuid.UUID, name: str, **args: Any) -> ToolResult:
    return world.customer_toolbox.run(lambda: nullcontext(conn), cid, name, args)


def test_specs_have_no_refund_or_payment_tools(world: World) -> None:
    specs = world.customer_toolbox.specs()
    assert [s.name for s in specs] == ["search_docs", "track_my_order", "handoff_to_human"]
    assert all(s.parameters["additionalProperties"] is False for s in specs)


def test_track_my_order_matches_email_case_insensitively(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    result = run(world, conn, cid, "track_my_order", order_id=ORDER, email="  ana.souza@EXAMPLE.com ")
    assert not result.is_error
    assert result.content["status"] == "CONFIRMED"
    assert result.content["paymentStatus"] == "PAID"
    assert result.content["lines"] == [{"title": "Leiteira", "quantity": 1, "sellerName": "Casa Aroma"}]
    shipment = result.content["shipments"][0]
    assert shipment["status"] == "IN_TRANSIT"
    assert shipment["destination"] == {"city": "Curitiba", "state": "PR"}
    assert [e["status"] for e in shipment["timeline"]] == list("CDEFG")


def test_customer_view_hides_private_fields(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    result = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    dumped = json.dumps(result.content)
    for secret in (
        "Ana Souza",
        "example.com",
        "Rua XV",
        "0000000000d1",
        "000201",
        "-25.4",
        "currentPosition",
    ):
        assert secret not in dumped
    assert "buyer" not in result.content and "shippingAddress" not in result.content


def test_wrong_email_and_unknown_order_give_same_error(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    wrong_email = run(world, conn, cid, "track_my_order", order_id=ORDER, email="someone@example.com")
    unknown = run(world, conn, cid, "track_my_order", order_id=OTHER, email="ana.souza@example.com")
    assert wrong_email.is_error and unknown.is_error
    assert wrong_email.content == unknown.content == {"error": NO_MATCH}


def test_lookups_stop_after_five_failures(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    for _ in range(5):
        assert run(world, conn, cid, "track_my_order", order_id=ORDER, email="x@example.com").is_error
    before = world.balaio.requests
    blocked = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    assert blocked.is_error
    assert "Too many failed lookups" in blocked.content["error"]
    assert world.balaio.requests == before
    row = conn.execute("SELECT failed_lookups FROM agent.conversations WHERE id = %s", (cid,)).fetchone()
    assert row == (5,)


def test_bad_arguments_are_tool_errors(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    assert run(world, conn, cid, "track_my_order", order_id="42", email="a@b.c").is_error
    assert run(world, conn, cid, "track_my_order", order_id=ORDER).is_error
    assert run(world, conn, cid, "propose_refund", payment_id=ORDER, amount_minor=1, reason="x").is_error


def test_handoff_tool_sets_reason(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    result = run(world, conn, cid, "handoff_to_human", reason="wants a refund " + "y" * 400)
    assert not result.is_error
    assert result.content["status"] == "HANDED_OFF"
    assert result.handoff_reason is not None and result.handoff_reason.startswith("wants a refund")
    assert len(result.handoff_reason) == 300


def test_search_docs_is_shared(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    result = run(world, conn, cid, "search_docs", query="how do returns work", product="balaio")
    assert not result.is_error
    assert world.knowledge.queries[-1] == {"q": "how do returns work", "k": "4", "source": "balaio"}


def test_balaio_unavailable_is_tool_error(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    world.balaio.unavailable = True
    result = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    assert result.is_error
    assert "unavailable" in result.content["error"]
    row = conn.execute("SELECT failed_lookups FROM agent.conversations WHERE id = %s", (cid,)).fetchone()
    assert row == (0,)
