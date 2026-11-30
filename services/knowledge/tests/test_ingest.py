import threading
from collections.abc import Sequence

import psycopg
import pytest
from fakes import HashingEmbedder

from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.db import connect
from prosa_knowledge.embeddings import EmbeddingUnavailable
from prosa_knowledge.ingest import IngestReport, ingest


def _doc(path: str, text: str, source: str = "vintem") -> SourceDocument:
    return SourceDocument(source=source, path=path, title=path.removesuffix(".md"), text=text)


DOCS = [
    _doc("README.md", "# Vintem\n\nPayments sandbox.\n\n## Webhooks\n\nRetried with backoff.\n"),
    _doc("adr/0005-outbox.md", "# Outbox\n\nEvents are written in the same transaction.\n"),
]


def _chunks(conn: psycopg.Connection) -> list[tuple[int, str, str, int]]:
    rows = conn.execute(
        "SELECT c.id, d.source, d.path, c.ordinal FROM chunks c JOIN documents d ON d.id = c.document_id "
        'ORDER BY d.source COLLATE "C", d.path COLLATE "C", c.ordinal'
    ).fetchall()
    conn.commit()
    return rows


def test_first_ingest_adds_everything(conn: psycopg.Connection) -> None:
    report = ingest(conn, HashingEmbedder(), DOCS)
    assert report == IngestReport(added=2, updated=0, unchanged=0, removed=0, chunks_written=3)
    assert [(s, p, o) for _, s, p, o in _chunks(conn)] == [
        ("vintem", "README.md", 0),
        ("vintem", "README.md", 1),
        ("vintem", "adr/0005-outbox.md", 0),
    ]


def test_reingest_unchanged_makes_no_embedding_calls(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), DOCS)
    before = _chunks(conn)
    embedder = HashingEmbedder()
    report = ingest(conn, embedder, DOCS)
    assert embedder.calls == 0
    assert report == IngestReport(added=0, updated=0, unchanged=2, removed=0, chunks_written=0)
    assert _chunks(conn) == before


def test_changed_doc_replaces_chunks(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), DOCS)
    changed = [_doc("README.md", "# Vintem\n\nOnly one section now.\n"), DOCS[1]]
    report = ingest(conn, HashingEmbedder(), changed)
    assert (report.updated, report.unchanged, report.chunks_written) == (1, 1, 1)
    readme = [row for row in _chunks(conn) if row[2] == "README.md"]
    assert len(readme) == 1
    text = conn.execute("SELECT content FROM chunks WHERE id = %s", (readme[0][0],)).fetchone()
    assert text == ("Only one section now.",)


def test_deleted_doc_removed(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), DOCS)
    report = ingest(conn, HashingEmbedder(), DOCS[:1])
    assert report.removed == 1
    assert {p for _, _, p, _ in _chunks(conn)} == {"README.md"}


def test_source_dropped_from_corpus_is_removed(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), [*DOCS, _doc("README.md", "# Balaio\n\nMarket.\n", source="balaio")])
    report = ingest(conn, HashingEmbedder(), DOCS)
    assert report.removed == 1
    assert {s for _, s, _, _ in _chunks(conn)} == {"vintem"}


def test_empty_corpus_is_refused_and_index_kept(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), DOCS)
    with pytest.raises(ValueError, match="corpus is empty"):
        ingest(conn, HashingEmbedder(), [])
    assert len(_chunks(conn)) == 3


def test_model_change_reembeds(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), DOCS)
    report = ingest(conn, HashingEmbedder(model="other"), DOCS)
    assert (report.updated, report.unchanged) == (2, 0)
    models = conn.execute("SELECT DISTINCT embedding_model FROM documents").fetchall()
    assert models == [("other",)]


def test_embedder_failure_keeps_committed_docs(conn: psycopg.Connection) -> None:
    with pytest.raises(EmbeddingUnavailable):
        ingest(conn, HashingEmbedder(fail_from_call=2), DOCS)
    assert {p for _, _, p, _ in _chunks(conn)} == {"README.md"}
    # The advisory lock was released: a later run on the same connection completes.
    assert ingest(conn, HashingEmbedder(), DOCS).added == 1


def test_parallel_ingests_serialize(pg_url: str, conn: psycopg.Connection) -> None:
    many = [_doc(f"adr/{i:04d}.md", f"# ADR {i}\n\nDecision number {i}.\n") for i in range(30)]
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def run() -> None:
        try:
            with connect(pg_url) as own:
                barrier.wait()
                ingest(own, HashingEmbedder(), many)
        except BaseException as e:  # surfaced by the assertion below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(_chunks(conn)) == 30


def test_lock_blocks_a_concurrent_run(pg_url: str, conn: psycopg.Connection) -> None:
    started = threading.Event()
    release = threading.Event()

    class SlowEmbedder(HashingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            started.set()
            release.wait(5)
            return super().embed_documents(texts)

    def first() -> None:
        with connect(pg_url) as own:
            ingest(own, SlowEmbedder(), DOCS[:1])

    thread = threading.Thread(target=first)
    thread.start()
    assert started.wait(5)
    held = conn.execute("SELECT pg_try_advisory_lock(hashtext('prosa.ingest'))").fetchone()
    conn.rollback()
    release.set()
    thread.join()
    assert held == (False,)
