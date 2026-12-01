import hashlib
import secrets
import threading
import uuid

import psycopg
import pytest

from prosa_agent import handoffs
from prosa_agent.conversations import ConversationStore
from prosa_agent.db import connect
from prosa_agent.handoffs import HandoffConflict, HandoffNotFound


def make_widget_conversation(conn: psycopg.Connection) -> uuid.UUID:
    token_hash = hashlib.sha256(secrets.token_bytes(16)).digest()
    row = conn.execute(
        "INSERT INTO agent.conversations (channel, visitor_token_hash) VALUES ('widget', %s) RETURNING id",
        (token_hash,),
    ).fetchone()
    assert row is not None
    conn.commit()
    cid: uuid.UUID = row[0]
    return cid


def customer_says(conn: psycopg.Connection, cid: uuid.UUID, text: str) -> None:
    conn.execute(
        "INSERT INTO agent.messages (conversation_id, role, content) VALUES (%s, 'user', %s)", (cid, text)
    )
    conn.commit()


def events(conn: psycopg.Connection, cid: uuid.UUID) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT content FROM agent.messages WHERE conversation_id = %s AND role = 'event' ORDER BY id",
            (cid,),
        )
    ]


def test_request_moves_bot_to_waiting_once(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    first = handoffs.request(conn, cid, "wants a refund", source="customer")
    again = handoffs.request(conn, cid, "again", source="customer")
    conn.commit()
    assert first.status == "waiting" and again.status == "waiting"
    assert first.reason == "wants a refund" and again.reason == "wants a refund"
    assert first.handoff_at is not None
    assert events(conn, cid) == ["The customer asked for a person: wants a refund"]


def test_default_reason_is_not_repeated_in_the_event(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handed = handoffs.request(conn, cid, handoffs.DEFAULT_HANDOFF_REASON, source="customer")
    conn.commit()
    assert handed.reason == handoffs.DEFAULT_HANDOFF_REASON
    assert events(conn, cid) == ["The customer asked for a person"]


def test_request_from_assistant_says_so(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "refund requested", source="assistant")
    conn.commit()
    assert events(conn, cid) == ["The assistant handed the conversation to a person: refund requested"]


def test_parallel_claims_one_winner(pg_url: str, conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    conn.commit()
    barrier = threading.Barrier(8)
    won: list[str] = []
    lost: list[HandoffConflict] = []
    lock = threading.Lock()

    def claim(name: str) -> None:
        with connect(pg_url) as c:
            barrier.wait()
            try:
                with c.transaction():
                    h = handoffs.claim(c, cid, name)
                with lock:
                    won.append(h.assigned_to or "")
            except HandoffConflict as e:
                with lock:
                    lost.append(e)

    threads = [threading.Thread(target=claim, args=(f"op{i}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(won) == 1 and len(lost) == 7
    assert all(e.handoff.assigned_to == won[0] for e in lost)
    assert events(conn, cid).count(f"{won[0]} joined the conversation") == 1
    assert len([e for e in events(conn, cid) if e.endswith("joined the conversation")]) == 1


def test_claim_is_idempotent_for_holder(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    handoffs.claim(conn, cid, "Ana")
    again = handoffs.claim(conn, cid, "Ana")
    conn.commit()
    assert again.status == "assigned" and again.assigned_to == "Ana"
    assert events(conn, cid).count("Ana joined the conversation") == 1


def test_claim_bot_conversation_conflicts(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    with pytest.raises(HandoffConflict) as e:
        handoffs.claim(conn, cid, "Ana")
    assert e.value.handoff.status == "bot"


def test_claim_operator_conversation_is_not_found(conn: psycopg.Connection) -> None:
    cid = ConversationStore().create(conn)
    conn.commit()
    with pytest.raises(HandoffNotFound):
        handoffs.claim(conn, cid, "Ana")
    with pytest.raises(HandoffNotFound):
        handoffs.claim(conn, uuid.uuid4(), "Ana")


def test_reply_requires_holder(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    with pytest.raises(HandoffConflict):
        handoffs.reply(conn, cid, "Ana", "hello")
    handoffs.claim(conn, cid, "Ana")
    with pytest.raises(HandoffConflict):
        handoffs.reply(conn, cid, "Bruno", "hello")
    message_id = handoffs.reply(conn, cid, "Ana", "Hi, I am Ana.")
    conn.commit()
    row = conn.execute(
        "SELECT role, author, content FROM agent.messages WHERE id = %s", (message_id,)
    ).fetchone()
    assert row == ("operator", "Ana", "Hi, I am Ana.")


def test_release_returns_to_queue(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    handoffs.claim(conn, cid, "Ana")
    with pytest.raises(HandoffConflict):
        handoffs.release(conn, cid, "Bruno")
    h = handoffs.release(conn, cid, "Ana")
    conn.commit()
    assert h.status == "waiting" and h.assigned_to is None
    assert handoffs.claim(conn, cid, "Bruno").assigned_to == "Bruno"
    assert "Ana returned the conversation to the queue" in events(conn, cid)


def test_close_then_request_conflicts(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    handoffs.claim(conn, cid, "Ana")
    with pytest.raises(HandoffConflict):
        handoffs.close(conn, cid, "Bruno")
    closed = handoffs.close(conn, cid, "Ana")
    conn.commit()
    assert closed.status == "closed" and closed.closed_at is not None
    with pytest.raises(HandoffConflict):
        handoffs.request(conn, cid, "again", source="customer")
    with pytest.raises(HandoffConflict):
        handoffs.claim(conn, cid, "Ana")
    assert events(conn, cid)[-1] == "Ana closed the conversation"


def test_close_waiting_conversation(conn: psycopg.Connection) -> None:
    cid = make_widget_conversation(conn)
    handoffs.request(conn, cid, "help", source="customer")
    assert handoffs.close(conn, cid, "Ana").status == "closed"


def test_queue_orders_oldest_first_and_counts_waiting_messages(conn: psycopg.Connection) -> None:
    older = make_widget_conversation(conn)
    newer = make_widget_conversation(conn)
    customer_says(conn, newer, "my package is late")
    handoffs.request(conn, newer, "late package", source="assistant")
    conn.commit()
    customer_says(conn, older, "x" * 300)
    conn.execute(
        "UPDATE agent.conversations SET status = 'waiting', handoff_reason = 'r',"
        " handoff_at = now() - interval '5 minutes' WHERE id = %s",
        (older,),
    )
    conn.commit()
    customer_says(conn, newer, "hello?")
    rows = handoffs.queue(conn, "waiting")
    assert [r["id"] for r in rows] == [str(older), str(newer)]
    assert rows[0]["lastCustomerMessage"] == "x" * 160
    assert rows[1]["lastCustomerMessage"] == "hello?"
    assert rows[1]["waitingMessages"] == 2
    assert rows[1]["reason"] == "late package"
    handoffs.claim(conn, newer, "Ana")
    handoffs.reply(conn, newer, "Ana", "On it")
    customer_says(conn, newer, "thanks")
    assigned = handoffs.queue(conn, "assigned")
    assert [(r["assignedTo"], r["waitingMessages"]) for r in assigned] == [("Ana", 1)]
    assert handoffs.queue(conn, "bot") == []
