# 0006 - The model proposes refunds; an operator confirms them, once

- Status: proposed
- Date: 2026-11-30

## Context and problem

The agent can move money (refund a Vintém payment). A language model can be wrong about amounts,
can be steered by text inside tool results (a product title, a payment description), and can repeat
a tool call. Operators double-click, and networks drop answers. None of that may turn into a wrong or
duplicate refund.

## Considered options

- Let the model call the refund endpoint directly, with validation.
- Ask the model to confirm with the user inside the chat ("type yes to proceed").
- The model creates a pending action; a separate endpoint, called by the operator's click, runs it.

## Decision

The third option.

- **The model can only propose.** `propose_refund` checks the arguments (UUID, integer centavos > 0),
  reads the payment from Vintém, and refuses when the status is not refundable, the amount exceeds
  `capturedMinor - refundedMinor`, or it is above `REFUND_LIMIT_MINOR` (R$ 500,00 by default; larger
  refunds go through the Vintém dashboard). It stores a `PENDING` action whose summary is built from
  Vintém's data, not from the model's text.
- **One pending refund per payment** (partial unique index). Proposing again returns the existing one.
- **`POST /actions/{id}/confirm` executes**, behind the operator token, in two transactions. The
  first records the attempt and commits. The second locks the action row (`SELECT … FOR UPDATE`) and
  calls Vintém with `Idempotency-Key: prosa-action-<id>`, so concurrent confirms queue and the later
  ones read `EXECUTED`. If the process dies after Vintém refunded and before the second commit, the
  committed attempt keeps the action from expiring, and the next confirm replays the refund by key.
- **Lost answers are retried, never forgotten.** If Vintém is unreachable, the attempt count is
  committed and the API answers `503` with `Retry-After`. Confirming again resends the same key, so a
  refund that did land is replayed, not repeated. An action that was attempted never expires and
  cannot be rejected; only an untried one expires (after `ACTION_TTL_S`, 10 minutes).
- Vintém refusing (`422`, `409 invalid-state`, `404`) fails the action with Vintém's problem code.
  Answers that are not a refusal keep it `PENDING` like an unreachable Vintém: `409
  idempotency-in-progress` (the first request with this key is still running and may yet refund),
  `408` and `429`.
- Every decision (executed, failed, rejected, expired) is written to the conversation and shown to the
  model at the start of the next user message, so it never claims a refund it has not seen happen.

## Consequences

- Prompt injection can at worst create a proposal the operator sees with the real amounts.
- The chat needs a second click for every refund; that is the point.
- The action row stays locked while Vintém answers (10 s timeout at most).
- The operator console (A3) shows each proposal with Confirm and Reject buttons; the API stays the
  same.
