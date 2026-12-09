import threading
import uuid

import psycopg
import pytest

from prosa_agent.config import Settings
from prosa_agent.db import connect, migrate


def _fresh_database(pg_url: str) -> str:
    name = "m_" + uuid.uuid4().hex[:12]
    with psycopg.connect(pg_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    return pg_url.rsplit("/", 1)[0] + "/" + name


def test_migrate_creates_schema_once(pg_url: str) -> None:
    url = _fresh_database(pg_url)
    with connect(url) as conn:
        assert migrate(conn) == [
            "0001_conversations_and_actions",
            "0002_widget_channel_and_handoff",
            "0003_buyer_pass",
        ]
        assert migrate(conn) == []
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'agent'"
            )
        }
        assert {"conversations", "messages", "actions", "schema_migrations"} <= tables


def test_concurrent_migrate(pg_url: str) -> None:
    url = _fresh_database(pg_url)
    results: list[list[str]] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def run() -> None:
        try:
            with connect(url) as conn:
                barrier.wait()
                results.append(migrate(conn))
        except BaseException as e:  # surfaced by the assertion below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(results, key=len) == [
        [],
        ["0001_conversations_and_actions", "0002_widget_channel_and_handoff", "0003_buyer_pass"],
    ]


def test_one_pending_refund_per_payment(conn: psycopg.Connection) -> None:
    conversation = conn.execute("INSERT INTO agent.conversations DEFAULT VALUES RETURNING id").fetchone()
    assert conversation is not None
    payment = uuid.uuid4()
    insert = (
        "INSERT INTO agent.actions (id, conversation_id, kind, payment_id, amount_minor, currency, summary,"
        " expires_at) VALUES (%s, %s, 'refund', %s, 100, 'BRL', 's', now() + interval '10 minutes')"
    )
    conn.execute(insert, (uuid.uuid4(), conversation[0], payment))
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(insert, (uuid.uuid4(), conversation[0], payment))


def test_settings_require_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        Settings.from_env()


def test_settings_reject_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    monkeypatch.setenv("ASSIST_PROVIDER", "gpt")
    with pytest.raises(RuntimeError, match="ASSIST_PROVIDER"):
        Settings.from_env()


def test_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ASSIST_PROVIDER", "CHAT_MODEL", "REFUND_LIMIT_MINOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/y")
    settings = Settings.from_env()
    assert settings.provider == "ollama"
    assert settings.chat_model == "qwen2.5:7b"
    assert settings.claude_model == "claude-opus-5-5"
    assert settings.refund_limit_minor == 50_000
