"""Retrieval benchmark: each golden question through vector-only, text-only and hybrid search."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg
from prosa_knowledge.embeddings import Embedder
from prosa_knowledge.search import Mode, search_by_vector

from prosa_evals.golden import RetrievalCase
from prosa_evals.metrics import first_relevant_rank, hit_at, mean, recall_at, reciprocal_rank

MODES: tuple[Mode, ...] = ("vector", "text", "hybrid")
# The agent's search_docs tool reads this many passages, so this is what the model gets to see.
DEFAULT_K = 4


@dataclass(frozen=True)
class Scores:
    hit1: float
    hit_k: float
    recall_k: float
    mrr: float


@dataclass(frozen=True)
class RetrievalReport:
    k: int
    embed_model: str
    cases: int
    by_mode: dict[str, Scores]
    by_tag: dict[str, dict[str, Scores]]
    misses: dict[str, list[str]]  # mode -> ids of cases with no relevant passage in the top k
    ranks: dict[str, dict[str, int | None]]  # case id -> mode -> rank of the first relevant passage
    tag_counts: dict[str, int]


@dataclass(frozen=True)
class _Outcome:
    rank: int | None
    recall: float


def _scores(outcomes: Sequence[_Outcome], k: int) -> Scores:
    return Scores(
        hit1=mean([hit_at(o.rank, 1) for o in outcomes]),
        hit_k=mean([hit_at(o.rank, k) for o in outcomes]),
        recall_k=mean([o.recall for o in outcomes]),
        mrr=mean([reciprocal_rank(o.rank) for o in outcomes]),
    )


def run_retrieval(
    conn: psycopg.Connection, embedder: Embedder, cases: Sequence[RetrievalCase], k: int = DEFAULT_K
) -> RetrievalReport:
    """Embed each question once and search with the same vector in every mode."""
    outcomes: dict[str, dict[str, _Outcome]] = {}
    for case in cases:
        vector = embedder.embed_query(case.query)
        outcomes[case.id] = {}
        for mode in MODES:
            hits = search_by_vector(conn, case.query, vector, k=k, source=case.source, mode=mode)
            paths = [f"{h.source}/{h.path}" for h in hits]
            outcomes[case.id][mode] = _Outcome(
                first_relevant_rank(paths, case.relevant), recall_at(paths, case.relevant, k)
            )
    tags = sorted({tag for case in cases for tag in case.tags})
    return RetrievalReport(
        k=k,
        embed_model=embedder.model,
        cases=len(cases),
        by_mode={m: _scores([outcomes[c.id][m] for c in cases], k) for m in MODES},
        by_tag={
            tag: {m: _scores([outcomes[c.id][m] for c in cases if tag in c.tags], k) for m in MODES}
            for tag in tags
        },
        misses={m: [c.id for c in cases if outcomes[c.id][m].rank is None] for m in MODES},
        ranks={c.id: {m: outcomes[c.id][m].rank for m in MODES} for c in cases},
        tag_counts={tag: sum(tag in c.tags for c in cases) for tag in tags},
    )
