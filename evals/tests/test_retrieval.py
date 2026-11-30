from collections.abc import Iterator

import psycopg
import pytest
from fakes import HashingEmbedder
from prosa_knowledge.corpus import SourceDocument
from prosa_knowledge.db import connect
from prosa_knowledge.ingest import ingest

from prosa_evals.golden import RetrievalCase
from prosa_evals.retrieval import MODES, run_retrieval

DOCS = [
    SourceDocument(
        "vintem", "adr/0007-webhooks.md", "Webhooks", "# Webhooks\n\nDeliveries are retried with backoff.\n"
    ),
    SourceDocument(
        "vintem", "adr/0003-idempotency.md", "Idempotency", "# Idempotency\n\nA reused key gives 409.\n"
    ),
    SourceDocument("balaio", "adr/0005-order-saga.md", "Saga", "# Saga\n\nThe saga compensates the order.\n"),
]
CASES = [
    RetrievalCase("c1", "webhooks retried", ("vintem/adr/0007-webhooks.md",), ("paraphrase",)),
    # No word in common with any document: full text finds nothing, vectors still rank everything.
    RetrievalCase("c2", "zebra unicorn", ("vintem/adr/0003-idempotency.md",), ("identifier",)),
]


@pytest.fixture
def conn(pg_url: str) -> Iterator[psycopg.Connection]:
    with connect(pg_url) as connection:
        ingest(connection, HashingEmbedder(), DOCS)
        yield connection
        connection.rollback()
        connection.execute("TRUNCATE documents RESTART IDENTITY CASCADE")
        connection.commit()


def test_scores_per_mode(conn: psycopg.Connection) -> None:
    report = run_retrieval(conn, HashingEmbedder(), CASES, k=3)
    assert set(report.by_mode) == set(MODES)
    assert report.ranks["c1"] == {"vector": 1, "text": 1, "hybrid": 1}
    assert report.ranks["c2"]["text"] is None
    assert report.ranks["c2"]["vector"] is not None  # three documents, k = 3: every one is returned
    text = report.by_mode["text"]
    assert (text.hit1, text.hit_k, text.recall_k, text.mrr) == (0.5, 0.5, 0.5, 0.5)
    assert report.misses["text"] == ["c2"]
    assert report.by_tag["paraphrase"]["hybrid"].hit1 == 1.0
    assert report.embed_model == "hashing-test"
    assert report.k == 3
