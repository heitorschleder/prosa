# 0003 - Search as a projection fed by an outbox

- Status: proposed
- Date: 2026-11-29

## Context and problem

Shoppers need full-text search in Portuguese (plurals, missing accents, typos), filters and facet
counts. Postgres holds the products. Writing to OpenSearch inside the request would make every product
write fail when OpenSearch is down, and a write that commits in Postgres but not in OpenSearch would
leave the index wrong with nothing left to repair it.

## Considered options

- Dual write in the request.
- Postgres full-text search only.
- Change data capture (Debezium) into Kafka, consumed by an indexer.
- A transactional outbox table polled by an indexer inside the catalog service.

## Decision

Postgres is the source of truth; OpenSearch is a projection that can be rebuilt from it.

- Every product write upserts `search_outbox(product_id)` **in the same transaction**. Repeated writes
  coalesce into one row by bumping `generation`.
- An indexer **leases** due rows (`UPDATE … SET next_attempt_at = now() + 30 s … FOR UPDATE SKIP LOCKED`).
  The lease commits right away, so no database lock is held while it talks to OpenSearch and several
  instances can share the work.
- It reads the products' **current** state from Postgres (not the event payload), so many stale events
  collapse into one up-to-date document.
- It indexes with `version_type=external` and the product's `version`. If OpenSearch already has that
  version or a newer one, the conflict counts as success. A slow or retried batch can never put an older
  document back.
- It deletes the outbox row only if `generation` is still the one it leased. A write that lands while
  the batch is in flight keeps its row and gets indexed on the next pass.
- On failure the row stays, with `attempts`, `last_error` and an exponential backoff (2 s doubling, capped
  at 5 minutes). A new write resets the backoff.
- Every product is indexed whatever its status; queries filter `status = ACTIVE`. Archiving is an update,
  so there are no deletes and no tombstone timing to reason about.
- Writes go through the alias `products` (index `products-v1`, `require_alias=true`). When the alias is
  missing (new volume, index dropped by hand, at startup or later), the service queues every product,
  commits, and then creates the index, so the index refills from Postgres with no manual step and a
  crash between the two steps cannot lose the backfill. After any failed batch the indexer checks the
  alias again on its next pass.
- Text fields use a custom analyzer: lowercase → light Portuguese stemmer → ASCII folding ("cafeteiras"
  finds "cafeteira", "cafe" finds "café"), plus `fuzziness: AUTO` for typos.
- Category and seller filters run as `post_filter`; each facet aggregates with every filter except its
  own, so choosing a category still shows the counts of the others.

Kafka is not used yet. Nothing outside the catalog consumes product changes today; when orders and
inventory need them, the same outbox can feed a relay to Kafka as in the payments showcase.

## Consequences

- Search is eventually consistent: a new or edited product shows up after the next indexer pass
  (500 ms by default). Product pages read Postgres and are always current.
- With OpenSearch down or the index missing, writes and product pages keep working, `/search` answers
  `503 search-unavailable` with `Retry-After`, and the backlog drains when it returns.
- Documents carry seller and category names, but their version is the product's. A future seller or
  category rename must bump the product versions it touches (or switch to `external_gte`), or the
  renamed name will not reach the index.
- Offset paging stops at 1,000 results (`page × size`); deeper paging is slow in OpenSearch and is not
  something a shopper does.
- A mapping change means building `products-v2` beside v1 and moving the alias; the backfill path already
  exists.
