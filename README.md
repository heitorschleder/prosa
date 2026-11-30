# Prosa

A support assistant for the [Vintém](https://github.com/heitorschleder/vintem) payments platform and the
[Balaio](https://github.com/heitorschleder/balaio) marketplace. Prosa is built in stages. This first part
is the **knowledge service**: it indexes both products' documentation and answers a question with the
passages most likely to contain the answer, along with where each passage came from.

Later stages add an agent that acts on Vintém and Balaio (refund status, order tracking), a chat
widget with handoff to a human, and an eval suite.

## Architecture

```
corpus/vintem/*.md ─┐                                                    ┌─ GET /search?q=…
corpus/balaio/*.md ─┴─ chunk by heading ─ embed (Ollama) ─ Postgres ─────┤
                         (≤1500 chars)    nomic-embed-text  pgvector HNSW │  vector rank ─┐
                                          768-d             + tsvector GIN│  text rank  ──┴─ RRF ─ top k
                                                                          └─ POST /ingest
```

- **Chunking** ([ADR 0003](docs/adr/0003-chunking-and-embeddings.md)): one chunk per heading section,
  split between paragraphs when longer than 1500 characters. Code fences are never split. Each chunk
  carries its heading path (`Vintém > Run locally > Payments walkthrough > Webhooks`), and the path is
  embedded with the text.
- **Incremental ingest:** documents whose content hash and embedding model match the stored ones are
  skipped. Changed documents are replaced, and removed documents are deleted, including a whole source
  dropped from the corpus (an empty corpus is refused rather than wiping the index). Each document commits on
  its own, and an advisory lock makes concurrent ingests take turns.
- **Hybrid retrieval** ([ADR 0004](docs/adr/0004-hybrid-retrieval.md)): HNSW cosine similarity catches
  paraphrases, Postgres full-text search catches exact identifiers (`idempotency-conflict`), and
  Reciprocal Rank Fusion merges the two rankings.
- **Corpus:** a committed snapshot of the READMEs and ADRs of both products. `corpus/manifest.json`
  records the commit each file came from.

Python 3.12, FastAPI, psycopg 3 with explicit SQL, pgvector
([ADR 0002](docs/adr/0002-python-for-the-assist-services.md)).

## Run locally

```bash
docker compose up
```

This starts Postgres with pgvector and Ollama, pulls `nomic-embed-text` (274 MB, first run only), and
indexes the corpus once (`ingest` exits after logging
`added 23, updated 0, unchanged 0, removed 0 (176 chunks written)`). It then serves the API on
<http://127.0.0.1:8610>. No manual database setup is needed; migrations run on start.

Ollama in Docker on a Mac runs on the CPU. To use the host's Ollama (Metal GPU) instead:

```bash
ollama pull nomic-embed-text
OLLAMA_URL=http://host.docker.internal:11434 docker compose up
```

### Search

```bash
curl -s '127.0.0.1:8610/search?q=how+are+webhooks+retried&k=3'
```

```json
{
  "query": "how are webhooks retried",
  "hits": [
    {
      "source": "vintem",
      "path": "adr/0007-webhooks.md",
      "title": "0007 - Webhooks from the event stream, signed and retried",
      "heading": "0007 - Webhooks from the event stream, signed and retried > Decision",
      "text": "…",
      "score": 0.0323,
      "vectorRank": 3,
      "textRank": 1
    },
    …
  ]
}
```

| Parameter | |
|---|---|
| `q` | Question or keywords, 1–500 characters. |
| `k` | Number of passages, 1–20 (default 5). |
| `source` | `vintem` or `balaio` to search one product. |

Invalid input returns `422`; an unreachable embedding model or database returns `503`. Both are
`application/problem+json`.

Results from the snapshot in `corpus/` (top 3 shown as `score source/path › section (vector rank, text rank)`):

| Query | Top hits |
|---|---|
| how are webhooks retried | `0.0323 vintem/adr/0007-webhooks.md › Decision (3, 1)` · `0.0315 vintem/README.md › Run locally › Payments walkthrough › Webhooks (5, 2)` · `0.0315 vintem/adr/0007-webhooks.md › Decision (4, 3)` |
| what happens when I reuse an idempotency key with a different body | `0.0325 vintem/adr/0004-payments-service-and-ledger-operations.md (2, 1)` · `0.0320 vintem/adr/0003-idempotent-journal-entries.md › Decision (3, 2)` · `0.0307 …/0003-idempotent-journal-entries.md › Consequences (1, 10)` |
| can a courier see the buyer address | `0.0320 balaio/adr/0009-shipments-and-live-tracking.md › Decision (3, 2)` · `0.0318 …/0009 › Context and problem (1, 5)` · `0.0318 balaio/adr/0010-courier-app.md (2, 4)` |

These are spot checks, not a benchmark. The eval suite (later stage) will measure retrieval on a
labelled question set.

### Re-index

```bash
curl -s -X POST 127.0.0.1:8610/ingest
# {"added":0,"updated":0,"unchanged":23,"removed":0,"chunksWritten":0}
```

To refresh the corpus from the product repositories (it reads `origin/main` with `git show`, so it
does not matter which branch the checkouts are on):

```bash
scripts/sync-corpus.sh ~/path/to/checkouts   # holds vintem/ and balaio/
curl -s -X POST 127.0.0.1:8610/ingest
```

### CLI

With the compose stack up (Postgres on `127.0.0.1:5610`) and Ollama on the host:

```bash
cd services/knowledge
export DATABASE_URL=postgresql://prosa:prosa@localhost:5610/prosa CORPUS_DIR=../../corpus
uv run prosa-knowledge ingest
uv run prosa-knowledge search "order saga compensation" --source balaio -k 3
```

| Variable | Default |
|---|---|
| `DATABASE_URL` | required |
| `OLLAMA_URL` | `http://localhost:11434` |
| `EMBED_MODEL` | `nomic-embed-text` (must return 768-dimension vectors) |
| `EMBED_TIMEOUT_S` | `30` (compose: 120 for `ingest`, 15 for the API) |
| `DB_POOL_TIMEOUT_S` | `5` |
| `CORPUS_DIR` | `../../corpus` |

## Tests

```bash
cd services/knowledge
uv sync
uv run pytest            # starts pgvector/pgvector:pg16 with Testcontainers
uv run ruff check . && uv run ruff format --check . && uv run mypy src tests
```

The tests use a deterministic hashing embedder, so they need Docker but no model.
`test_real_ollama_ranks_related_text_closer` runs against a local Ollama when `nomic-embed-text` is
pulled, and skips itself otherwise. Covered:

- concurrent migrations and concurrent ingests;
- reruns with no embedding calls;
- changed, removed and re-modelled documents;
- an embedder failure midway;
- stop-word and long chat-style queries;
- every error response.

## Decisions

See [`docs/adr/`](docs/adr/). A walkthrough in Portuguese for interview study is in
[`docs/how-it-works.pt-BR.md`](docs/how-it-works.pt-BR.md).

---

Built with AI under the direction and review of Heitor Schleder.
