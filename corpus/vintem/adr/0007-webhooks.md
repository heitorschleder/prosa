# 0007 - Webhooks from the event stream, signed and retried

- Status: proposed
- Date: 2026-11-29

## Context and problem

Merchants need to learn about payment changes without polling. Their endpoints are slow, down or
wrong some of the time. Calling them inside the payment request would make payments as slow and as
unreliable as the worst merchant endpoint.

## Decision

- **Source:** a Kafka listener (group `payments-webhooks`) reads `vintem.payments.v1`, the same
  topic other consumers read (ADR 0005). For each event it inserts one `webhook_delivery` per enabled
  endpoint of the payment's merchant, with `UNIQUE (endpoint_id, event_id)`. A redelivered event adds
  nothing. The offset is committed after the rows are stored. Database errors are retried every
  second without limit (no event is skipped); payloads that are not payment events are logged and
  skipped.
- **Dispatch:** every second a dispatcher claims up to 5 due deliveries in one `UPDATE … FOR UPDATE
  SKIP LOCKED` that counts the attempt and pushes `next_attempt_at` 30 s ahead (a lease). The HTTP
  call happens outside any transaction, with a 5 s deadline on the whole exchange (a receiver that
  sends headers and then stalls is cut off). The lease must outlast a batch of timed-out sends, which
  is checked at startup. Results are written only if the row still carries the claim's attempt
  number, so a dispatcher whose lease expired cannot overwrite a newer attempt. The dispatcher has
  its own scheduler thread, apart from the outbox relay and the operation resumer. Each attempt is
  logged in `webhook_attempt`.
- **Result:** any 2xx is success. Anything else (status, timeout, refused connection) schedules the
  next attempt after `min(1 h, 15 s × 2^(attempt−1))` × a jitter in [0.8, 1.2). After 8 attempts
  (about 32 minutes) the delivery is `FAILED`; the merchant can retry it by hand, which starts a new
  budget of 8 attempts.
- **Signature:** the open Standard Webhooks scheme. Headers `webhook-id` (the event id, the same on
  every retry), `webhook-timestamp` and `webhook-signature: v1,<base64 HMAC-SHA256>` over
  `id.timestamp.body`, keyed with the endpoint's `whsec_` secret. Receivers reject timestamps more than
  five minutes old. The body is the Kafka event payload, unchanged.
- **Endpoints:** up to 5 per merchant, every event type, absolute `http`/`https` URLs without
  credentials. Deleting an endpoint disables it and fails its pending deliveries; history stays.

## Consequences

- At least once: a crash after the send and before the result is stored sends again after the lease.
  Receivers dedupe on `webhook-id`.
- Each batch is sent oldest-first (by due time, then by queue time), so events queued together
  reach a healthy endpoint in order, e.g. `payment.authorized` before `payment.captured`. There is
  still no global ordering guarantee: retries, batch boundaries and concurrent dispatchers can
  reorder deliveries. Receivers use `payment.status` and `payment.updatedAt`.
- The signing secret is stored readable (it must be, to sign). A real deployment would encrypt it
  with a managed key.
- **SSRF:** the sandbox allows loopback and private hosts so developers can point endpoints at their
  machine. A real deployment must resolve the host and refuse private, loopback and link-local
  addresses at send time.
- Redirects are not followed.
