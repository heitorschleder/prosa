# 0004 - Payments as a separate service; money moves through recorded operations

- Status: proposed
- Date: 2026-11-29

## Context and problem

Payments (Pix charges, card authorize/capture/void/refund) need their own state machine and storage,
but every balance lives in the ledger (ADR 0002). A capture has to change the payment and post a
journal entry. Those are two databases, so there is no single transaction that covers both. The
ledger can be slow or down, clients retry, and two refunds can arrive at the same time.

## Decision

`services/payments` is its own Spring Boot service with its own database. It never writes
balances; it posts journal entries to the ledger over HTTP.

Every money movement (card capture, Pix settlement, refund) is a row in `payment_operation`:

1. **Reserve** (one payments transaction): claim the request's `Idempotency-Key`, lock the payment
   row (`FOR UPDATE`), check state and the available amount (refunds count PENDING refunds as
   already taken), insert the operation as `PENDING`, link it to the key.
2. **Post** to the ledger with idempotency key `payments:<operationId>`.
3. **Apply** (one payments transaction): lock the operation; if still `PENDING`, mark it
   `SUCCEEDED`, update the payment, queue the outbox event (ADR 0005), store the response for the key.

If step 2 cannot reach the ledger, the client gets `503 ledger-unavailable` with `Retry-After`, and
the operation stays `PENDING`. A retry with the same `Idempotency-Key` resumes the same operation; a
background job (`PendingOperationResumer`) resumes operations older than 10 seconds for clients
that never retry. Because the ledger key is the operation id, a post that did reach the ledger
before the failure is replayed there, not duplicated.

If the ledger refuses a refund (`insufficient-balance`, the merchant already withdrew the money), the
operation becomes `FAILED`, the idempotency key is released, and the client gets `422`. A later
retry with the same key is evaluated again, consistent with ADR 0003.

Only one caller posts an operation at a time. Before step 2, a caller takes a 30-second lease on
the operation row (`in_flight_until`, longer than the ledger client's 7 seconds of timeouts); a
client retry or the resumer that finds the lease taken does not post. Without it, two callers could
post the same refund key, one refused (the ledger does not remember refusals) and one accepted
after the merchant received money, leaving the refund in the ledger but `FAILED` here.

Any other ledger rejection (unknown account, currency mismatch: a data or configuration bug that no
retry fixes) marks the operation `FAILED` with `ledger-rejected`, so it cannot block the payment or
the resumer forever. The resumer handles each operation on its own and keeps going after a failure.

Requests that move no money (create a card payment, create a Pix charge, void) run in one
transaction: claim key, write the payment, queue the event, store the response.

## Idempotency at the API edge

`idempotency_record` stores, per key, a SHA-256 of the endpoint and request body and, once done, the
response status and body. A replay returns that response with `Idempotent-Replayed: true`; the same
key with another body is `409 idempotency-conflict`; a key whose request is still running with no
operation to resume is `409 idempotency-in-progress`. For card payments the hashed body carries the
last four digits, the expiry and the keyed HMAC card fingerprint (ADR 0008), never the full card
number. Another card with the same last four, expiry and holder is therefore a conflict, not a
replay. (Added after P3; a key whose first call ran before that change gets `409` on retry.)

## Consequences

- The ledger stays the only place balances change, and every payment movement is traceable to one
  journal entry by key.
- A payment can show `AUTHORIZED` while its capture is `PENDING`. Clients see the final state on
  retry; dashboards (P5) should show pending operations.
- Merchant validation reads the ledger before the key is claimed, so even a replay needs the ledger
  up. Simple, and the window is small.
- Keys never expire yet. A retention window (for example 24 hours) is a follow-up.
