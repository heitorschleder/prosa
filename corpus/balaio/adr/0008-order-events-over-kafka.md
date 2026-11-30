# 0008 - Order events over Kafka, through a vendored outbox

- Status: proposed
- Date: 2026-11-29
- Numbered 0007 until the M4 merge took 0006; the Flyway migration comments still say 0007.

## Context and problem

A paid order has to become shipments in a separate service (ADR 0009). The orders service must not
lose that fact if shipping or the broker is down. It must not confirm an order that ships twice, and it
must not ship an order whose payment rolled back. Later consumers are already planned: notifications,
and the Assist copilot, which reads order history.

## Considered options

- **HTTP call from orders to shipping after the commit.** Lost if orders crashes between the commit
  and the call, and it couples orders to every later consumer.
- **Orders' own outbox table plus an HTTP relay.** Reliable, but it rebuilds what we already have.
- **The transactional outbox and inbox of `spring-outbox-idempotency-starter`** (our satellite S1),
  relayed to Kafka.

## Decision

- **Vendor the starter as source** into `libs/reliability`, for the reasons ADR 0004 gives for the
  Vintém SDK: it is not published to any registry, and a fresh clone and CI must build without a token.
  `VENDORED.md` records the upstream commit, and fixes go upstream first.
- **Orders queues `order.confirmed` in the saga's confirming transaction** (`OrderEvents.confirmed`,
  called right after the reserved stock is committed). The event and the confirmation commit together
  or not at all. The starter's relay sends it to the topic `balaio.orders.v1`, keyed by order id, with
  the headers `message-id` (stable across retries) and `message-type`.
- **The payload carries what shipping needs:** the buyer, the shipping address, and the lines grouped
  into one package per seller. Shipping never calls orders back.
- **Delivery is at least once.** Shipping records the `message-id` with the starter's `Inbox` in the
  same transaction as the shipments. A unique key on (order, seller) also catches the same order sent
  under two message ids.
- **Poison messages are skipped, transient failures are not.** A payload that can never be applied
  (bad JSON, a missing address) is logged and skipped. Anything else retries every 2 s without limit, so
  a database outage delays shipments and loses none.
- **Single broker, KRaft, in compose.** Topics are auto-created. The relay runs in one orders instance,
  which keeps per-key order (see the starter's ADR 0003).

## Consequences

- With Kafka down, payment and confirmation still work. The event waits in `outbox_message` (with
  `attempts` and `last_error`) and goes out when the broker is back. Checked on compose: an order paid
  with Kafka stopped got its shipments about 7 s after Kafka restarted.
- The outbox protects an event until the broker acknowledges it. After that, the broker's volume
  protects it: compose sets `KAFKA_LOG_DIRS` to the mounted `kafka-data` volume, so recreating the
  container keeps unread events and consumer offsets. Without it the image writes to `/tmp/kafka-logs`
  inside the container, and a `down`/`up` with shipping stopped lost a paid order's event for good.
  `scripts/check-kafka-durability.sh` checks this.
- Orders placed before M3 have no address. If one is confirmed late, its event is skipped as malformed
  and needs manual handling. No such orders exist outside a local sandbox.
- Two copies of the starter now exist (upstream and vendored). The cost is a copy step per upstream
  change.
- `balaio.orders.v1` is a public contract. Adding fields is compatible (consumers ignore unknown
  fields). Removing or renaming a field needs `v2`.
