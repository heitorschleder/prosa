import pytest

from prosa_evals.metrics import first_relevant_rank, hit_at, mean, recall_at, reciprocal_rank

PASSAGES = ["vintem/README.md", "vintem/adr/0007-webhooks.md", "vintem/README.md", "balaio/README.md"]


def test_rank_is_one_based_over_passages() -> None:
    assert first_relevant_rank(PASSAGES, {"vintem/adr/0007-webhooks.md"}) == 2
    assert first_relevant_rank(PASSAGES, {"vintem/README.md", "balaio/README.md"}) == 1
    assert first_relevant_rank(PASSAGES, {"balaio/adr/0005-order-saga.md"}) is None


def test_hit_and_reciprocal_rank() -> None:
    assert hit_at(2, 1) == 0.0
    assert hit_at(2, 3) == 1.0
    assert hit_at(None, 4) == 0.0
    assert reciprocal_rank(2) == 0.5
    assert reciprocal_rank(None) == 0.0


def test_recall_counts_distinct_relevant_documents_in_the_first_k() -> None:
    relevant = {"vintem/adr/0007-webhooks.md", "balaio/README.md"}
    assert recall_at(PASSAGES, relevant, 2) == 0.5
    assert recall_at(PASSAGES, relevant, 4) == 1.0
    assert recall_at(PASSAGES, {"vintem/README.md"}, 4) == 1.0  # repeated passages count once


def test_mean() -> None:
    assert mean([]) == 0.0
    assert mean([1.0, 0.0, 0.5]) == pytest.approx(0.5)
