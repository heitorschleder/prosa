# 0015 — Payment events go through the vendored outbox starter

- Status: accepted
- Date: 2026-12-01

## Context and problem

`spring-outbox-idempotency-starter` was extracted from this service's outbox and idempotency code
(S1), but payments kept its own copy: an `outbox_event` table, a relay, a trace hook and metrics
that duplicated the starter. The first version of the starter could not replace them.
It did not carry the request's trace across the outbox, it deleted rows after a fixed time, and its
Kafka header names differed from the ones the webhook consumer reads. Version 0.2.0 (S1b) added a
trace hook, retention that is off unless configured, and configurable header names.

The starter is not published, and its repository is private. CI cannot fetch it without a secret.

## Decision

- **Vendored as source.** `libs/reliability` is a copy of the starter's `starter/src/main`, built as
  a Gradle subproject, as Balaio does. `VENDORED.md` records the commit. A Gradle composite build
  would need the sibling repository in CI. A vendored jar would hide the code from review and diffs.
- **Only the outbox is adopted.** Payments keeps its own idempotency store. A payment request can end
  with its operation still pending, finished later by a background job that also writes the stored
  response. The starter's `Idempotency.execute` covers work that completes inside the request
  (starter ADR 0004). Its `IdempotencyStore` bean is unused, and payments names its own store
  `paymentsIdempotencyStore` so that the two bean names do not clash. The starter's idempotency
  problem handler is off.
- **The table is converted in place.** `V9__outbox_message.sql` renames `outbox_event` to
  `outbox_message`, renames `event_id` to `message_id` and `aggregate_id` to `message_key` (as text),
  changes `payload` to text, and adds `topic` and `headers`. Queued rows that were not yet published
  are relayed after the upgrade, in order. A new table plus a copy would leave a window in which the old
  relay is gone and its rows are stranded.
- **The wire format is kept.** The Kafka key is still the payment id, and the topic is still
  `vintem.payments.v1`. The `event-type` header carries the type
  (`reliability.outbox.kafka.message-type-header`). `event-id` still equals the payload's `id`. The
  starter generates its own message id, so `PaymentEvents` sends the payload id as a per-message
  `event-id` header, and V9 writes that header for existing rows. Records also carry the starter's
  `message-id` header, which no consumer reads.
- **Span tags and metrics take the starter's names.** The span is still `outbox.publish`, now tagged
  `message.type` and `message.id`. The metrics are `reliability.outbox.pending`,
  `reliability.outbox.oldest.age` and `reliability.outbox.sent{result}`. The Grafana dashboard and the
  docs use the new names. Keeping the old names would mean a second set of gauges that query the same
  table.
- **The schedule is unchanged.** The relay runs every 500 ms with batches of 100, as before, on the
  starter's own thread. `vintem.payments.scheduling.enabled=false` also replaces the starter's
  scheduler with an empty one, so tests still drive the relay by hand.
- **Retention stays off, and so does the starter's cleanup job** (`reliability.cleanup.enabled=false`).
  The cleanup deletes from `idempotency_record` by age. Payments has its own table with that name and
  a different schema, and rows of pending operations live in it. Turning the job on must wait for P9,
  which decides how payments prunes its tables. Published outbox rows are kept, as before.

## Consequences

- Payments loses its relay, its trace hook and its outbox metrics (four classes). It keeps
  `PaymentEvents`, which builds the event.
- The copy has to be refreshed by hand. It was taken from the S1b branch before that branch was
  merged, so it should be copied again from `main` after the merge.
- Dashboards or alerts outside this repository that read `vintem_outbox_*` need the new metric names.
- Records carry one extra header (`message-id`). The `message.id` tag on `outbox.publish` holds that
  id, not the event id, so searching Tempo for a webhook's event id finds the `webhook.send` span
  but not the publish span. Find the publish span through `message.type` and time instead.
- V9 is not compatible with the previous release running at the same time: an old instance would
  still insert into `outbox_event`. Stop every payments instance before you upgrade. Compose runs one
  instance anyway.
- V9 rewrites every outbox row (payload type change, topic and header backfill) under a table lock.
  The table holds every event ever published, because nothing prunes it, so the first start after the
  upgrade takes longer on a database that has been through load tests.
