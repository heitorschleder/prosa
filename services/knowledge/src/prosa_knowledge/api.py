"""HTTP API: search the index and trigger an ingest.

Endpoints take pool connections themselves rather than through `Depends`, so the query is
embedded before a connection is checked out and pool or database failures map to 503.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import psycopg
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool, PoolTimeout

from prosa_knowledge.config import Settings
from prosa_knowledge.corpus import load_corpus
from prosa_knowledge.db import connect, migrate
from prosa_knowledge.embeddings import Embedder, EmbeddingUnavailable, OllamaEmbedder
from prosa_knowledge.ingest import ingest
from prosa_knowledge.search import search_by_vector

MAX_K = 20
MAX_QUERY_CHARS = 500


class Problem(Exception):
    def __init__(self, status: int, title: str, detail: str) -> None:
        super().__init__(detail)
        self.status, self.title, self.detail = status, title, detail


def _problem(status: int, title: str, detail: str) -> JSONResponse:
    return JSONResponse(
        {"type": "about:blank", "title": title, "status": status, "detail": detail},
        status_code=status,
        media_type="application/problem+json",
    )


def _configure(conn: psycopg.Connection) -> None:
    register_vector(conn)
    conn.commit()


def create_app(settings: Settings, embedder: Embedder | None = None) -> FastAPI:
    active_embedder: Embedder = embedder or OllamaEmbedder(
        settings.ollama_url, settings.embed_model, settings.embed_timeout_s
    )
    pool = ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=5,
        kwargs={"application_name": "prosa-knowledge"},
        configure=_configure,
        check=ConnectionPool.check_connection,
        open=False,
        timeout=settings.db_pool_timeout_s,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        with connect(settings.database_url) as conn:
            migrate(conn)
        pool.open(wait=True)
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="Prosa knowledge", lifespan=lifespan)
    app.state.pool = pool

    @app.exception_handler(Problem)
    async def on_problem(_: Request, exc: Problem) -> JSONResponse:
        return _problem(exc.status, exc.title, exc.detail)

    @app.exception_handler(EmbeddingUnavailable)
    async def on_embedding_unavailable(_: Request, exc: EmbeddingUnavailable) -> JSONResponse:
        return _problem(503, "Embedding service unavailable", str(exc))

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(psycopg.OperationalError)
    async def on_database_unavailable(_: Request, exc: Exception) -> JSONResponse:
        return _problem(503, "Database unavailable", f"database unavailable: {exc}")

    @app.exception_handler(RequestValidationError)
    async def on_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return _problem(422, "Invalid request", "; ".join(messages))

    @app.get("/health")
    def health() -> dict[str, str]:
        with pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/search")
    def search_endpoint(
        q: Annotated[str, Query(max_length=MAX_QUERY_CHARS)],
        k: Annotated[int, Query(ge=1, le=MAX_K)] = 5,
        source: str | None = None,
    ) -> dict[str, Any]:
        query = q.strip()
        if not query:
            raise Problem(422, "Invalid request", "q: must not be blank")
        # Embed before taking a connection: a slow model must not hold pool connections.
        vector = active_embedder.embed_query(query)
        with pool.connection() as conn:
            if source is not None:
                known = [row[0] for row in conn.execute("SELECT DISTINCT source FROM documents ORDER BY 1")]
                if source not in known:
                    raise Problem(
                        422, "Invalid request", f"source: unknown {source!r}; known: {', '.join(known)}"
                    )
            hits = search_by_vector(conn, query, vector, k=k, source=source)
        return {
            "query": query,
            "hits": [
                {
                    "source": h.source,
                    "path": h.path,
                    "title": h.title,
                    "heading": h.heading,
                    "text": h.text,
                    "score": h.score,
                    "vectorRank": h.vector_rank,
                    "textRank": h.text_rank,
                }
                for h in hits
            ],
        }

    @app.post("/ingest")
    def ingest_endpoint() -> dict[str, int]:
        docs = load_corpus(settings.corpus_dir)
        with pool.connection() as conn:
            report = ingest(conn, active_embedder, docs)
        return {
            "added": report.added,
            "updated": report.updated,
            "unchanged": report.unchanged,
            "removed": report.removed,
            "chunksWritten": report.chunks_written,
        }

    return app


def create_app_from_env() -> FastAPI:
    """Entry point for `uvicorn --factory prosa_knowledge.api:create_app_from_env`."""
    return create_app(Settings.from_env())
