# A7 — Prosa corpus: OpenAPI, SDK README, Portuguese guides — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prosa's knowledge index covers Vintém's OpenAPI document, the `vintem-sdk` README and the three
Portuguese study guides. Portuguese documents get their own full-text config. Retrieval evals are re-run and
the README reports before and after.

**Architecture:** The corpus stays a verbatim snapshot of upstream files, now including `.json`. The loader
renders an OpenAPI document to markdown when it reads it: a section per tag, operation and schema. That way
the chunker, the embeddings and the citations (`vintem/openapi/payments.json`) all work unchanged. A
document's language comes from its file name (`*.pt-BR.md` → `portuguese`). Chunks store it, and the
generated `tsvector` uses the matching config. The text side of search runs the query through both configs
and matches each chunk with the query in its own language.

**Tech Stack:** Python 3.12, psycopg 3, Postgres 16 + pgvector, pytest + Testcontainers, uv, ruff, mypy.

**Spec:** backlog item A7 in `docs/superpowers/plans/2026-11-29-roadmap-backlog.md`: "grow the corpus with
the OpenAPI document (P8), the SDK READMEs and the Portuguese `how-it-works.pt-BR.md` guides (second
text-search config for Portuguese); re-run retrieval evals and report."

## Global Constraints

- Public text (README, ADRs, code, commits) in English; `docs/how-it-works.pt-BR.md` in Portuguese.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Full suites green in `services/knowledge`, `services/agent`, `evals`: `uv run pytest`, `ruff check`,
  `ruff format --check`, `mypy src tests`.
- The agent's `search_docs` product filter stays `vintem | balaio`, so the SDK docs live under source
  `vintem` (`vintem/sdk/...`).

## Review Focus

1. A Portuguese question must still reach English documents through the text side, and an English
   question must still reach English chunks. Test: `test_portuguese_query_matches_english_chunk_too`
   (Task 3).
2. A `.json` file in a source directory that is not an OpenAPI document (or is not valid JSON) fails
   the load naming the file. It must not be skipped silently. Test: `test_load_corpus_rejects_non_openapi_json`
   (Task 1).
3. An index built before this change must be rebuilt: unchanged hashes would otherwise keep old chunk
   headings. Migration 0002 clears the stored hashes. Test: `test_migration_marks_documents_stale` (Task 3).
4. A schema `$ref` cycle, or a `$ref` to a missing schema, must not recurse forever or crash. The
   renderer names the schema and does not expand it. Test: `test_ref_is_named_not_expanded` (Task 2).
5. Several level-1 headings in one guide (vintem's has six parts) must keep each part in the heading
   path. Test: `test_later_level1_headings_start_a_new_part` (Task 2).

---

### Task 1: Corpus loads OpenAPI JSON and tags language

**Files:** Modify `services/knowledge/src/prosa_knowledge/corpus.py`; Create
`services/knowledge/src/prosa_knowledge/openapi.py`; Test `services/knowledge/tests/test_corpus.py`,
`services/knowledge/tests/test_openapi.py`.

**Interfaces:**
- Produces: `SourceDocument(source, path, title, text, language: Language = "english")`,
  `Language = Literal["english", "portuguese"]`; `render_openapi(spec: dict[str, Any]) -> str` (markdown
  starting `# <info.title>`).

- [ ] Tests: `test_load_corpus_renders_openapi_json` asserts path `openapi/payments.json`, title from
  `info.title`, text contains `### POST /payments/{id}/refunds`. `test_portuguese_guide_language`
  asserts `how-it-works.pt-BR.md` → `portuguese`, `README.md` → `english`.
  `test_load_corpus_rejects_non_openapi_json`: `{}` and `not json` both raise `ValueError` matching the path.
- [ ] `render_openapi`: `# title`, info description; `## Authentication` (security schemes); per tag,
  `## <Tag>` + tag description, then per operation `### METHOD /path` with summary, auth, parameters
  (`name` (in, required), type), request body schema fields, response codes with schema name and
  headers. Then `## Schemas` with `### <Name>`: one line per property, type and enum values. `$ref`s are
  shown by name (`PaymentResponse`), never expanded. Operations with no tag go under `## Other`.
- [ ] Run the tests and see them pass; commit.

### Task 2: Chunker keeps later level-1 headings

**Files:** Modify `services/knowledge/src/prosa_knowledge/chunking.py`; Test `tests/test_chunking.py`.

- [ ] Test `test_later_level1_headings_start_a_new_part`: `"# Guide\n\nintro\n# Payments\n## States\n\nx"` →
  headings `["Guide", "Guide > Payments", "Guide > Payments > States"]`; the first H1 still only sets
  the title. Run it and watch it fail.
- [ ] Implement: the first H1 is the title. A later H1 sets a part prefix `[text]`, and level `n ≥ 2`
  headings go below the prefix. Run the tests and see them pass; commit.

### Task 3: Language-aware full text

**Files:** Create `services/knowledge/src/prosa_knowledge/migrations/0002_chunk_language.sql`; Modify
`ingest.py`, `search.py`; Test `tests/test_ingest.py`, `tests/test_search.py`, `tests/test_db.py`.

- [ ] Migration: `chunks.language text NOT NULL DEFAULT 'english' CHECK (language IN ('english','portuguese'))`.
  Drop and re-add `tsv` as `CASE WHEN language = 'portuguese' THEN to_tsvector('portuguese', …) ELSE
  to_tsvector('english', …) END`, then recreate `chunks_tsv_gin`. `UPDATE documents SET content_sha256 = ''`
  (headings changed in Task 2).
- [ ] Tests: `test_portuguese_chunk_matches_inflected_query` ("estornos" finds a pt chunk saying
  "estorno", text side). `test_portuguese_query_matches_english_chunk_too`. `test_chunks_store_language`.
  `test_migration_marks_documents_stale`. Run them and watch them fail.
- [ ] Ingest writes `language`. The search `q` CTE builds `en` and `pt` OR-queries; `txt` matches and
  ranks each chunk with the query in its language. Run the tests and see them pass; commit.

### Task 4: Sync script and refreshed corpus

**Files:** Modify `scripts/sync-corpus.sh`, `corpus/**`, `services/knowledge/tests/test_corpus_snapshot.py`,
`evals/src/prosa_evals/answers.py` (real-document set from `load_corpus`, not `*.md`).

- [ ] Manifest shape: one entry per upstream repo, `{"commit", "target", "files"}`. `target` is the corpus
  directory the files land in (`vintem`, `balaio`, `vintem/sdk`). Copy `docs/openapi/payments.json` →
  `vintem/openapi/payments.json`, `docs/how-it-works.pt-BR.md` → `<target>/how-it-works.pt-BR.md`,
  vintem-sdk `README.md` → `vintem/sdk/README.md`.
- [ ] Snapshot test: the union of `target/file` over the manifest equals every `.md` and `.json` file
  under the source directories. Every chunk stays within bounds. The corpus has `portuguese` documents
  and an OpenAPI document.
- [ ] Run the script against `origin/main` of the three repos, run all suites, commit.

### Task 5: Golden questions, eval run, docs

**Files:** `evals/golden/retrieval.jsonl`, `evals/src/prosa_evals/golden.py` (tags `api`, `sdk`, `guide`),
`evals/results/`, `README.md`, `docs/adr/0012-corpus-openapi-and-portuguese.md`,
`docs/how-it-works.pt-BR.md`.

- [ ] Relabel existing questions where a new document also answers them (a Portuguese guide section
  that covers the topic). Labels only change after reading the section.
- [ ] Add about 12 questions: OpenAPI (endpoint, header, status enum, sandbox payer), SDK (webhook
  verify, retry, install), and Portuguese questions answered by the guides.
- [ ] `uv run prosa-eval retrieval`. Report three numbers: before (2026-11-30, old corpus, 38
  questions), after on the original 38, and after on the full set. Add a README table and notes, the
  ADR and a study-guide section. Commit.
