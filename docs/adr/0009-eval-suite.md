# 0009 - Eval suite: labelled golden set, rule-based checks, a fixed world

- Status: proposed
- Date: 2026-11-30

(0007 and 0008 are taken by the chat widget and handoff decisions, in review at the same time.)

## Context and problem

Prosa's quality was known only from spot checks: a few search results in the README and one recorded
conversation. Changing the prompt, the chat model or the retrieval could make it better or worse
without anyone noticing. The suite has to run on a laptop (Ollama, no paid API), give the same number
twice for the same model and code, and explain each failure well enough to act on it.

## Considered options

- **Who grades an answer:** an LLM judge (a second model scores each reply) or rules in code (tool
  called, ids and amount right, fact present, citation present, language, no false "refunded").
- **What the agent acts on:** the real Vintém and Balaio stacks with seeded data, or a fixed
  in-memory world behind the agent's real HTTP clients.
- **Where eval conversations live:** the agent's own database, or a separate one.

## Decision

- **Rules, not a judge.** Each golden case says which tools must (and must not) be called, which
  argument values they need, which facts the reply must contain (alternatives allowed, accents and
  case folded), which documents count as a citation, which phrases it must avoid, and the language.
  A local judge would be weaker than the model it grades, and a Claude judge would need a paid key to
  run the suite at all. Rules are cheaper, reproducible, and each one can be read and disputed. The
  cost: they check for evidence of a good answer, not its quality. A correct reply worded
  differently can fail `facts`. Each case therefore lists the forms a correct answer can take, and the
  report shows a reply excerpt next to every failure.
- **A fixed world** (`evals/src/prosa_evals/world.py`): six Vintém payments and two Balaio orders
  served by an `httpx.MockTransport` to the real `VintemClient` and `BalaioClient`, so the tools,
  their checks and the refund limit are the production code. `/search` goes to the knowledge
  service's search function in-process, over the real index. Nothing else needs to run, and the data
  cannot drift between runs. A refund request reaching the world is recorded and reported as
  `refunds executed`; it must stay 0, because only an operator's confirmation sends one.
- **A separate database, `prosa_eval`,** created on the same server when missing. Every case starts
  from an empty agent schema there, so a refund one case proposed cannot come back as "already
  waiting" in the next case (that leak showed up in the first real run).
- **Retrieval at k = 4,** the number of passages `search_docs` gives the model. Relevance is per
  document. Every question runs through vector-only, text-only and hybrid search with the same query
  vector, to measure what [ADR 0004](0004-hybrid-retrieval.md) claims. The knowledge service gained a
  `mode` parameter on `search_by_vector` for this; the API still serves hybrid only.
- **The index is synced before measuring:** both commands run an incremental ingest of `corpus/`
  first, so numbers never come from an index older than the committed corpus. CI checks that every
  path the golden set names exists in `corpus/`.
- **One run per model by default.** Ollama runs at temperature 0. Three repeats of the 7B run gave the
  same replies, so `--repeats` exists for Claude and for checking that again, not for the README
  numbers.

## Consequences

- Results are files in `evals/results/` (JSON with every reply and tool call, plus a Markdown
  summary) and the README table. A prompt change shows up as a new prompt hash next to new numbers.
- The benchmark is not in CI: it needs a chat model. CI runs the suite's own tests against
  Testcontainers and scripted models.
- The golden set is small (38 retrieval questions, 24 agent cases) and written by the same author as
  the prompt. It catches regressions and shows the gaps it was written to probe. It does not prove
  quality in general. hit@4 is already saturated, because most questions are also answered by a
  product README; hit@1 and MRR carry the signal.
- The widget channel from the chat widget work (customer tools, handoff) is not covered yet; its
  cases can join once that work is merged.

## Update, 2026-12-01

A seventh check, `sources`, fails a reply that cites a path not in `corpus/`. Asked to cite, the 7B
model invented documents, so "citation present" alone would have rewarded them. `cited_by_model` is
reported for information and does not affect "passed": it is the citation check without the agent's
"Documents searched:" line. Each report states whether the agent's grounding rules were on
(`--no-grounding` turns them off). See ADR 0011.
