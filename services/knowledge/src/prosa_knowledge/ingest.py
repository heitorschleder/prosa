"""Incremental ingestion: chunk, embed and store documents, skipping the ones that did not change."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from prosa_knowledge.chunking import chunk_markdown
from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.embeddings import Embedder

_INGEST_LOCK = "prosa.ingest"


@dataclass(frozen=True)
class IngestReport:
    added: int
    updated: int
    unchanged: int
    removed: int
    chunks_written: int


def ingest(conn: psycopg.Connection, embedder: Embedder, docs: Sequence[SourceDocument]) -> IngestReport:
    """Bring the index in line with `docs`, the whole corpus.

    Runs under a session-level advisory lock, so concurrent ingests (the compose one-shot and
    `POST /ingest`) take turns and the second sees the first one's work. A document is skipped
    when its content hash and embedding model match what is stored. Embedding happens before
    the document's write transaction opens, and each document commits on its own: if the
    embedding service fails midway, the documents already written stay and the error propagates.
    Stored documents that are no longer in `docs` are deleted, including whole sources dropped from
    the corpus. An empty `docs` is refused (a wrong mount or path must not wipe the index).
    """
    if not docs:
        raise ValueError("corpus is empty: no markdown files found; refusing to delete the whole index")
    conn.rollback()
    conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (_INGEST_LOCK,))
    conn.commit()
    try:
        return _ingest_locked(conn, embedder, docs)
    finally:
        conn.rollback()
        conn.execute("SELECT pg_advisory_unlock(hashtext(%s))", (_INGEST_LOCK,))
        conn.commit()


def _ingest_locked(
    conn: psycopg.Connection, embedder: Embedder, docs: Sequence[SourceDocument]
) -> IngestReport:
    stored = {
        (source, path): (sha, model)
        for source, path, sha, model in conn.execute(
            "SELECT source, path, content_sha256, embedding_model FROM documents"
        )
    }
    conn.commit()

    added = updated = unchanged = chunks_written = 0
    for doc in docs:
        previous = stored.get((doc.source, doc.path))
        if previous == (doc.sha256, embedder.model):
            unchanged += 1
            continue
        chunks = chunk_markdown(doc.text, title=doc.title)
        vectors = embedder.embed_documents([f"{c.heading}\n\n{c.text}" for c in chunks]) if chunks else []
        with conn.transaction():
            row = conn.execute(
                "INSERT INTO documents (source, path, title, content_sha256, embedding_model)"
                " VALUES (%s, %s, %s, %s, %s)"
                " ON CONFLICT (source, path) DO UPDATE SET title = EXCLUDED.title,"
                " content_sha256 = EXCLUDED.content_sha256, embedding_model = EXCLUDED.embedding_model,"
                " ingested_at = now()"
                " RETURNING id",
                (doc.source, doc.path, doc.title, doc.sha256, embedder.model),
            ).fetchone()
            assert row is not None
            document_id = row[0]
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (document_id, ordinal, heading, content, language, embedding)"
                    " VALUES (%s, %s, %s, %s, %s, %s::vector)",
                    [
                        (document_id, c.ordinal, c.heading, c.text, doc.language, v)
                        for c, v in zip(chunks, vectors, strict=True)
                    ],
                )
        chunks_written += len(chunks)
        if previous is None:
            added += 1
        else:
            updated += 1

    keep = {(d.source, d.path) for d in docs}
    gone = [key for key in stored if key not in keep]
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany("DELETE FROM documents WHERE source = %s AND path = %s", gone)
    return IngestReport(
        added=added, updated=updated, unchanged=unchanged, removed=len(gone), chunks_written=chunks_written
    )
