"""Database connection and the SQL migration runner for the `agent` schema.

The knowledge service keeps its own tables and migration list in the same database; the
agent's live in schema `agent` with their own `agent.schema_migrations`, so neither service
needs to know the other's migrations.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from importlib import resources

import psycopg

_MIGRATION_LOCK = "prosa.agent.migrate"

# Hands out a connection for a short unit of work (the API passes `pool.connection`). Nothing
# holds a connection while waiting for the chat model.
ConnectionFactory = Callable[[], AbstractContextManager[psycopg.Connection]]


def connect(url: str) -> psycopg.Connection:
    """Open a connection (autocommit off)."""
    return psycopg.connect(url)


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply pending migrations in name order, in one transaction, and return the applied versions.

    A transaction-scoped advisory lock serialises concurrent callers, so the second one sees the
    first one's work and applies nothing.
    """
    scripts = sorted(
        (entry.name.removesuffix(".sql"), entry.read_text(encoding="utf-8"))
        for entry in resources.files("prosa_agent.migrations").iterdir()
        if entry.name.endswith(".sql")
    )
    applied: list[str] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (_MIGRATION_LOCK,))
        conn.execute("CREATE SCHEMA IF NOT EXISTS agent")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS agent.schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT version FROM agent.schema_migrations")}
        for version, sql in scripts:
            if version in done:
                continue
            conn.execute(sql.encode())
            conn.execute("INSERT INTO agent.schema_migrations (version) VALUES (%s)", (version,))
            applied.append(version)
    return applied
