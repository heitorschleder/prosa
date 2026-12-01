# 0015 - Sellers see their orders: catalog keys in the orders service, shipment state joined in the web

- Status: proposed
- Date: 2026-12-01

## Context and problem

Sellers had a product dashboard but no way to see what was sold. Orders live in the orders service,
sellers and their API keys in the catalog (ADR 0002), and packages in shipping (ADR 0009). The orders
service had no idea who a seller is beyond the `seller_id` copied onto each order line at checkout.

## Decision

- **`GET /seller/orders` in the orders service**, authenticated with the same `bk_test_` key the
  seller uses on the catalog. Orders asks the catalog who the key belongs to (`GET /seller/me`) and
  keeps the answer in an in-memory Caffeine cache for `orders.catalog.seller-cache-ttl` (60 s by
  default; at most 10 000 keys). The cache key is the key's SHA-256, not the key itself.
- **Only accepted keys are cached.** A key the catalog rejects is asked about again next time, so a
  seller created a second ago can sign in at once. A key in the wrong format is refused without a call.
- **Catalog down is a 503, not a 500.** Unreachable, a 5xx, or a body without an id all give
  `503 catalog-unavailable` with `Retry-After: 5`, like checkout. A cached key keeps working while the
  catalog is down.
- **A seller sees only their part of an order:** their lines and the subtotal of those lines, the
  buyer's name and the destination city and state. No e-mail, no street: couriers carry the package,
  and the seller does not need to contact the buyer in this sandbox. Newest first, `status` filter,
  `page` and `size` (1 to 100), like the catalog's product list. A `(seller_id, order_id)` index on
  `order_line` backs the query.
- **Shipment state is joined in the web app,** not stored in orders. For the confirmed orders on the
  page, the server calls shipping's `GET /orders/{id}/shipments` (at most 20 calls, in parallel) and
  picks the package whose `sellerId` is the seller's. Shipping now returns `sellerId` there; names
  can change, ids cannot. Shipping down leaves the list on screen with a notice.

## Consequences

- A revoked key keeps reading orders for up to the TTL. The sandbox has no key revocation yet; when it
  does, the TTL is the knob (or the catalog can publish a revocation event).
- Each order list costs one catalog call per minute per seller, and one shipping call per confirmed
  order on the page.

## Alternatives considered

- **Copy sellers into orders from catalog events.** No call at request time, but a second copy of
  the key hashes to keep in sync, and a new seller could not see orders until the event arrived.
- **A seller endpoint in shipping, or shipment state pushed to orders over Kafka.** Either is a better
  fit if the list grows past a page or needs sorting by shipment state. For 20 rows, the per-order
  call that the buyer page already makes (ADR 0011) is enough.
- **Validate keys in orders by sharing the catalog's database.** Couples the services' schemas.
