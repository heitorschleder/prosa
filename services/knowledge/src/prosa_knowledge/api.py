"""HTTP API: search the index and trigger an ingest.

No `from __future__ import annotations` here: FastAPI resolves the dependency annotations at
import time, and the closure-local `Conn` alias is invisible to string annotations.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from prosa_knowledge.config import Settings
from prosa_knowledge.corpus import load_corpus
from prosa_knowledge.db import connect, migrate
from prosa_knowledge.embeddings import Embedder, EmbeddingUnavailable, OllamaEmbedder
from prosa_knowledge.ingest import ingest
from prosa_knowledge.search import search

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
        settings.database_url, min_size=1, max_size=5, configure=_configure, open=False, timeout=5.0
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

    def db() -> Iterator[psycopg.Connection]:
        with pool.connection() as conn:
            yield conn

    Conn = Annotated[psycopg.Connection, Depends(db)]

    @app.exception_handler(Problem)
    async def on_problem(_: Request, exc: Problem) -> JSONResponse:
        return _problem(exc.status, exc.title, exc.detail)

    @app.exception_handler(EmbeddingUnavailable)
    async def on_embedding_unavailable(_: Request, exc: EmbeddingUnavailable) -> JSONResponse:
        return _problem(503, "Embedding service unavailable", str(exc))

    @app.exception_handler(RequestValidationError)
    async def on_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        messages = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return _problem(422, "Invalid request", "; ".join(messages))

    @app.get("/health")
    def health(conn: Conn) -> dict[str, str]:
        conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/search")
    def search_endpoint(
        conn: Conn,
        q: Annotated[str, Query(max_length=MAX_QUERY_CHARS)],
        k: Annotated[int, Query(ge=1, le=MAX_K)] = 5,
        source: str | None = None,
    ) -> dict[str, Any]:
        query = q.strip()
        if not query:
            raise Problem(422, "Invalid request", "q: must not be blank")
        if source is not None:
            known = [row[0] for row in conn.execute("SELECT DISTINCT source FROM documents ORDER BY 1")]
            if source not in known:
                raise Problem(
                    422, "Invalid request", f"source: unknown {source!r}; known: {', '.join(known)}"
                )
        hits = search(conn, active_embedder, query, k=k, source=source)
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
    def ingest_endpoint(conn: Conn) -> dict[str, int]:
        report = ingest(conn, active_embedder, load_corpus(settings.corpus_dir))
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
