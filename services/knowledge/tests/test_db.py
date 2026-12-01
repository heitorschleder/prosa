import threading
import uuid
from importlib import resources

import psycopg
from fakes import HashingEmbedder

from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.db import EMBEDDING_DIM, connect, migrate
from prosa_knowledge.ingest import ingest


def _fresh_database(pg_url: str) -> str:
    name = "m_" + uuid.uuid4().hex[:12]
    with psycopg.connect(pg_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    return pg_url.rsplit("/", 1)[0] + "/" + name


def test_migrate_creates_schema_once(pg_url: str) -> None:
    url = _fresh_database(pg_url)
    with connect(url) as conn:
        assert migrate(conn) == ["0001_documents_and_chunks", "0002_chunk_language"]
        assert migrate(conn) == []
        column_type = conn.execute(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        ).fetchone()
        assert column_type == (f"vector({EMBEDDING_DIM})",)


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
    assert sorted(results, key=len) == [[], ["0001_documents_and_chunks", "0002_chunk_language"]]


def test_migration_marks_documents_stale(pg_url: str) -> None:
    # An index built before 0002 holds chunk headings from the old chunker; its documents must be
    # re-chunked on the next ingest even though their content did not change.
    url = _fresh_database(pg_url)
    doc = SourceDocument("vintem", "README.md", "Vintem", "# Vintem\n\nPayments.\n")
    sql = resources.files("prosa_knowledge.migrations").joinpath("0001_documents_and_chunks.sql").read_text()
    with connect(url) as conn:
        conn.execute(sql.encode())
        conn.execute(
            "CREATE TABLE schema_migrations (version text PRIMARY KEY, applied_at timestamptz DEFAULT now())"
        )
        conn.execute("INSERT INTO schema_migrations (version) VALUES ('0001_documents_and_chunks')")
        conn.execute(
            "INSERT INTO documents (source, path, title, content_sha256, embedding_model)"
            " VALUES (%s, %s, %s, %s, %s)",
            (doc.source, doc.path, doc.title, doc.sha256, "hashing-test"),
        )
        conn.commit()

        assert migrate(conn) == ["0002_chunk_language"]
        report = ingest(conn, HashingEmbedder(), [doc])

    assert (report.updated, report.unchanged) == (1, 0)
