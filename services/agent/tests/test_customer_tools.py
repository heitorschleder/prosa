import json
import uuid
from contextlib import nullcontext
from typing import Any

import psycopg
import pytest
from fakes import World, add_buyer_order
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
    add_buyer_order(w, ORDER)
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


def test_shipment_status_is_explained_for_the_model(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    world.balaio.tracking["BL9"]["status"] = "READY_FOR_PICKUP"
    result = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    shipment = result.content["shipments"][0]
    assert shipment["statusMeaning"] == (
        "Packed by the seller and waiting for a courier to collect it. The customer does not pick it up."
    )
    world.balaio.tracking["BL9"]["status"] = "SOMETHING_NEW"
    result = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    assert "statusMeaning" not in result.content["shipments"][0]


PASS = "sp_" + "p" * 43


def sign_in(conn: psycopg.Connection, cid: uuid.UUID, pass_: str | None = PASS) -> None:
    conn.execute("UPDATE agent.conversations SET buyer_pass = %s WHERE id = %s", (pass_, cid))


def failed_lookups(conn: psycopg.Connection, cid: uuid.UUID) -> int:
    row = conn.execute("SELECT failed_lookups FROM agent.conversations WHERE id = %s", (cid,)).fetchone()
    assert row is not None
    return int(row[0])


def test_order_id_and_email_are_optional_in_the_schema(world: World) -> None:
    spec = next(s for s in world.customer_toolbox.specs() if s.name == "track_my_order")
    assert spec.parameters["required"] == []


def test_signed_in_buyer_needs_no_order_id(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    add_buyer_order(world, OTHER)
    world.balaio.orders[OTHER]["createdAt"] = "2026-12-01T10:00:00Z"
    world.balaio.passes[PASS] = ("Ana Souza", [OTHER, ORDER])
    sign_in(conn, cid)

    result = run(world, conn, cid, "track_my_order")

    assert not result.is_error
    assert result.content["signedIn"] is True
    assert result.content["order"]["orderId"] == OTHER
    assert result.content["order"]["shipments"][0]["trackingCode"] == "BL9"
    assert result.content["otherRecentOrders"] == [
        {"orderId": ORDER, "status": "CONFIRMED", "createdAt": "2026-11-30T01:00:00Z", "totalMinor": 8_000}
    ]
    assert "buyer" not in json.dumps(result.content)


def test_signed_in_buyer_with_no_orders(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    world.balaio.passes[PASS] = ("Ana Souza", [])
    sign_in(conn, cid)

    result = run(world, conn, cid, "track_my_order")

    assert not result.is_error
    assert result.content == {"signedIn": True, "orders": [], "note": "This customer has no orders yet."}


def test_no_pass_asks_for_number_and_email_without_counting_a_failure(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    result = run(world, conn, cid, "track_my_order")

    assert result.is_error
    assert "not signed in" in result.content["error"]
    assert "order number" in result.content["error"]
    assert failed_lookups(conn, cid) == 0
    assert world.balaio.requests == 0


def test_expired_pass_falls_back_to_number_and_email(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    sign_in(conn, cid, "sp_" + "x" * 43)  # Balaio no longer knows it

    result = run(world, conn, cid, "track_my_order")

    assert result.is_error
    assert "not signed in" in result.content["error"]
    assert failed_lookups(conn, cid) == 0
    ok = run(world, conn, cid, "track_my_order", order_id=ORDER, email="ana.souza@example.com")
    assert not ok.is_error


def test_order_id_from_the_pass_needs_no_email(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    sign_in(conn, cid)

    result = run(world, conn, cid, "track_my_order", order_id=ORDER)

    assert not result.is_error
    assert result.content["orderId"] == ORDER


def test_other_order_id_still_needs_the_email(world: World, conn: psycopg.Connection, cid: uuid.UUID) -> None:
    add_buyer_order(world, OTHER)
    world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    sign_in(conn, cid)

    without_email = run(world, conn, cid, "track_my_order", order_id=OTHER)
    wrong_email = run(world, conn, cid, "track_my_order", order_id=OTHER, email="x@example.com")

    assert without_email.is_error
    assert "email" in without_email.content["error"]
    assert wrong_email.is_error and wrong_email.content["error"] == NO_MATCH
    assert failed_lookups(conn, cid) == 1


def test_balaio_down_with_a_pass_says_try_again(
    world: World, conn: psycopg.Connection, cid: uuid.UUID
) -> None:
    world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    sign_in(conn, cid)
    world.balaio.unavailable = True

    result = run(world, conn, cid, "track_my_order")

    assert result.is_error
    assert "try again" in result.content["error"]
