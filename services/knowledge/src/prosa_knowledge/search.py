"""Hybrid retrieval: vector similarity and full-text ranks fused by Reciprocal Rank Fusion."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, get_args

import psycopg

from prosa_knowledge.embeddings import Embedder

# RRF constant from Cormack et al. (2009); damps the weight of the very top ranks.
RRF_K = 60

_SQL = """
-- OR of the query's lexemes: chat questions never have every word in one chunk, so an AND
-- query (plainto/websearch) would leave the text side empty; ts_rank_cd still favours chunks
-- that match more terms, closer together. The question is parsed once per config, and each chunk
-- is matched and ranked with the query in its own language: a Portuguese question still reaches
-- English chunks through the English parse (identifiers, shared words), and Portuguese chunks
-- through the Portuguese stemmer.
WITH q AS (
    SELECT nullif(replace(plainto_tsquery('english', %(q)s)::text, ' & ', ' | '), '')::tsquery AS en,
           nullif(replace(plainto_tsquery('portuguese', %(q)s)::text, ' & ', ' | '), '')::tsquery AS pt
),
txt_matches AS (
    SELECT c.id, ts_rank_cd(c.tsv, CASE WHEN c.language = 'portuguese' THEN q.pt ELSE q.en END) AS rank
    FROM chunks c JOIN documents d ON d.id = c.document_id, q
    WHERE %(use_txt)s
      AND ((c.language = 'portuguese' AND c.tsv @@ q.pt) OR (c.language = 'english' AND c.tsv @@ q.en))
      AND (%(source)s::text IS NULL OR d.source = %(source)s)
    ORDER BY rank DESC, c.id
    LIMIT %(n)s
),
vec_candidates AS (
    SELECT c.id, c.embedding <=> %(v)s::vector AS distance
    FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE %(use_vec)s AND (%(source)s::text IS NULL OR d.source = %(source)s)
    ORDER BY c.embedding <=> %(v)s::vector
    LIMIT %(n)s
),
vec AS (
    SELECT id, row_number() OVER (ORDER BY distance, id) AS rank FROM vec_candidates
),
txt AS (
    SELECT id, row_number() OVER (ORDER BY rank DESC, id) AS rank FROM txt_matches
),
fused AS (
    SELECT coalesce(vec.id, txt.id) AS id, vec.rank AS vector_rank, txt.rank AS text_rank,
           coalesce(1.0 / (%(rrf)s + vec.rank), 0) + coalesce(1.0 / (%(rrf)s + txt.rank), 0) AS score
    FROM vec FULL OUTER JOIN txt ON vec.id = txt.id
)
SELECT f.id, d.source, d.path, d.title, c.heading, c.content, f.score::float8, f.vector_rank, f.text_rank
FROM fused f
JOIN chunks c ON c.id = f.id
JOIN documents d ON d.id = c.document_id
ORDER BY f.score DESC, f.id
LIMIT %(k)s
"""


# Hybrid is what the API serves; the single-sided modes exist so the eval suite can measure each side.
Mode = Literal["hybrid", "vector", "text"]


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    source: str
    path: str
    title: str
    heading: str
    text: str
    score: float
    vector_rank: int | None
    text_rank: int | None


def search(
    conn: psycopg.Connection, embedder: Embedder, query: str, *, k: int = 5, source: str | None = None
) -> list[Hit]:
    """Return the `k` chunks with the best fused rank for `query`.

    Each side contributes up to max(4k, 20) candidates; a chunk scores the sum of
    ``1 / (RRF_K + rank)`` over the sides it appears on. Vectors catch paraphrases; full text
    catches exact identifiers (error codes, header names) that embeddings blur; it matches any of
    the query's words, ranked by how many and how close. A query with no
    searchable words (stop-words, punctuation) has an empty text side and is answered by vectors.
    """
    return search_by_vector(conn, query, embedder.embed_query(query), k=k, source=source)


def search_by_vector(
    conn: psycopg.Connection,
    query: str,
    vector: list[float],
    *,
    k: int = 5,
    source: str | None = None,
    mode: Mode = "hybrid",
) -> list[Hit]:
    """`search` with the query already embedded (`vector`); `query` feeds the full-text side.

    `mode` "vector" or "text" ranks by one side only (the other side's rank is None).
    """
    if mode not in get_args(Mode):
        raise ValueError(f"mode must be one of {', '.join(get_args(Mode))}; got {mode!r}")
    with conn.transaction():
        # Keep scanning the HNSW graph when the source filter removes candidates (pgvector >= 0.8).
        conn.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        rows = conn.execute(
            _SQL,
            {
                "q": query,
                "v": vector,
                "source": source,
                "n": max(4 * k, 20),
                "k": k,
                "rrf": RRF_K,
                "use_vec": mode != "text",
                "use_txt": mode != "vector",
            },
        ).fetchall()
    return [Hit(*row) for row in rows]
