import psycopg
import pytest
from fakes import HashingEmbedder

from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.ingest import ingest
from prosa_knowledge.search import Hit, search, search_by_vector

DOCS = [
    SourceDocument(
        "vintem",
        "adr/0003-idempotency.md",
        "Idempotent requests",
        "# Idempotent requests\n\nA reused key with a different body answers 409 idempotency-conflict.\n",
    ),
    SourceDocument(
        "vintem",
        "adr/0007-webhooks.md",
        "Webhooks",
        "# Webhooks\n\nDeliveries are retried with exponential backoff and signed with HMAC.\n",
    ),
    SourceDocument(
        "balaio",
        "adr/0005-order-saga.md",
        "Order saga",
        "# Order saga\n\nThe saga reserves stock, takes payment, then confirms or compensates the order.\n",
    ),
    SourceDocument(
        "balaio",
        "README.md",
        "Balaio",
        "# Balaio\n\nA marketplace where sellers list products and buyers pay through the payments API.\n",
    ),
]


@pytest.fixture
def indexed(conn: psycopg.Connection) -> psycopg.Connection:
    ingest(conn, HashingEmbedder(), DOCS)
    return conn


def test_exact_term_found_by_text_side(indexed: psycopg.Connection) -> None:
    hits = search(indexed, HashingEmbedder(), "idempotency-conflict", k=3)
    assert hits[0].path == "adr/0003-idempotency.md"
    assert hits[0].text_rank == 1
    assert hits[0].heading == "Idempotent requests"


def test_vector_side_answers_stopword_query(indexed: psycopg.Connection) -> None:
    hits = search(indexed, HashingEmbedder(), "the", k=3)
    assert len(hits) == 3
    assert all(h.text_rank is None for h in hits)
    assert all(h.vector_rank is not None for h in hits)


def test_punctuation_only_query(indexed: psycopg.Connection) -> None:
    hits = search(indexed, HashingEmbedder(), "???", k=2)
    assert len(hits) == 2


def test_fusion_prefers_chunk_in_both_lists(indexed: psycopg.Connection) -> None:
    hits = search(indexed, HashingEmbedder(), "saga compensates the order", k=4)
    top = hits[0]
    assert top.path == "adr/0005-order-saga.md"
    assert top.vector_rank == 1 and top.text_rank == 1
    assert top.score == pytest.approx(2 / 61)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_source_filter(indexed: psycopg.Connection) -> None:
    hits = search(indexed, HashingEmbedder(), "payments", k=10, source="balaio")
    assert hits
    assert {h.source for h in hits} == {"balaio"}


def test_k_limits_results(indexed: psycopg.Connection) -> None:
    assert len(search(indexed, HashingEmbedder(), "order payment webhook", k=2)) == 2


def test_empty_index_returns_empty(conn: psycopg.Connection) -> None:
    assert search(conn, HashingEmbedder(), "anything", k=5) == []


def test_long_question_still_uses_text_side(indexed: psycopg.Connection) -> None:
    # No chunk contains every word of a chat-style question; the text side must still rank
    # the chunks that share its rarer terms instead of matching nothing.
    question = "what does the idempotency-conflict answer mean for my refund?"
    hits = search(indexed, HashingEmbedder(), question, k=2)
    assert hits[0].path == "adr/0003-idempotency.md"
    assert hits[0].text_rank == 1


def _modes(conn: psycopg.Connection, query: str, mode: str) -> list[Hit]:
    return search_by_vector(conn, query, HashingEmbedder().embed_query(query), k=4, mode=mode)  # type: ignore[arg-type]


def test_vector_mode_ignores_full_text(indexed: psycopg.Connection) -> None:
    hits = _modes(indexed, "idempotency-conflict", "vector")
    assert hits
    assert all(h.text_rank is None and h.vector_rank is not None for h in hits)


def test_text_mode_ignores_vectors(indexed: psycopg.Connection) -> None:
    hits = _modes(indexed, "idempotency-conflict", "text")
    assert [h.path for h in hits] == ["adr/0003-idempotency.md"]
    assert all(h.vector_rank is None for h in hits)
    assert _modes(indexed, "the", "text") == []


def test_hybrid_is_the_default(indexed: psycopg.Connection) -> None:
    query = "how are webhooks retried"
    vector = HashingEmbedder().embed_query(query)
    assert search_by_vector(indexed, query, vector, k=4) == _modes(indexed, query, "hybrid")


def test_unknown_mode_is_refused(indexed: psycopg.Connection) -> None:
    with pytest.raises(ValueError, match="mode"):
        _modes(indexed, "webhooks", "semantic")


PT_DOCS = [
    SourceDocument(
        "vintem",
        "how-it-works.pt-BR.md",
        "Como funciona",
        "# Como funciona\n\nCada estorno parcial grava uma operação e reduz o saldo estornável.\n",
        language="portuguese",
    ),
    SourceDocument(
        "vintem",
        "adr/0007-webhooks.md",
        "Webhooks",
        "# Webhooks\n\nDeliveries are retried with exponential backoff and signed with HMAC.\n",
    ),
]


def test_portuguese_chunk_matches_inflected_query(conn: psycopg.Connection) -> None:
    # "operações gravadas" meets "grava uma operação" only through the Portuguese stemmer
    # (oper, grav); the English one leaves "operaçõ" and "gravada".
    ingest(conn, HashingEmbedder(), PT_DOCS)
    hits = _modes(conn, "operações gravadas", "text")
    assert [h.path for h in hits] == ["how-it-works.pt-BR.md"]


def test_portuguese_query_matches_english_chunk_too(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), PT_DOCS)
    assert [h.path for h in _modes(conn, "o webhook usa HMAC?", "text")] == ["adr/0007-webhooks.md"]
    assert [h.path for h in _modes(conn, "webhook deliveries retried", "text")] == ["adr/0007-webhooks.md"]


def test_chunks_store_language(conn: psycopg.Connection) -> None:
    ingest(conn, HashingEmbedder(), PT_DOCS)
    rows = conn.execute(
        "SELECT d.path, c.language FROM chunks c JOIN documents d ON d.id = c.document_id ORDER BY 1"
    ).fetchall()
    assert rows == [("adr/0007-webhooks.md", "english"), ("how-it-works.pt-BR.md", "portuguese")]
