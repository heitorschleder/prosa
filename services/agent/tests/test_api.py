from collections.abc import Iterator
from typing import Any

import pytest
from fakes import ScriptedModel, World, call, payment, say
from fastapi.testclient import TestClient

from prosa_agent.api import create_app
from prosa_agent.config import Settings
from prosa_agent.llm import ChatMessage, ModelRejected, ModelUnavailable

AUTH = {"Authorization": "Bearer test-operator"}


class Harness:
    def __init__(self, pg_url: str, provider: str = "claude") -> None:
        """Claude by default: the scripted turns below are exact, with no forced documentation search
        (that is on for Ollama only; see test_operator_doc_question_is_grounded_on_ollama)."""
        self.world = World()
        self.model = ScriptedModel()
        settings = Settings(database_url=pg_url, operator_token="test-operator", provider=provider)
        self.app = create_app(settings, model=self.model, toolbox=self.world.toolbox)


@pytest.fixture
def h(pg_url: str, conn: Any) -> Iterator[tuple[Harness, TestClient]]:
    harness = Harness(pg_url)
    with TestClient(harness.app) as client:
        yield harness, client


def new_conversation(client: TestClient) -> str:
    response = client.post("/conversations", headers=AUTH)
    assert response.status_code == 201
    conversation_id: str = response.json()["id"]
    return conversation_id


def test_health_is_open_everything_else_needs_the_operator_token(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    assert client.get("/health").json() == {"status": "ok"}
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "test-operator"}):
        response = client.post("/conversations", headers=headers)
        assert response.status_code == 401
        assert response.headers["content-type"] == "application/problem+json"


def test_propose_confirm_twice_and_the_model_hears_about_it(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    p = harness.world.vintem.add(payment(amount=12_000))
    harness.model.steps += [
        call("propose_refund", payment_id=p["id"], amount_minor=2_500, reason="damaged"),
        say("Proposed. Please confirm."),
    ]
    cid = new_conversation(client)
    turn = client.post(
        f"/conversations/{cid}/messages", json={"text": "refund R$ 25 of " + p["id"]}, headers=AUTH
    )
    assert turn.status_code == 200
    body = turn.json()
    assert body["reply"] == "Proposed. Please confirm."
    assert body["toolCalls"][0]["name"] == "propose_refund"
    action = body["actions"][0]
    assert action["status"] == "PENDING"
    assert action["summary"].startswith("Refund R$ 25,00 of R$ 120,00")

    first = client.post(f"/actions/{action['id']}/confirm", headers=AUTH)
    second = client.post(f"/actions/{action['id']}/confirm", headers=AUTH)
    assert first.status_code == second.status_code == 200
    assert first.json()["status"] == second.json()["status"] == "EXECUTED"
    assert first.json()["payment"]["refundedMinor"] == 2_500
    assert len(harness.world.vintem.refund_requests) == 1

    harness.model.steps.append(say("It went through."))
    client.post(f"/conversations/{cid}/messages", json={"text": "ok?"}, headers=AUTH)
    assert harness.model.seen[-1][-1].content.startswith("[Since your last reply: The operator confirmed")

    view = client.get(f"/conversations/{cid}", headers=AUTH).json()
    assert [m["role"] for m in view["messages"]] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "event",
        "user",
        "assistant",
    ]
    assert view["actions"][0]["status"] == "EXECUTED"


def test_reject_then_confirm_is_a_conflict(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    p = harness.world.vintem.add(payment())
    harness.model.steps += [
        call("propose_refund", payment_id=p["id"], amount_minor=100, reason="r"),
        say("ok"),
    ]
    cid = new_conversation(client)
    action = client.post(f"/conversations/{cid}/messages", json={"text": "refund"}, headers=AUTH).json()[
        "actions"
    ][0]
    assert client.post(f"/actions/{action['id']}/reject", headers=AUTH).json()["status"] == "REJECTED"
    conflict = client.post(f"/actions/{action['id']}/confirm", headers=AUTH)
    assert conflict.status_code == 409
    assert "REJECTED" in conflict.json()["detail"]
    assert conflict.json()["action"]["status"] == "REJECTED"
    assert harness.world.vintem.refund_requests == []


def test_vintem_down_on_confirm_is_503_with_retry_after(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    p = harness.world.vintem.add(payment())
    harness.model.steps += [
        call("propose_refund", payment_id=p["id"], amount_minor=100, reason="r"),
        say("ok"),
    ]
    cid = new_conversation(client)
    action = client.post(f"/conversations/{cid}/messages", json={"text": "refund"}, headers=AUTH).json()[
        "actions"
    ][0]
    harness.world.vintem.unavailable = True
    response = client.post(f"/actions/{action['id']}/confirm", headers=AUTH)
    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
    assert "same key" in response.json()["detail"]
    harness.world.vintem.unavailable = False
    assert client.post(f"/actions/{action['id']}/confirm", headers=AUTH).json()["status"] == "EXECUTED"


def test_model_down_is_503_and_nothing_is_stored(h: tuple[Harness, TestClient]) -> None:
    harness, client = h

    def down(_: list[ChatMessage]) -> ChatMessage:
        raise ModelUnavailable("Ollama at http://ollama is unreachable")

    harness.model.steps.append(down)
    cid = new_conversation(client)
    response = client.post(f"/conversations/{cid}/messages", json={"text": "hi"}, headers=AUTH)
    assert response.status_code == 503
    assert response.json()["title"] == "Chat model unavailable"
    assert client.get(f"/conversations/{cid}", headers=AUTH).json()["messages"] == []


def test_validation_and_not_found(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid = new_conversation(client)
    for text in ("", "   ", "x" * 2001):
        response = client.post(f"/conversations/{cid}/messages", json={"text": text}, headers=AUTH)
        assert response.status_code == 422, text
    missing = "00000000-0000-4000-a000-0000000000ff"
    assert (
        client.post(f"/conversations/{missing}/messages", json={"text": "hi"}, headers=AUTH).status_code
        == 404
    )
    assert client.get(f"/conversations/{missing}", headers=AUTH).status_code == 404
    assert client.post(f"/actions/{missing}/confirm", headers=AUTH).status_code == 404
    assert client.get("/actions/not-a-uuid", headers=AUTH).status_code == 422


def test_model_rejection_is_502(h: tuple[Harness, TestClient]) -> None:
    harness, client = h

    def rejected(_: list[ChatMessage]) -> ChatMessage:
        raise ModelRejected("Claude rejected the request (400): prompt is too long")

    harness.model.steps.append(rejected)
    cid = new_conversation(client)
    response = client.post(f"/conversations/{cid}/messages", json={"text": "hi"}, headers=AUTH)
    assert response.status_code == 502
    assert "start a new one" in response.json()["detail"]


def test_operator_doc_question_is_grounded_on_ollama(pg_url: str, conn: Any) -> None:
    harness = Harness(pg_url, provider="ollama")
    harness.model.steps += [say("From memory."), say("Retried with backoff.")]
    with TestClient(harness.app) as client:
        cid = new_conversation(client)
        response = client.post(
            f"/conversations/{cid}/messages", json={"text": "How are webhooks retried?"}, headers=AUTH
        )
    body = response.json()
    assert [c["name"] for c in body["toolCalls"]] == ["search_docs"]
    assert body["reply"] == "Retried with backoff.\n\nDocuments searched: [vintem/adr/0007-webhooks.md]"
