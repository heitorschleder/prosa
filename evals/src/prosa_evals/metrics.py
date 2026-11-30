"""Retrieval metrics over a ranked list of passages, each labelled with its document path.

Relevance is judged per document: a passage is relevant when its document is in the case's
`relevant` set. Ranks are 1-based positions in the passage list.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence


def first_relevant_rank(paths: Sequence[str], relevant: Collection[str]) -> int | None:
    for rank, path in enumerate(paths, start=1):
        if path in relevant:
            return rank
    return None


def hit_at(rank: int | None, k: int) -> float:
    return 1.0 if rank is not None and rank <= k else 0.0


def reciprocal_rank(rank: int | None) -> float:
    return 1.0 / rank if rank is not None else 0.0


def recall_at(paths: Sequence[str], relevant: Collection[str], k: int) -> float:
    """Share of the relevant documents that appear among the first `k` passages."""
    found = set(paths[:k]) & set(relevant)
    return len(found) / len(set(relevant))


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
