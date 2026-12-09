from collections.abc import Iterator
from typing import Any

import pytest
from fakes import ScriptedModel, World, add_buyer_order, call, say
from fastapi.testclient import TestClient

from prosa_agent.api import create_app
from prosa_agent.config import Settings
from prosa_agent.llm import ChatMessage, ModelUnavailable

AUTH = {"Authorization": "Bearer test-operator"}
ORDER = "00000000-0000-4000-a000-0000000000c1"


class Harness:
    def __init__(self, pg_url: str, max_bot_turns: int = 20) -> None:
        self.world = World()
        add_buyer_order(self.world, ORDER)
        self.model = ScriptedModel()
        settings = Settings(
            database_url=pg_url, operator_token="test-operator", widget_max_bot_turns=max_bot_turns
        )
        self.app = create_app(
            settings,
            model=self.model,
            toolbox=self.world.toolbox,
            customer_toolbox=self.world.customer_toolbox,
        )


@pytest.fixture
def h(pg_url: str, conn: Any) -> Iterator[tuple[Harness, TestClient]]:
    harness = Harness(pg_url)
    with TestClient(harness.app) as client:
        yield harness, client


def start(client: TestClient) -> tuple[str, dict[str, str]]:
    response = client.post("/widget/api/conversations")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "bot" and body["messages"] == []
    assert len(body["token"]) >= 40
    return body["id"], {"Authorization": f"Bearer {body['token']}"}


def send(client: TestClient, cid: str, visitor: dict[str, str], text: str) -> Any:
    return client.post(f"/widget/api/conversations/{cid}/messages", json={"text": text}, headers=visitor)


def test_widget_routes_need_no_operator_token_and_chat(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    harness.model.steps += [
        call("track_my_order", order_id=ORDER, email="ana.souza@example.com"),
        say("Your order is in transit."),
    ]
    cid, visitor = start(client)
    response = send(client, cid, visitor, f"Where is {ORDER}? ana.souza@example.com")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "bot"
    assert [(m["author"], m["text"]) for m in body["messages"]] == [
        ("customer", f"Where is {ORDER}? ana.souza@example.com"),
        ("assistant", "Your order is in transit."),
    ]
    assert "toolCalls" not in body


def test_token_of_other_conversation_is_404(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    a, _ = start(client)
    _, visitor_b = start(client)
    response = client.get(f"/widget/api/conversations/{a}", headers=visitor_b)
    assert response.status_code == 404
    assert response.headers["content-type"] == "application/problem+json"
    assert send(client, a, visitor_b, "hi").status_code == 404
    assert (
        client.post(f"/widget/api/conversations/{a}/handoff", json={}, headers=visitor_b).status_code == 404
    )


def test_missing_or_malformed_token_is_404(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = start(client)
    for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": "nonsense"}):
        assert client.get(f"/widget/api/conversations/{cid}", headers=headers).status_code == 404


def test_operator_conversation_not_reachable_from_widget(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    operator_cid = client.post("/conversations", headers=AUTH).json()["id"]
    _, visitor = start(client)
    assert client.get(f"/widget/api/conversations/{operator_cid}", headers=visitor).status_code == 404


def test_widget_conversation_not_reachable_from_copilot_routes(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = start(client)
    assert client.get(f"/conversations/{cid}", headers=AUTH).status_code == 404
    assert client.post(f"/conversations/{cid}/messages", json={"text": "hi"}, headers=AUTH).status_code == 404


def test_after_cursor_returns_only_new(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    harness.model.steps += [say("one"), say("two")]
    cid, visitor = start(client)
    first = send(client, cid, visitor, "1").json()["messages"]
    last_id = first[-1]["id"]
    second = send(client, cid, visitor, "2").json()["messages"]
    assert [m["text"] for m in second] == ["2", "two"]
    polled = client.get(f"/widget/api/conversations/{cid}?after={last_id}", headers=visitor).json()
    assert [m["text"] for m in polled["messages"]] == ["2", "two"]
    assert polled["status"] == "bot" and polled["assignedTo"] is None
    assert client.get(f"/widget/api/conversations/{cid}?after=-1", headers=visitor).status_code == 422


def test_model_down_is_503_and_stores_nothing(h: tuple[Harness, TestClient]) -> None:
    harness, client = h

    def down(_: list[ChatMessage]) -> ChatMessage:
        raise ModelUnavailable("Ollama is not reachable")

    harness.model.steps.append(down)
    cid, visitor = start(client)
    response = send(client, cid, visitor, "hello")
    assert response.status_code == 503
    assert response.json()["code"] == "model-unavailable"
    assert client.get(f"/widget/api/conversations/{cid}", headers=visitor).json()["messages"] == []


def test_turn_limit_is_429(pg_url: str, conn: Any) -> None:
    harness = Harness(pg_url, max_bot_turns=1)
    harness.model.steps.append(say("one"))
    with TestClient(harness.app) as client:
        cid, visitor = start(client)
        assert send(client, cid, visitor, "1").status_code == 200
        response = send(client, cid, visitor, "2")
    assert response.status_code == 429
    assert response.json()["code"] == "bot-turn-limit"
    assert "talk to a person" in response.json()["detail"]


def test_handoff_then_message_is_stored_without_model(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    cid, visitor = start(client)
    handed = client.post(f"/widget/api/conversations/{cid}/handoff", json={}, headers=visitor)
    assert handed.status_code == 200
    assert handed.json()["status"] == "waiting"
    assert handed.json()["messages"][-1]["text"] == "The customer asked for a person"
    response = send(client, cid, visitor, "are you there?")
    assert response.status_code == 200
    assert response.json()["status"] == "waiting"
    assert [m["text"] for m in response.json()["messages"]] == ["are you there?"]
    assert harness.model.seen == []


def test_closed_is_409(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, visitor = start(client)
    client.post(f"/widget/api/conversations/{cid}/handoff", json={"reason": "refund"}, headers=visitor)
    assert client.post(f"/handoffs/{cid}/close", json={"operator": "Ana"}, headers=AUTH).status_code == 200
    response = send(client, cid, visitor, "hello")
    assert response.status_code == 409
    assert response.json()["code"] == "conversation-closed"
    again = client.post(f"/widget/api/conversations/{cid}/handoff", json={}, headers=visitor)
    assert again.status_code == 409 and again.json()["code"] == "conversation-closed"


def test_message_validation(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, visitor = start(client)
    assert send(client, cid, visitor, "   ").status_code == 422
    assert send(client, cid, visitor, "x" * 2001).status_code == 422
    long_reason = client.post(
        f"/widget/api/conversations/{cid}/handoff", json={"reason": "r" * 301}, headers=visitor
    )
    assert long_reason.status_code == 422


PASS = "sp_" + "p" * 43


def stored_pass(conn: Any, cid: str) -> str | None:
    row = conn.execute("SELECT buyer_pass FROM agent.conversations WHERE id = %s", (cid,)).fetchone()
    assert row is not None
    value: str | None = row[0]
    return value


def test_signed_in_buyer_is_answered_without_an_order_id(h: tuple[Harness, TestClient], conn: Any) -> None:
    harness, client = h
    harness.world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
    harness.model.steps += [call("track_my_order"), say("It is on its way.")]
    cid, visitor = start(client)

    response = send(client, cid, visitor | {"X-Balaio-Buyer-Pass": PASS}, "Where is my order?")

    assert response.status_code == 200
    assert response.json()["messages"][-1]["text"] == "It is on its way."
    assert stored_pass(conn, cid) == PASS


def test_message_without_pass_clears_it(h: tuple[Harness, TestClient], conn: Any) -> None:
    harness, client = h
    harness.model.steps += [say("Hi."), say("Hello again.")]
    cid, visitor = start(client)
    send(client, cid, visitor | {"X-Balaio-Buyer-Pass": PASS}, "hi")

    send(client, cid, visitor, "hi again")

    assert stored_pass(conn, cid) is None


def test_malformed_pass_is_ignored(h: tuple[Harness, TestClient], conn: Any) -> None:
    harness, client = h
    harness.model.steps += [say("Hi.")]
    cid, visitor = start(client)

    response = send(client, cid, visitor | {"X-Balaio-Buyer-Pass": "bs_" + "p" * 43}, "hi")

    assert response.status_code == 200
    assert stored_pass(conn, cid) is None


def test_new_conversation_keeps_the_pass(h: tuple[Harness, TestClient], conn: Any) -> None:
    _, client = h
    response = client.post("/widget/api/conversations", headers={"X-Balaio-Buyer-Pass": PASS})

    assert response.status_code == 201
    assert stored_pass(conn, response.json()["id"]) == PASS


def test_forced_lookup_only_with_ollama(pg_url: str, conn: Any) -> None:
    # A made-up tool call without Claude's thinking blocks must not be replayed to Claude (ADR 0011).
    for provider, forced in (("ollama", True), ("claude", False)):
        world = World()
        add_buyer_order(world, ORDER)
        world.balaio.passes[PASS] = ("Ana Souza", [ORDER])
        model = ScriptedModel(say("Send me the order number."), say("It is on its way."))
        settings = Settings(database_url=pg_url, operator_token="test-operator", provider=provider)
        app = create_app(
            settings, model=model, toolbox=world.toolbox, customer_toolbox=world.customer_toolbox
        )
        with TestClient(app) as client:
            cid, visitor = start(client)
            body = send(client, cid, visitor | {"X-Balaio-Buyer-Pass": PASS}, "Where is my order?").json()
        expected = "It is on its way." if forced else "Send me the order number."
        assert body["messages"][-1]["text"] == expected, provider
