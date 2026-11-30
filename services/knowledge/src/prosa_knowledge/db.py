"""Database connection and the SQL migration runner."""

from __future__ import annotations

from importlib import resources

import psycopg
from pgvector.psycopg import register_vector

# Must match the vector(...) column in migrations/0001_documents_and_chunks.sql.
EMBEDDING_DIM = 768

_MIGRATION_LOCK = "prosa.migrate"


def connect(url: str) -> psycopg.Connection:
    """Open a connection with the pgvector adapter registered (autocommit off)."""
    conn = psycopg.connect(url)
    try:
        register_vector(conn)
    except psycopg.ProgrammingError:
        # The extension does not exist before the first migration; migrate() registers it then.
        conn.rollback()
    return conn


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply pending migrations in name order, in one transaction, and return the applied versions.

    A transaction-scoped advisory lock serialises concurrent callers (several containers
    starting at once), so the second caller sees the first one's work and applies nothing.
    """
    scripts = sorted(
        (entry.name.removesuffix(".sql"), entry.read_text(encoding="utf-8"))
        for entry in resources.files("prosa_knowledge.migrations").iterdir()
        if entry.name.endswith(".sql")
    )
    applied: list[str] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (_MIGRATION_LOCK,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        for version, sql in scripts:
            if version in done:
                continue
            conn.execute(sql.encode())
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
            applied.append(version)
    register_vector(conn)
    return applied
