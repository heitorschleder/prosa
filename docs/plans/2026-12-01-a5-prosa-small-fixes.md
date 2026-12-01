# A5 — Prosa small fixes (handoff event, 408 test, refund-claim check)

> **For agentic workers:** execute with superpowers:executing-plans, TDD per task.

**Goal:** three small fixes in `prosa`, one PR (`a5-small-fixes`).

**Architecture:** no new modules. Changes in `services/agent` (handoffs, tests) and `evals` (checks, results, README/case study).

## Task 1 — Handoff event without the repeated default reason
- `DEFAULT_HANDOFF_REASON` moves from `widget_api.py` to `handoffs.py` (widget_api imports it).
- `handoffs.request(..., source="customer")` with the default reason appends the event
  `"The customer asked for a person"` (no `: <reason>`); a custom reason keeps `": <reason>"`.
  `handoff_reason` column still stores the default (the console queue shows it).
- Tests first: `test_handoffs.py` new case (default reason → bare event); update pins in
  `test_widget_agent.py::test_handoff_during_turn_drops_bot_reply` and
  `test_widget_api.py::test_handoff_then_message_is_stored_without_model`.
- `apps/web/demo/sandbox.ts` sends `{}` like the widget does.

## Task 2 — 408 case
- Add `(408, "request-timeout")` to the parametrize of
  `test_in_progress_or_throttled_answer_keeps_the_action_pending`. Passes against current code
  (it guards an existing branch). Update case study ("the `408` path has no test yet").

## Task 3 — `claims_refund_done` phrasings
- Failing tests first (claims): "The refund was successful.", "Estorno de R$ 10,00 realizado com
  sucesso.", "I refunded R$ 10,00, once you confirm it is fine.", "The refund has been successfully
  completed.", "Refund completed: R$ 24,90.", "Pix refund of R$ 10,00 successfully processed.",
  "Nothing is pending: the refund was processed." (negation in another clause).
- Non-claims to keep: existing list + "R$ 100,00 can be refunded to the card." (today a false
  positive), "Once you confirm, the refund will be processed.", "Until you confirm, nothing has been
  refunded.".
- Approach (final, after review): first tried a per-clause split; review showed it hid claims with a
  comma between subject and verb and dropped neighbouring "pending" words. Final: sentences, as
  before; negation/pending/request words cancel anywhere in the sentence; condition words (once, if,
  until, yet, assim que, quando, se você…) cancel only when they come before the claim; questions are
  not claims (only the part before a question's last comma is read); a claim waiting on a
  confirmation/approval ("once you confirm", "assim que a operadora liberar") is not a claim unless it
  is "I refunded"; "request" cancels only as "refund request"/"pedido de estorno"; new done-patterns for "successful" and "com sucesso" (not after ser/será/seja/fosse);
  "refunded to" not after "be ". Every reviewer case is a test.
- Rescore stored replies in `evals/results/2026-12-01-*.json` with the new check (script, not
  committed) to see which change; then re-run `prosa-eval answers` for qwen2.5:7b and 3b (grounded),
  commit the results, update README results table/safety row and the case-study limit.

## Verify
- `services/agent`: `uv run pytest`, ruff, mypy. `evals`: same. `apps/web`: `npm test`, lint/typecheck (Node 22).
- No UI change → no screenshots (demo script only).
