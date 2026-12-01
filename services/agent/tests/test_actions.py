import threading
import uuid

import httpx
import psycopg
import pytest
from fakes import FakeVintem, payment

from prosa_agent.actions import Action, ActionClosed, ActionNotFound, ActionStore
from prosa_agent.clients import DownstreamUnavailable, VintemClient
from prosa_agent.conversations import ConversationStore
from prosa_agent.db import connect


@pytest.fixture
def vintem() -> FakeVintem:
    return FakeVintem()


@pytest.fixture
def store(vintem: FakeVintem) -> ActionStore:
    return ActionStore(
        VintemClient("http://vintem", vintem.api_key, 5, transport=vintem.transport()), ttl_s=600
    )


def propose(conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem, amount: int = 2_500) -> Action:
    cid = ConversationStore().create(conn)
    p = vintem.add(payment(amount=12_000))
    action = store.propose(conn, cid, p, amount, "summary")
    conn.commit()
    return action


def events(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT content FROM agent.messages WHERE role = 'event' ORDER BY id")]


def test_confirm_refunds_with_action_key_and_records_event(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    done = store.confirm(conn, action.id)
    assert done.status == "EXECUTED"
    assert done.attempts == 1
    assert done.result is not None and done.result["refundedMinor"] == 2_500
    assert vintem.refund_requests == [(str(action.payment_id), 2_500, f"prosa-action-{action.id}")]
    assert "refunded R$ 25,00" in events(conn)[0]
    assert store.confirm(conn, action.id).status == "EXECUTED"
    assert len(vintem.refund_requests) == 1


def test_parallel_confirms_refund_once(
    pg_url: str, conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    statuses: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(8)

    def confirm() -> None:
        try:
            with connect(pg_url) as own:
                barrier.wait()
                statuses.append(store.confirm(own, action.id).status)
        except BaseException as e:  # surfaced below
            errors.append(e)

    threads = [threading.Thread(target=confirm) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert statuses == ["EXECUTED"] * 8
    assert len(vintem.refund_requests) == 1
    assert len(events(conn)) == 1


def test_unavailable_then_retry_reuses_key_and_does_not_expire(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    vintem.unavailable_after_refund = 1  # the refund lands but the answer is lost
    with pytest.raises(DownstreamUnavailable):
        store.confirm(conn, action.id)
    pending = store.get(conn, action.id)
    assert (pending.status, pending.attempts) == ("PENDING", 1)
    conn.execute(
        "UPDATE agent.actions SET expires_at = now() - interval '1 hour' WHERE id = %s", (action.id,)
    )
    conn.commit()
    done = store.confirm(conn, action.id)
    assert done.status == "EXECUTED"
    assert [r[2] for r in vintem.refund_requests] == [f"prosa-action-{action.id}"] * 2
    assert vintem.refunds_applied == 1


def test_expired_untried_action_is_not_executed(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    conn.execute(
        "UPDATE agent.actions SET expires_at = now() - interval '1 second' WHERE id = %s", (action.id,)
    )
    conn.commit()
    with pytest.raises(ActionClosed) as caught:
        store.confirm(conn, action.id)
    assert caught.value.action.status == "EXPIRED"
    assert vintem.refund_requests == []
    assert "expired" in events(conn)[0]


def test_vintem_refusal_fails_the_action(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem, amount=2_500)
    vintem.payments[str(action.payment_id)]["refundedMinor"] = 11_000  # refunded elsewhere meanwhile
    failed = store.confirm(conn, action.id)
    assert failed.status == "FAILED"
    assert failed.error is not None and "amount-exceeds-available" in failed.error
    assert "refused" in events(conn)[0]
    with pytest.raises(ActionClosed):
        store.confirm(conn, action.id)


def test_reject_closes_and_blocks_confirm(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    assert store.reject(conn, action.id).status == "REJECTED"
    with pytest.raises(ActionClosed):
        store.confirm(conn, action.id)
    assert vintem.refund_requests == []
    assert "rejected" in events(conn)[0]
    # a rejected action frees the payment for a new proposal
    cid = action.conversation_id
    again = store.propose(conn, cid, vintem.payments[str(action.payment_id)], 100, "s")
    assert again.id != action.id


def test_reject_after_execution_is_refused(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem
) -> None:
    action = propose(conn, store, vintem)
    store.confirm(conn, action.id)
    with pytest.raises(ActionClosed):
        store.reject(conn, action.id)


def test_unknown_action(conn: psycopg.Connection, store: ActionStore) -> None:
    with pytest.raises(ActionNotFound):
        store.confirm(conn, uuid.uuid4())


def test_crash_after_refund_keeps_the_attempt_so_the_action_never_expires(
    conn: psycopg.Connection, store: ActionStore, vintem: FakeVintem, monkeypatch: pytest.MonkeyPatch
) -> None:
    action = propose(conn, store, vintem)
    real_refund = store._vintem.refund

    def refund_then_crash(payment_id: str, amount_minor: int, key: str) -> dict[str, object]:
        real_refund(payment_id, amount_minor, key)
        raise RuntimeError("process died before recording the result")

    monkeypatch.setattr(store._vintem, "refund", refund_then_crash)
    with pytest.raises(RuntimeError):
        store.confirm(conn, action.id)
    conn.rollback()
    monkeypatch.undo()
    conn.execute(
        "UPDATE agent.actions SET expires_at = now() - interval '1 hour' WHERE id = %s", (action.id,)
    )
    conn.commit()
    assert store.confirm(conn, action.id).status == "EXECUTED"
    assert vintem.refunds_applied == 1


@pytest.mark.parametrize(
    ("status", "code"),
    [(408, "request-timeout"), (409, "idempotency-in-progress"), (429, "too-many-requests")],
)
def test_in_progress_or_throttled_answer_keeps_the_action_pending(
    conn: psycopg.Connection,
    store: ActionStore,
    vintem: FakeVintem,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    code: str,
) -> None:
    action = propose(conn, store, vintem)
    original = vintem.handle

    def busy(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(
                status,
                json={
                    "type": f"https://vintem.dev/problems/{code}",
                    "status": status,
                    "detail": "the first request with this key is still running",
                },
            )
        return original(request)

    monkeypatch.setattr(vintem, "handle", busy)
    with pytest.raises(DownstreamUnavailable):
        store.confirm(conn, action.id)
    assert store.get(conn, action.id).status == "PENDING"
    assert events(conn) == []
    monkeypatch.undo()
    assert store.confirm(conn, action.id).status == "EXECUTED"
