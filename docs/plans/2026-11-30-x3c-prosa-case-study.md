# X3c Prosa case study and study guide Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give Prosa an English case study a hiring manager can read in ten minutes, and bring the Portuguese study guide up to date so the owner can defend every part of the project.

**Architecture:** Docs only, in `heitorschleder/prosa`. New `docs/case-study.md` (English), edits to `docs/how-it-works.pt-BR.md` (pt-BR), and a README link to the case study. Every claim cites code, a test, an ADR or a fact already recorded in the repo. Same structure as Vintém's (vintem#12) and Balaio's (balaio#8) case studies, so the three showcases read alike.

**Tech Stack:** Markdown (GitHub-rendered).

**Spec:** `docs/superpowers/specs/2026-11-29-portfolio-roadmap-design.md` (§2 "Sinais de senioridade", anti-goal "código que o dono não consegue explicar")

## Global Constraints

- Public text in English; the study guide in Portuguese.
- No reference-company names, logos or visuals.
- `docs/DESIGN-RULES.md` §7: no marketing copy, no filler, never fabricate data. Numbers come from the README's eval tables and the tests; there is no load test, and the case study says so.
- No new diagrams; the case study links to the README's.
- The README keeps "Built with AI under the direction and review of Heitor Schleder".

## Review Focus

- A pytest name in either doc that does not exist → Task 3 greps every backticked `test_*` against `services/` and `evals/`.
- A number (46% / 11 of 24, 89% hit@1, MRR 0.94/0.92/0.83, 0.88 Portuguese, 8 confirms, 8 operators, 5 failures, 20 bot turns, R$ 500,00, 6 rounds, 10 min TTL, 2 s / 5 s polls, 500 payments) that differs from the README/ADRs/tests → Task 3 lists each with its source.
- A finding described as caught by review when it came from a live run or from writing the guide (AND tsquery: live run; two-transaction confirm: writing the guide; promise without handoff: live run) → Task 3 checks each against the journal and PR bodies.
- An automated-review minor described as fixed when it is still open (failed-lookup cut-off race, 409-dropped turn leaving an unmentioned pending refund) → listed as limits.
- The guide's "Visão geral" still says the knowledge service is "esta primeira etapa"; sections 1 and 4 still say "A4 vai dizer" → Task 2 rewrites them.

---

### Task 1: `docs/case-study.md`

**Files:** Create `docs/case-study.md`; modify `README.md` (case-study link beside the study-guide link).

Sections, in order:
1. **The problem** — a support assistant that answers from docs, acts on two other systems' money and orders, and talks to anonymous buyers, on a laptop. The hard parts: a model must not move money on its own; one confirm = one refund under double clicks and lost answers; the buyer channel must not reach what the operator channel can; a person is always reachable; quality must be a number. Out of scope: real customers, a hosted model by default, accounts.
2. **What I built** — table: `services/knowledge`, `services/agent`, `apps/web` (widget + console), `evals/`, `corpus/`. Link README Demo and Architecture.
3. **Decisions that carry the system** — 5, each context / choice / rejected / consequence / ADR: hybrid retrieval in Postgres with RRF (0003/0004); own agent loop, turn written once (0005); model proposes, operator confirms, two transactions + idempotency key (0006); per-channel toolbox as trust boundary + promise guard (0007); handoff state on the conversation row, row locks, polling (0008). Evals' rule-based checks go in "How I know" + its own paragraph (0009).
4. **How I know it works** — claim → test → what it does, with pytest paths.
5. **What the eval suite says** — the numbers from the README with what they mean, incl. the injected-offer leak where only the prompt protects.
6. **What review and live runs caught** — A2 Critical in-progress 409; A1 pool exhaustion / stale connection / removed source; A3 promise guard too broad + status re-check; A4 false passes and cross-case leak; and the non-review catches: AND tsquery (live), two-transaction confirm (writing the guide), promise without handoff (live), widget scroll (recording). Say which is which.
7. **Limits and next steps.**
8. **How this was built.**

- [ ] Step 1: Write the file.
- [ ] Step 2: README: add the case-study link beside the study-guide line.
- [ ] Step 3: Commit `docs: case study`.

### Task 2: Study guide update

**Files:** Modify `docs/how-it-works.pt-BR.md`

- [ ] Step 1: Rewrite "Visão geral" for all five parts and add a "Mapa" table: parte → pasta → seção do guia → ADRs.
- [ ] Step 2: Add "Roteiro de 5 minutos".
- [ ] Step 3: Section 7: add the in-progress 409 finding (why 409/408/429 keep the action PENDING). Sections 1 and 4: replace "A4 vai dizer" with what A4 measured and what it did not (chunk size, reranker).
- [ ] Step 4: Commit `docs: study guide map, interview script and review findings`.

### Task 3: Verification

- [ ] Step 1: Every backticked `test_*` name in both docs exists in `services/` or `evals/` (script).
- [ ] Step 2: Every relative link resolves to a file or a README heading anchor.
- [ ] Step 3: Numbers match their sources (README, ADRs, tests).
- [ ] Step 4: No code change, so the suites are not required; CI runs anyway.
