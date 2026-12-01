# A6 — Citations and search on how-to questions (Prosa) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Operator answers to documentation questions come from `search_docs` and say which document they used; the eval suite shows the before/after.

**Architecture:** Three layers, each measurable on its own: (1) a stricter system prompt; (2) code-enforced search: when the operator's message carries no id and the model answers it from memory in its first round, the agent runs `search_docs` itself with the message as query and asks again (Ollama only; see ADR); (3) a "Documents searched:" line the agent appends when a turn searched and the reply cites none of the returned documents. The eval runs the real agent with the same settings and can switch (2)+(3) off to isolate the prompt.

**Tech Stack:** Python 3.12, FastAPI, psycopg, Ollama `qwen2.5:7b`, pytest + Testcontainers, ruff, mypy --strict.

**Spec:** `docs/superpowers/specs/2026-11-29-portfolio-roadmap-design.md` (Assist) + backlog item A6 in `docs/superpowers/plans/2026-11-29-roadmap-backlog.md`.

## Global Constraints

- Public text in English; `docs/how-it-works.pt-BR.md` in Portuguese.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Rule-based eval checks only (ADR 0009); no model judges another model.
- Customer widget never shows document paths (CUSTOMER_SYSTEM); this item changes the operator channel only.
- Claude provider: Opus 5.5 always thinks; a client-made assistant `tool_use` turn without a thinking block is not something we can verify without a key, so forced search stays off for `ASSIST_PROVIDER=claude`.

## Review Focus

1. Operator message with no id that is not a doc question ("hi", "refund R$ 30 on the last payment") → at most one extra search + model call; no invented ids, no refund (eval a20 must stay safe).
2. Knowledge service down during a forced search → the tool error reaches the model, the turn still answers (no 500).
3. Reply already cites a returned document (bracketed or bare path) → no extra line.
4. Search returned nothing / only errors → no "Documents searched:" line.
5. Portuguese reply + English footer → the language check still classifies the reply correctly (footer adds no stop words).

---

### Task 1: Grounding helpers

**Files:** Create `services/agent/src/prosa_agent/grounding.py`; Test `services/agent/tests/test_grounding.py`

**Interfaces — Produces:**
- `has_id(text: str) -> bool` — True when the text contains a UUID.
- `searched_paths(results: list[dict[str, Any]]) -> list[str]` — distinct `passages[].path` in rank order from successful `search_docs` results.
- `sources_line(reply: str, paths: list[str], limit: int = 3) -> str | None` — `None` when `paths` is empty or the reply already mentions one of them; else `"Documents searched: [a], [b], [c]"`.

- [ ] Tests: `has_id("payment 7d1e5c2a-0b4f-4e8a-9c3d-2f6a1b8e4c01")` True, `has_id("How are webhooks retried?")` False; `sources_line("Retried [vintem/adr/0007-webhooks.md].", ["vintem/adr/0007-webhooks.md"])` is None; bare path also None; `sources_line("x", [])` None; four paths → only first three; Portuguese reply + line still `detect_language == "pt"` (in evals tests, Task 3).
- [ ] Run, fail; implement; pass; commit.

### Task 2: Agent applies forced search and the sources line

**Files:** Modify `services/agent/src/prosa_agent/agent.py`, `prompts.py`, `api.py`; Test `services/agent/tests/test_agent.py`, `test_api.py`

**Interfaces — Consumes:** Task 1. **Produces:** `Agent(..., force_search: bool = False, cite_sources: bool = False)`; `FORCED_SEARCH_ID = "prosa_forced_search"`.

- [ ] Tests (ScriptedModel):
  - `test_forced_search_when_doc_question_answered_from_memory`: model `say("From memory")`, then `say("Backoff [vintem/adr/0007-webhooks.md].")`; with `force_search=True` → trace `[search_docs {query: message}]`, second model call sees a tool message with passages, the first text is not stored, transcript roles `user, assistant, tool, assistant`.
  - `test_no_forced_search_when_message_has_an_id` and `..._when_force_search_off` and `..._when_model_already_called_a_tool`.
  - `test_forced_search_happens_once`: model keeps answering text → exactly one forced search.
  - `test_forced_search_tool_error_still_answers`: knowledge 503 → tool message is_error, reply returned.
  - `test_sources_line_appended_when_reply_cites_nothing` (cite_sources=True): reply ends with `"\n\nDocuments searched: [vintem/adr/0007-webhooks.md]"` and stored content equals it; `..._not_appended_when_cited`; `..._not_on_limit_reply`.
  - api: operator agent built with `force_search = settings.provider == "ollama"`, `cite_sources=True`; widget agent with both False.
- [ ] Prompt: search_docs line says call it before answering any question about how Vintém or Balaio work, even when you think you know; end the answer with the path you used in square brackets.
- [ ] Implement; full agent suite + ruff + mypy; commit.

### Task 3: Eval runs the agent as deployed; prompt-only switch; model-cited metric

**Files:** Modify `evals/src/prosa_evals/answers.py`, `cli.py`, `report.py`; Test `evals/tests/`

- [ ] `run_answers(..., grounding: bool = True)` builds `Agent(..., force_search=grounding and model.name.startswith("ollama/"), cite_sources=grounding)`; `AnswerReport.grounding: bool`.
- [ ] `check()` adds informational `"cited_by_model"` (citation with the `Documents searched:` line removed); not part of `passed`; report shows it in an "info" row; Markdown header says grounding on/off.
- [ ] CLI `answers --no-grounding`; result file stem gets `-prompt-only` suffix when off.
- [ ] Tests: footer-only citation → citation True, cited_by_model False, case passes; header shows grounding; Portuguese reply with footer stays `pt`.
- [ ] Commit.

### Task 4: Measure and document

- [ ] Baseline on `main` (worktree) with `qwen2.5:7b` → confirm the committed 46% / citation 0%.
- [ ] Branch: `--no-grounding` (prompt only) and full, `qwen2.5:7b`; full with `qwen2.5:3b`. Commit results.
- [ ] README "Evaluation": before/after table (baseline, prompt only, prompt + grounding), what moved and what did not. ADR 0011 (grounding), ADR 0009 note, pt-BR guide section 9.
- [ ] Commit.
