import psycopg
import pytest
from fakes import HashingEmbedder

from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.ingest import ingest
from prosa_knowledge.search import search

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
