from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from fakes import HashingEmbedder
from fastapi.testclient import TestClient

from prosa_knowledge.api import create_app
from prosa_knowledge.config import Settings


@pytest.fixture
def corpus(tmp_path: Path) -> Path:
    (tmp_path / "vintem").mkdir()
    (tmp_path / "vintem" / "README.md").write_text(
        "# Vintém\n\n## Webhooks\n\nDeliveries are retried with exponential backoff.\n", encoding="utf-8"
    )
    (tmp_path / "balaio").mkdir()
    (tmp_path / "balaio" / "README.md").write_text(
        "# Balaio\n\nOrders go through a saga that reserves stock.\n", encoding="utf-8"
    )
    return tmp_path


def _client(pg_url: str, corpus: Path, embedder: HashingEmbedder) -> TestClient:
    settings = Settings(database_url=pg_url, corpus_dir=corpus)
    return TestClient(create_app(settings, embedder=embedder))


@pytest.fixture
def client(pg_url: str, corpus: Path, conn: psycopg.Connection) -> Iterator[TestClient]:
    with _client(pg_url, corpus, HashingEmbedder()) as c:
        assert c.post("/ingest").status_code == 200
        yield c


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ingest_endpoint_reports_counts(pg_url: str, corpus: Path, conn: psycopg.Connection) -> None:
    with _client(pg_url, corpus, HashingEmbedder()) as c:
        first = c.post("/ingest").json()
        second = c.post("/ingest").json()
    assert first == {"added": 2, "updated": 0, "unchanged": 0, "removed": 0, "chunksWritten": 2}
    assert second["unchanged"] == 2


def test_search_returns_hits(client: TestClient) -> None:
    response = client.get("/search", params={"q": "how are webhooks retried", "k": 1})
    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "how are webhooks retried"
    assert len(body["hits"]) == 1
    hit = body["hits"][0]
    assert hit["source"] == "vintem"
    assert hit["path"] == "README.md"
    assert hit["heading"] == "Vintém > Webhooks"
    assert set(hit) == {"source", "path", "title", "heading", "text", "score", "vectorRank", "textRank"}


def _assert_problem(response: object, status: int, detail_contains: str) -> None:
    from httpx import Response

    assert isinstance(response, Response)
    assert response.status_code == status
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == status
    assert body["title"]
    assert detail_contains in body["detail"]


def test_blank_query_422(client: TestClient) -> None:
    _assert_problem(client.get("/search", params={"q": "   "}), 422, "q")
    _assert_problem(client.get("/search"), 422, "q")


def test_query_too_long_422(client: TestClient) -> None:
    _assert_problem(client.get("/search", params={"q": "x" * 501}), 422, "q")


def test_k_out_of_range_422(client: TestClient) -> None:
    _assert_problem(client.get("/search", params={"q": "saga", "k": 0}), 422, "k")
    _assert_problem(client.get("/search", params={"q": "saga", "k": 21}), 422, "k")


def test_unknown_source_422(client: TestClient) -> None:
    _assert_problem(client.get("/search", params={"q": "saga", "source": "nope"}), 422, "balaio, vintem")


def test_embedder_down_503_problem(pg_url: str, corpus: Path, conn: psycopg.Connection) -> None:
    with _client(pg_url, corpus, HashingEmbedder(fail_from_call=1)) as c:
        _assert_problem(c.get("/search", params={"q": "saga"}), 503, "embedding service down")
        _assert_problem(c.post("/ingest"), 503, "embedding service down")


class _BlockingEmbedder(HashingEmbedder):
    """Runs `during` while a query is being embedded."""

    def __init__(self, during: Callable[[], None]) -> None:
        super().__init__()
        self._during = during

    def embed_query(self, text: str) -> list[float]:
        self._during()
        return super().embed_query(text)


def test_search_holds_no_connection_while_embedding(
    pg_url: str, corpus: Path, conn: psycopg.Connection
) -> None:
    seen: list[dict[str, int]] = []
    settings = Settings(database_url=pg_url, corpus_dir=corpus)
    app = create_app(settings, embedder=_BlockingEmbedder(lambda: seen.append(app.state.pool.get_stats())))
    with TestClient(app) as c:
        assert c.post("/ingest").status_code == 200
        assert c.get("/search", params={"q": "saga", "source": "balaio"}).status_code == 200
    assert seen
    assert seen[0]["pool_available"] == seen[0]["pool_size"]


def test_pool_exhausted_is_503_problem(pg_url: str, corpus: Path, conn: psycopg.Connection) -> None:
    settings = Settings(database_url=pg_url, corpus_dir=corpus, db_pool_timeout_s=0.3)
    app = create_app(settings, embedder=HashingEmbedder())
    with TestClient(app) as c:
        pool = app.state.pool
        held = [pool.getconn() for _ in range(pool.max_size)]
        try:
            _assert_problem(c.get("/health"), 503, "database")
            _assert_problem(c.get("/search", params={"q": "saga"}), 503, "database")
        finally:
            for connection in held:
                pool.putconn(connection)


def test_health_recovers_after_postgres_drops_connections(
    pg_url: str, corpus: Path, conn: psycopg.Connection
) -> None:
    with _client(pg_url, corpus, HashingEmbedder()) as c:
        assert c.get("/health").status_code == 200
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE application_name = 'prosa-knowledge'"
        )
        conn.commit()
        assert c.get("/health").status_code == 200
