# A1 — Knowledge Ingestion + Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ingest the Pay (vintem) and Market (balaio) docs into Postgres/pgvector with Ollama embeddings and serve hybrid (vector + full-text) retrieval over HTTP and a CLI, as the base of the Assist showcase.

**Architecture:** New monorepo `prosa` (Assist showcase; "prosa" is Brazilian for a friendly chat). One Python service `services/knowledge`: markdown-aware chunker → embedder (Ollama `/api/embed`, `nomic-embed-text`, 768 dims) → Postgres 16 + pgvector, with incremental re-ingest keyed on content hash. Search fuses an HNSW cosine ranking with a `tsvector` ranking by Reciprocal Rank Fusion. The corpus is a committed snapshot of the sibling repos' English docs, refreshed by a script.

**Tech Stack:** Python 3.12, uv, FastAPI, psycopg 3 + `pgvector` adapter, httpx, pytest, testcontainers-python (`pgvector/pgvector:pg16`), ruff, mypy (strict). Docker compose: Postgres, Ollama, one-shot model pull, one-shot ingest, API.

**Spec:** `docs/superpowers/specs/2026-11-29-portfolio-roadmap-design.md` (Vitrine 3 — Assist), backlog item A1.

## Global Constraints

- AI: Ollama local by default; Claude API optional via `ASSIST_PROVIDER=claude` + `ANTHROPIC_API_KEY` (generation only, A2 — Claude has no embeddings endpoint, so embeddings are always Ollama; say so in the ADR).
- Everything runs locally: `docker compose up` brings the showcase up. No cloud, no paid services. Published ports bind to `127.0.0.1`.
- Public text in English; `docs/how-it-works.pt-BR.md` in Portuguese.
- No brand/name/logo of reference companies. README states "Built with AI under the direction and review of Heitor Schleder".
- Repo private, created from `heitorschleder/repo-template`. `CLAUDE.md` (DESIGN-RULES) stays.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Fresh clone → `docker compose up` + README steps work with no manual DB setup (migrations run on start).

## Review Focus

1. Re-running ingest on an unchanged corpus → zero embedding calls, zero row changes; a changed doc replaces its chunks (no duplicates); a deleted doc's chunks go away. (Task 4 tests.)
2. Two ingests at the same time (compose `ingest` + `POST /ingest`) → serialized by a Postgres advisory lock, same final state, no unique violations. (Task 4 parallel test.)
3. Ollama down, slow, or model not pulled → ingest fails with a clear message naming the URL/model and leaves already-committed documents intact (one transaction per document); `/search` returns 503 problem+json, not 500, and does not hang past the timeout. (Tasks 3, 4, 6.)
4. Embedding model changed (different name or dimension) → documents embedded with another model are re-embedded; a dimension that does not match the column fails fast at startup with a message. (Tasks 3, 4.)
5. Query input: blank `q`, `k` outside 1..20, unknown `source`, a query with only stop-words or punctuation (`"???"`, `"the"`) → 422 for invalid input, and an empty full-text side must not crash fusion (vector ranking alone answers). (Tasks 5, 6.)

---

## File structure

```
prosa/
  README.md  LICENSE  CLAUDE.md  .gitignore  .editorconfig  compose.yaml
  .github/workflows/ci.yml
  docs/adr/0001-product-name-and-repo-layout.md
  docs/adr/0002-python-for-the-assist-services.md
  docs/adr/0003-chunking-and-embeddings.md
  docs/adr/0004-hybrid-retrieval.md
  docs/how-it-works.pt-BR.md
  corpus/vintem/... corpus/balaio/...  corpus/manifest.json
  scripts/sync-corpus.sh
  services/knowledge/
    pyproject.toml  uv.lock  .python-version  Dockerfile
    src/prosa_knowledge/
      config.py        Settings from env
      db.py            connect(), migrate()
      migrations/0001_documents_and_chunks.sql
      chunking.py      chunk_markdown()
      embeddings.py    Embedder protocol, OllamaEmbedder, EmbeddingUnavailable
      corpus.py        SourceDocument, load_corpus()
      ingest.py        ingest(), IngestReport
      search.py        search(), Hit
      api.py           create_app()
      cli.py           prosa-knowledge migrate|ingest|search
    tests/
      conftest.py      pgvector container fixture, HashingEmbedder fake
      test_*.py
```

### Task 1: Repo, toolchain, schema and migrations

**Files:** create the repo from the template; `services/knowledge/pyproject.toml`, `.python-version` (3.12), `src/prosa_knowledge/{__init__,config,db}.py`, `migrations/0001_documents_and_chunks.sql`, `tests/conftest.py`, `tests/test_db.py`; `.github/workflows/ci.yml`; ADR 0001, 0002.

**Interfaces — Produces:**
- `Settings` (frozen dataclass) with `Settings.from_env()`: `database_url` (`DATABASE_URL`), `ollama_url` (`OLLAMA_URL`, default `http://localhost:11434`), `embed_model` (`EMBED_MODEL`, default `nomic-embed-text`), `embed_timeout_s` (`EMBED_TIMEOUT_S`, default 30.0), `corpus_dir` (`CORPUS_DIR`, default `../../corpus` resolved from cwd).
- `EMBEDDING_DIM = 768` in `db.py` (must match the migration).
- `connect(url: str) -> psycopg.Connection` (registers the pgvector adapter, autocommit off).
- `migrate(conn) -> list[str]` applies `migrations/*.sql` in name order not yet in `schema_migrations(version text pk, applied_at timestamptz)`, under `pg_advisory_xact_lock(hashtext('prosa.migrate'))`, returns applied versions.
- Test fixtures: `pg_url` (session, `PostgresContainer("pgvector/pgvector:pg16")`), `conn` (function scope; migrated; truncates `documents` cascade after each test).

Schema (0001):
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE documents (
  id bigserial PRIMARY KEY, source text NOT NULL, path text NOT NULL, title text NOT NULL,
  content_sha256 text NOT NULL, embedding_model text NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now(), UNIQUE (source, path));
CREATE TABLE chunks (
  id bigserial PRIMARY KEY,
  document_id bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ordinal int NOT NULL, heading text NOT NULL, content text NOT NULL,
  embedding vector(768) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', heading || ' ' || content)) STORED,
  UNIQUE (document_id, ordinal));
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
```

- [ ] Test `test_migrate_creates_schema_once`: first `migrate` returns `["0001_documents_and_chunks"]`, second returns `[]`; `chunks.embedding` type is `vector(768)`.
- [ ] Test `test_concurrent_migrate`: two threads on two connections call `migrate` against a fresh database → no exception, one applies, one returns `[]`.
- [ ] Run, see fail; implement; run, see pass. `uv run ruff check`, `uv run mypy src` clean.
- [ ] CI: job `knowledge` (`astral-sh/setup-uv`, `uv sync --locked`, ruff, mypy, pytest) in `services/knowledge`. Docker is on the runner for Testcontainers.
- [ ] ADR 0001 (name Prosa, layout `services/`, `apps/` later for the widget, `corpus/`), ADR 0002 (Python: the ecosystem the evals and agent work live in; FastAPI + psycopg with explicit SQL like the Java showcases' JdbcClient; a 40-line migration runner instead of Alembic because there is no ORM).
- [ ] Commit.

### Task 2: Markdown-aware chunker

**Files:** `src/prosa_knowledge/chunking.py`, `tests/test_chunking.py`.

**Interfaces — Produces:** `@dataclass(frozen=True) Chunk(ordinal: int, heading: str, text: str)`; `chunk_markdown(markdown: str, *, title: str, max_chars: int = 1500) -> list[Chunk]`.

Rules: split on ATX headings (`#`..`####`) outside fenced code; `heading` is the path joined by ` > ` starting with `title` (e.g. `"Vintém README > Running locally > Ports"`); a section longer than `max_chars` splits on blank lines into pieces ≤ `max_chars`, never inside a fenced code block (an oversize fence stays whole); sections with no text after stripping are dropped; ordinals are 0..n-1 in document order. The embedded text is built later as `heading + "\n\n" + text`.

- [ ] Tests: `test_heading_path` (nested `#`/`##`/`###` → paths), `test_heading_inside_code_fence_is_not_a_split` (a `# comment` inside ```` ```bash ```` stays in the chunk), `test_long_section_splits_on_paragraphs` (3 × 700-char paragraphs, max 1500 → 2 chunks, same heading, each ≤ 1500), `test_oversize_fence_kept_whole`, `test_empty_sections_dropped`, `test_preamble_before_first_heading` (heading == title).
- [ ] Fail → implement → pass → commit.

### Task 3: Embedder

**Files:** `src/prosa_knowledge/embeddings.py`, `tests/test_embeddings.py`, `tests/conftest.py` (add `HashingEmbedder`).

**Interfaces — Produces:**
- `class EmbeddingUnavailable(Exception)` with a message naming URL and model.
- `class Embedder(Protocol)`: `model: str`; `embed_documents(texts: Sequence[str]) -> list[list[float]]`; `embed_query(text: str) -> list[float]`.
- `OllamaEmbedder(base_url: str, model: str, timeout_s: float, batch_size: int = 32, client: httpx.Client | None = None)`. Posts `{"model", "input": [...]}` to `/api/embed`; prefixes `search_document: ` / `search_query: ` when the model name starts with `nomic-embed` (nomic's task prefixes); raises `EmbeddingUnavailable` on connect error, timeout, non-2xx (404 → "model not pulled: run `ollama pull <model>`"), or a vector whose length ≠ `EMBEDDING_DIM`.
- Test fake `HashingEmbedder(model="hashing-test")`: deterministic, 768-dim, L2-normalised sum of hashed lowercase word buckets; counts calls in `calls: int`.

- [ ] Tests with `httpx.MockTransport`: `test_batches_and_prefixes` (70 texts → 3 requests, inputs start with `search_document: `), `test_query_prefix`, `test_connect_error_is_unavailable`, `test_404_says_pull_model`, `test_wrong_dimension_is_unavailable`, `test_timeout_is_unavailable`.
- [ ] Optional real test `test_real_ollama` marked `@pytest.mark.ollama`, skipped unless `OLLAMA_URL` answers and the model is listed (`addopts = -m "not ollama"` is NOT used; skip by probe so it runs locally when available).
- [ ] Fail → implement → pass → commit.

### Task 4: Corpus loader and incremental ingest

**Files:** `src/prosa_knowledge/corpus.py`, `src/prosa_knowledge/ingest.py`, `tests/test_corpus.py`, `tests/test_ingest.py`.

**Interfaces — Produces:**
- `@dataclass(frozen=True) SourceDocument(source: str, path: str, title: str, text: str)` with property `sha256`. `load_corpus(root: Path) -> list[SourceDocument]`: every `*.md` under `root/<source>/`, sorted; `path` relative to the source dir in POSIX form; `title` = first `# ` heading or the file stem; non-UTF-8 files raise `ValueError` naming the file.
- `@dataclass IngestReport(added: int, updated: int, unchanged: int, removed: int, chunks_written: int)`.
- `ingest(conn, embedder: Embedder, docs: Sequence[SourceDocument]) -> IngestReport`. Holds `pg_advisory_lock(hashtext('prosa.ingest'))` on `conn` for the run (released in `finally`). For each doc: unchanged when `(source, path)` exists with the same `content_sha256` and `embedding_model == embedder.model` → skip without embedding. Otherwise chunk, embed **before** opening the write transaction, then in one transaction upsert the document row and replace its chunks. Afterwards delete documents of the sources present in `docs` whose path is not in `docs` (`removed`); sources absent from `docs` are left alone. `EmbeddingUnavailable` propagates after earlier documents are committed.

- [ ] Tests (`HashingEmbedder`, `tmp_path` corpus): `test_first_ingest_adds_everything`, `test_reingest_unchanged_makes_no_embedding_calls` (calls unchanged, report `unchanged == n`, chunk ids unchanged), `test_changed_doc_replaces_chunks` (no duplicates, `updated == 1`), `test_deleted_doc_removed`, `test_other_source_untouched`, `test_model_change_reembeds` (second embedder with `model="other"` → all `updated`), `test_embedder_failure_keeps_committed_docs` (fake raising on the 2nd doc → 1st doc present, 2nd absent, exception raised), `test_parallel_ingests_serialize` (two threads, two connections, same docs → both finish, final chunk count equals a single run, no exception).
- [ ] `test_load_corpus_titles_and_paths`, `test_load_corpus_rejects_non_utf8`.
- [ ] Fail → implement → pass → commit.

### Task 5: Hybrid search

**Files:** `src/prosa_knowledge/search.py`, `tests/test_search.py`.

**Interfaces — Produces:**
- `@dataclass(frozen=True) Hit(chunk_id: int, source: str, path: str, title: str, heading: str, text: str, score: float, vector_rank: int | None, text_rank: int | None)`.
- `search(conn, embedder: Embedder, query: str, *, k: int = 5, source: str | None = None) -> list[Hit]`.

Algorithm: candidates = top `max(4*k, 20)` by `embedding <=> :qvec` and top `max(4*k, 20)` by `ts_rank_cd(tsv, websearch_to_tsquery('english', :q))` where `tsv @@ query`, both filtered by `source` when given. Score = Σ `1 / (60 + rank)` over the lists a chunk appears in (RRF, k=60, ranks 1-based). Return top `k` by score, ties by chunk id. One SQL statement with two CTEs and a `FULL OUTER JOIN` is fine. If the tsquery is empty (stop-words only), the text side yields no rows and the vector side answers.

- [ ] Tests: `test_exact_term_found_by_text_side` (doc containing the rare token `idempotency-conflict` ranks first for that query; its `text_rank == 1`), `test_vector_side_answers_stopword_query` (`"the"` → k hits, all `text_rank is None`), `test_fusion_prefers_chunk_in_both_lists`, `test_source_filter`, `test_k_limits_results`, `test_empty_index_returns_empty`.
- [ ] Fail → implement → pass → commit.

### Task 6: HTTP API and CLI

**Files:** `src/prosa_knowledge/api.py`, `src/prosa_knowledge/cli.py`, `tests/test_api.py`, `tests/test_cli.py`; `pyproject.toml` script `prosa-knowledge = "prosa_knowledge.cli:main"`.

**Interfaces — Produces:**
- `create_app(settings: Settings, embedder: Embedder | None = None) -> FastAPI` (embedder defaults to `OllamaEmbedder` from settings; one psycopg connection per request via `psycopg_pool.ConnectionPool` opened in lifespan, which also runs `migrate`).
- `GET /health` → `{"status":"ok"}` (DB reachable) else 503.
- `GET /search?q=&k=5&source=` → `{"query", "hits":[{source,path,title,heading,text,score,vectorRank,textRank}]}`. `q` stripped, 1..500 chars; `k` 1..20; `source` must be one of the sources present in `documents` → else 422 problem+json (`application/problem+json`, `type`, `title`, `status`, `detail`). `EmbeddingUnavailable` → 503 problem+json with the message.
- `POST /ingest` → loads `settings.corpus_dir`, runs `ingest`, returns the report as JSON (camelCase keys); `EmbeddingUnavailable` → 503.
- CLI: `migrate`, `ingest [--corpus DIR]` (prints the report; exit 1 with the message on `EmbeddingUnavailable`), `search QUERY [-k N] [--source S]` (prints rank, score, `source/path`, heading).

- [ ] API tests (TestClient + `HashingEmbedder` + container DB): `test_search_returns_hits`, `test_blank_query_422`, `test_k_out_of_range_422`, `test_unknown_source_422`, `test_embedder_down_503_problem` (fake raising `EmbeddingUnavailable`), `test_ingest_endpoint_reports_counts`, `test_health`.
- [ ] CLI tests: `test_cli_ingest_then_search` (env `DATABASE_URL` from container, embedder injected via a module-level factory the test monkeypatches), `test_cli_ingest_exit_1_when_ollama_down`.
- [ ] Fail → implement → pass → commit.

### Task 7: Corpus snapshot, compose, docs

**Files:** `scripts/sync-corpus.sh`, `corpus/**`, `corpus/manifest.json`, `services/knowledge/Dockerfile`, `compose.yaml`, `README.md`, ADR 0003, ADR 0004, `docs/how-it-works.pt-BR.md`, `services/knowledge/tests/test_corpus_snapshot.py`.

- [ ] `sync-corpus.sh [PORTFOLIO_DIR]` (default `..`): for `vintem` and `balaio`, copy `README.md` and `docs/adr/*.md` (skip `0000-template.md`) into `corpus/<repo>/`, and write `manifest.json` `{repo: {commit, files}}` from `git -C <repo> rev-parse HEAD`. Run it against `~/projects/portfolio` on `main`.
- [ ] Test `test_committed_corpus_loads`: `load_corpus(repo/corpus)` returns both sources, ≥ 10 docs each, and chunking every doc yields only chunks ≤ 1500 chars or containing a code fence.
- [ ] Dockerfile: `python:3.12-slim` + uv, `uv sync --locked --no-dev`, non-root user, `CMD uvicorn prosa_knowledge.api:app` (module-level `app = create_app(Settings.from_env())` behind a factory flag `--factory` with `create_app_from_env`).
- [ ] compose: `postgres` (`pgvector/pgvector:pg16`, healthcheck, volume), `ollama` (`ollama/ollama`, volume, healthcheck `ollama list`), `ollama-pull` (one-shot `ollama pull ${EMBED_MODEL:-nomic-embed-text}` against the `ollama` service), `knowledge` (API, `127.0.0.1:${KNOWLEDGE_PORT:-3510}:8000`, depends on postgres healthy), `ingest` (same image, `prosa-knowledge ingest`, depends on `ollama-pull` completed + postgres healthy, corpus mounted read-only). `OLLAMA_URL` overridable to `http://host.docker.internal:11434` to use the host's Ollama (Metal) — document.
- [ ] Manual check: `docker compose up -d`, wait for `ingest` to exit 0, `curl '127.0.0.1:3510/search?q=how+are+webhooks+retried'` returns vintem ADR 0007 in the top 3; `curl '…?q=order+saga+compensation&source=balaio'` returns ADR 0005 in top 3; `docker compose down -v` clean. Record the outputs for the PR.
- [ ] ADR 0003 (heading-path chunks ≤ 1500 chars, heading prefixed into embedded text, nomic-embed-text 768-d with task prefixes, model name stored per document so a model change re-embeds, embeddings always via Ollama even when generation uses Claude), ADR 0004 (hybrid RRF k=60: vectors miss exact identifiers like `idempotency-conflict` and error codes, full text misses paraphrases; HNSW cosine; no reranker yet — A4 evals decide).
- [ ] README (what, why, run, API examples with real output, corpus refresh, tests, AI-built note), `how-it-works.pt-BR.md` (pipeline walkthrough for interview study).
- [ ] Full suite + ruff + mypy green → commit.
