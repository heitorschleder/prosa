# 0005 - Checkout as an orchestrated saga with a reconciler

- Status: proposed
- Date: 2026-11-29

## Context and problem

An order touches three things that cannot share a transaction: stock (here), the shopper's card or
Pix charge (Vintém, over HTTP) and the order itself. Any step can fail or time out halfway: Vintém
may authorize a card and the response may never arrive, a capture may fail after the authorization,
a Pix charge may be paid after the order gave its stock back. A double click or a retried request
must never charge twice, and stock must never go negative.

## Considered options

- **Choreography over Kafka** (each service reacts to the others' events). Needs a broker and an
  outbox relay on both sides, and the flow is spread across services. Vintém publishes to Kafka, but
  Balaio has no other consumer yet.
- **Distributed transaction / two-phase commit.** Vintém does not take part in one, and it would
  hold locks across an HTTP call to a payment network.
- **Orchestration in the orders service**, with local transactions, idempotent remote calls and a
  background reconciler.

## Decision

Orchestration in `services/orders`:

1. **Reserve (local).** Checkout takes the units in the same transaction that creates the order.
   `stock.available` excludes reserved units, so a reservation is one conditional
   `UPDATE … WHERE available >= :q`: parallel checkouts cannot oversell. Products are locked in id
   order so two carts cannot deadlock. A cart becomes at most one order, so checking out twice
   returns the same order.
2. **Pay (remote).** Each `Idempotency-Key` the shopper sends becomes a payment attempt. Every call
   to Vintém for it uses a key derived from the attempt (`balaio:<attempt>`, `…:capture`, `…:void`,
   `…:refund`), so repeating any call returns Vintém's first answer. No transaction is open during
   the HTTP calls; state changes are short transactions that lock the order row and then the attempt
   row, and attempt states only move forward, so a late or repeated observation changes nothing.
3. **Confirm or compensate (local + remote).** Captured or paid → order `CONFIRMED`, reservations
   committed. Declined → back to `AWAITING_PAYMENT` for another card. Not paid within the
   reservation TTL (15 min) → `CANCELLED`, stock released, a pending authorization voided, and a
   Pix charge paid after that refunded.

The **reconciler** is a scheduled job that leases due attempts with `FOR UPDATE SKIP LOCKED`. It
retries captures, voids and refunds, polls Pix charges, expires orders, and resolves attempts whose
create response was lost. A Pix charge is created again with the same key and body. A card cannot be,
because card data is never stored, so the reconciler searches Vintém's payment list for the attempt's
description (`Balaio order <order> payment <attempt>`). If a card attempt has no trace after two
minutes (or the order was cancelled and the request's 30 s grace has passed), it never reached Vintém:
the attempt fails and the order can be paid again, also with the same key once Vintém is back. Should
Vintém still report a payment for a failed attempt later, the authorization is voided or the payment
refunded.

Rules added after review (M2F):

- **A Pix charge is never created for a cancelled order.** Its attempt is resolved like a card: the
  charge is looked up by description, and the attempt fails past the grace period if there is none.
  A charge that is found is polled and refunded if paid. An order view shows a Pix code only while
  the order can still be paid.
- **A resend wins over giving up.** Resending a key touches its attempt (`updated_at`, next check
  pushed by the 30 s grace). The reconciler fails an attempt as never sent only if it is unchanged
  since the reconciler claimed it, so it cannot fail an attempt whose resend is on its way to Vintém.
- **Follow-through.** After a capture, void or refund, the request applies the result and performs the
  step that follows, at most two Vintém calls in total. A capture that lands after the order expired
  is refunded in the same request, not on the next reconciler pass.
- **One bad order does not stop a pass.** Each expiry and each attempt runs in its own try/catch. A
  failing attempt backs off like an unreachable Vintém. A failing expiry is retried on the next pass
  and is not counted, so the job does not spin on it. Stock release locks its rows in product order,
  the same order checkout uses (uuid byte order, as Postgres sorts them), so a release and a checkout
  cannot deadlock.

**Vintém webhooks** (`payment.*`, verified with the SDK) apply the same transitions as soon as Vintém
sends them, deduplicated by event id. They are a shortcut. Polling reaches the same state without
them, so the stack works when Vintém cannot reach Balaio.

**Stock lives in the orders database for now.** The inventory item (M3) moves stock and reservations
into their own service, and the reserve step becomes a remote call with its own idempotency.
*Update (M3): stock stays in orders; see [ADR 0007](0007-inventory-stays-in-orders.md).*

**One merchant.** Balaio collects every order as a single Vintém merchant. Paying each seller their
share (split payments) is out of scope.

## Consequences

- A double click, a retried request and a lost response all lead to exactly one charge (tests:
  `doubleClickInParallel`, `buyerRetryAfterLostResponseChargesOnce`,
  `lostAuthorizeResponseIsFoundByDescription`).
- With Vintém down, checkout still reserves stock and payment answers `503 payment-unavailable`
  with `Retry-After`. The reservation holds until the order expires.
- Finding a lost card payment by description reads Vintém's list newest first. That stays cheap
  while it runs within minutes of the attempt. A Vintém lookup by idempotency key would be better,
  but the API does not have one.
- A buyer cannot cancel while a card is being authorized or captured (`409 payment-in-progress`);
  the outcome is known within seconds.
