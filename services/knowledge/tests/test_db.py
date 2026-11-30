import threading
import uuid

import psycopg

from prosa_knowledge.db import EMBEDDING_DIM, connect, migrate


def _fresh_database(pg_url: str) -> str:
    name = "m_" + uuid.uuid4().hex[:12]
    with psycopg.connect(pg_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    return pg_url.rsplit("/", 1)[0] + "/" + name


def test_migrate_creates_schema_once(pg_url: str) -> None:
    url = _fresh_database(pg_url)
    with connect(url) as conn:
        assert migrate(conn) == ["0001_documents_and_chunks"]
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
    assert sorted(results, key=len) == [[], ["0001_documents_and_chunks"]]
