# 0005 - Transactional outbox for payment events

- Status: proposed. The mechanism is unchanged, but since [ADR 0015](0015-outbox-from-the-starter.md) it
  comes from the outbox starter: the table is `outbox_message` and the relay is the starter's.
- Date: 2026-11-29

## Context and problem

Other parts of the system (webhooks in P3, the dashboard, Market) react to payment changes through
Kafka. Publishing to Kafka inside the request has two failure modes: the database commits and the
publish fails (lost event), or the publish succeeds and the database rolls back (event about
something that never happened).

## Decision

Every state change inserts a row into `outbox_event` in the same transaction as the change. A relay
(`OutboxRelay`, every 500 ms) reads unpublished rows oldest first with
`FOR UPDATE SKIP LOCKED`, sends each to topic `vintem.payments.v1` and marks it published.

- Kafka key: payment id, so all events of one payment land in one partition, in order.
- Headers: `event-id` (UUID, also in the payload) and `event-type`.
- Payload: `{id, type, occurredAt, payment}` with the payment as the API returns it; refunds add
  `refund: {id, amountMinor}`.
- Types: `payment.pending`, `payment.authorized`, `payment.declined`, `payment.captured`,
  `payment.voided`, `payment.refunded`.
- On a send failure the row keeps `published_at = null`, `attempts` goes up, `last_error` is stored,
  and the batch stops so a later event of the same payment cannot overtake it.
- Producer: `acks=all`, idempotence on, short timeouts so failures reach the relay quickly.

## Consequences

- No event is lost while the database is up; Kafka can be down for any length of time.
- Delivery is at least once: a crash after the send and before the commit sends the event again.
  Consumers dedupe on `event-id`.
- One relay row lock per event while sending. Fine at sandbox volume; a busy system would batch the
  sends or use log-based change data capture.
- Published rows are kept. Pruning them is a follow-up.
