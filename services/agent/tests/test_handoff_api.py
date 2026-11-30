from collections.abc import Iterator
from typing import Any

import pytest
from fakes import call, say
from fastapi.testclient import TestClient
from test_widget_api import AUTH, Harness, send, start


@pytest.fixture
def h(pg_url: str, conn: Any) -> Iterator[tuple[Harness, TestClient]]:
    harness = Harness(pg_url)
    with TestClient(harness.app) as client:
        yield harness, client


def waiting_conversation(client: TestClient, reason: str = "wants a refund") -> tuple[str, dict[str, str]]:
    cid, visitor = start(client)
    client.post(f"/widget/api/conversations/{cid}/handoff", json={"reason": reason}, headers=visitor)
    return cid, visitor


def test_queue_claim_reply_close_roundtrip(h: tuple[Harness, TestClient]) -> None:
    harness, client = h
    harness.model.steps += [call("search_docs", query="returns"), say("Returns take 7 days.")]
    cid, visitor = start(client)
    send(client, cid, visitor, "How do returns work?")
    client.post(f"/widget/api/conversations/{cid}/handoff", json={"reason": "item broken"}, headers=visitor)

    queue = client.get("/handoffs", headers=AUTH).json()["data"]
    assert [(q["id"], q["reason"], q["lastCustomerMessage"]) for q in queue] == [
        (cid, "item broken", "How do returns work?")
    ]
    detail = client.get(f"/handoffs/{cid}", headers=AUTH).json()
    assert detail["handoff"]["status"] == "waiting"
    assert [t["name"] for t in detail["toolCalls"]] == ["search_docs"]
    assert detail["toolCalls"][0]["arguments"] == {"query": "returns"}

    claimed = client.post(f"/handoffs/{cid}/claim", json={"operator": " Ana "}, headers=AUTH)
    assert claimed.status_code == 200 and claimed.json()["assignedTo"] == "Ana"
    reply = client.post(
        f"/handoffs/{cid}/messages", json={"operator": "Ana", "text": "Hi, Ana here."}, headers=AUTH
    )
    assert reply.status_code == 200 and isinstance(reply.json()["messageId"], int)
    assert client.get("/handoffs?status=assigned", headers=AUTH).json()["data"][0]["assignedTo"] == "Ana"
    assert client.post(f"/handoffs/{cid}/close", json={"operator": "Ana"}, headers=AUTH).status_code == 200

    seen = client.get(f"/widget/api/conversations/{cid}", headers=visitor).json()
    assert seen["status"] == "closed"
    tail = [(m["author"], m.get("operatorName"), m["text"]) for m in seen["messages"]][-3:]
    assert tail == [
        ("system", None, "Ana joined the conversation"),
        ("operator", "Ana", "Hi, Ana here."),
        ("system", None, "Ana closed the conversation"),
    ]


def test_second_operator_claim_is_409(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = waiting_conversation(client)
    assert client.post(f"/handoffs/{cid}/claim", json={"operator": "Ana"}, headers=AUTH).status_code == 200
    response = client.post(f"/handoffs/{cid}/claim", json={"operator": "Bruno"}, headers=AUTH)
    assert response.status_code == 409
    assert response.json()["detail"] == "Ana has this conversation"
    assert response.json()["handoff"]["assignedTo"] == "Ana"


def test_reply_without_claim_is_409(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = waiting_conversation(client)
    response = client.post(f"/handoffs/{cid}/messages", json={"operator": "Ana", "text": "hi"}, headers=AUTH)
    assert response.status_code == 409


def test_release_puts_it_back(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = waiting_conversation(client)
    client.post(f"/handoffs/{cid}/claim", json={"operator": "Ana"}, headers=AUTH)
    released = client.post(f"/handoffs/{cid}/release", json={"operator": "Ana"}, headers=AUTH)
    assert released.status_code == 200 and released.json()["status"] == "waiting"


def test_unknown_or_operator_conversation_is_404(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    operator_cid = client.post("/conversations", headers=AUTH).json()["id"]
    assert client.get(f"/handoffs/{operator_cid}", headers=AUTH).status_code == 404
    unknown = "00000000-0000-4000-a000-000000000999"
    assert (
        client.post(f"/handoffs/{unknown}/claim", json={"operator": "Ana"}, headers=AUTH).status_code == 404
    )


def test_handoff_routes_need_operator_token(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, visitor = waiting_conversation(client)
    assert client.get("/handoffs").status_code == 401
    assert client.get("/handoffs", headers=visitor).status_code == 401
    assert client.post(f"/handoffs/{cid}/claim", json={"operator": "Ana"}, headers=visitor).status_code == 401


def test_operator_name_and_status_validation(h: tuple[Harness, TestClient]) -> None:
    _, client = h
    cid, _ = waiting_conversation(client)
    for name in ("", "   ", "x" * 61):
        assert client.post(f"/handoffs/{cid}/claim", json={"operator": name}, headers=AUTH).status_code == 422
    assert client.get("/handoffs?status=bot", headers=AUTH).status_code == 422
