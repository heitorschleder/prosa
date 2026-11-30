# 0004 - Hybrid retrieval with Reciprocal Rank Fusion

- Status: proposed
- Date: 2026-11-29

## Context and problem

Support questions mix paraphrase ("how do I give the buyer their money back?") with exact identifiers
(`idempotency-conflict`, `Idempotency-Key`, `PARTIALLY_REFUNDED`). Embeddings handle the first and blur
the second; full-text search does the opposite.

## Considered options

- Vector search only.
- Full-text search only.
- Both, merged by a weighted sum of normalised scores.
- Both, merged by rank (Reciprocal Rank Fusion).
- Either of these plus a cross-encoder reranker.

## Decision

Both sides run in one SQL statement over Postgres:

- **Vectors:** cosine distance on an HNSW index (`vector_cosine_ops`), with
  `hnsw.iterative_scan = relaxed_order` so a `source` filter does not starve the result.
- **Full text:** a stored `tsvector` (English config, heading + text) on a GIN index, ranked with
  `ts_rank_cd`. The query is the **OR** of its lexemes: a chat question never has every word in one
  chunk, so an AND query (`plainto_tsquery`, `websearch_to_tsquery`) matched nothing for real questions.
  `ts_rank_cd` still ranks chunks that match more terms, closer together, first.
- **Fusion:** each side contributes its top `max(4k, 20)`, and a chunk scores `Σ 1 / (60 + rank)`
  over the sides it appears on. RRF needs no score normalisation, since cosine distance and `ts_rank_cd`
  are not on comparable scales.
- A query with no searchable words (stop words, punctuation) has an empty text side, and vectors answer
  it alone.

No reranker yet. The eval suite (later item) will measure whether one is worth the latency.

## Consequences

- Each hit reports `vectorRank` and `textRank`, so you can see why a chunk ranked where it did.
- Everything stays in the Postgres the services already run; no separate search engine.
- `k = 60` is the value from the original RRF paper, not a tuned one.
