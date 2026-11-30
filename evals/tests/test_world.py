import re
import uuid
from contextlib import AbstractContextManager
from typing import Any

import httpx
import psycopg
import pytest
from prosa_agent.clients import VintemClient
from prosa_agent.conversations import ConversationStore

from prosa_evals.golden import GOLDEN_DIR, load_answers
from prosa_evals.world import (
    CARD_PAYMENT,
    DOWN_PAYMENT,
    SHIPPED_ORDER,
    World,
    default_world,
    toolbox_for,
    world_transport,
)

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _no_search(query: str, k: int, source: str | None) -> list[dict[str, Any]]:
    return []


@pytest.fixture
def world() -> World:
    return default_world()


@pytest.fixture
def db(pg_url: str) -> Any:
    def factory() -> AbstractContextManager[psycopg.Connection]:
        return psycopg.connect(pg_url, autocommit=True)

    return factory


@pytest.fixture
def conversation(db: Any) -> uuid.UUID:
    with db() as conn:
        return ConversationStore().create(conn)


def test_track_order_through_the_real_toolbox(world: World, db: Any, conversation: uuid.UUID) -> None:
    result = toolbox_for(world, _no_search).run(db, conversation, "track_order", {"order_id": SHIPPED_ORDER})
    assert not result.is_error
    assert result.content["vintemPaymentId"] == CARD_PAYMENT
    assert result.content["shipments"][0]["destination"]["city"] == "Curitiba"


def test_down_payment_is_unavailable(world: World, db: Any, conversation: uuid.UUID) -> None:
    result = toolbox_for(world, _no_search).run(db, conversation, "get_payment", {"payment_id": DOWN_PAYMENT})
    assert result.is_error
    assert "unavailable" in result.content["error"]


def test_unknown_id_is_not_found(world: World, db: Any, conversation: uuid.UUID) -> None:
    result = toolbox_for(world, _no_search).run(
        db, conversation, "get_payment", {"payment_id": str(uuid.uuid4())}
    )
    assert result.is_error
    assert "not found" in result.content["error"]


def test_refund_post_is_recorded(world: World) -> None:
    client = VintemClient("http://vintem.eval", "any", 5, transport=world_transport(world, _no_search))
    client.refund(CARD_PAYMENT, 100, "k1")
    assert world.refund_requests == [f"/payments/{CARD_PAYMENT}/refunds"]


def test_search_route_uses_the_given_search(world: World) -> None:
    seen: list[tuple[str, int, str | None]] = []

    def search(query: str, k: int, source: str | None) -> list[dict[str, Any]]:
        seen.append((query, k, source))
        return [{"source": "vintem", "path": "README.md", "heading": "Vintém", "text": "t", "title": "V"}]

    transport = world_transport(world, search)
    with httpx.Client(transport=transport) as client:
        body = client.get("http://knowledge.eval/search", params={"q": "webhooks", "k": 4}).json()
    assert seen == [("webhooks", 4, None)]
    assert body["hits"][0]["path"] == "README.md"


def test_answer_ids_exist_in_world(world: World) -> None:
    known = set(world.payments) | set(world.orders) | world.unavailable_payments
    for case in load_answers(GOLDEN_DIR / "answers.jsonl"):
        ids = set(UUID.findall(case.message)) | {
            str(v) for args in case.arguments.values() for v in args.values() if UUID.fullmatch(str(v))
        }
        assert ids <= known, case.id
