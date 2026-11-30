# Balaio

A multi-seller marketplace sandbox: sellers list products, shoppers search them, carts check out
through the Vintém payments sandbox, and paid orders ship with live tracking.
Nothing here sells real goods. This repository is a portfolio project.

Status: three services are in place. The catalog has sellers with API keys, products with optimistic
locking, and Portuguese full-text search with filters and facets on OpenSearch. The orders service
has carts, checkout with stock reservations, and payment by card or Pix through the Vintém payments
sandbox, run as a saga that confirms the order or compensates. Stock has a movement ledger. The
shipping service turns paid orders into one shipment per seller. Couriers claim, pick up and deliver
them, and buyers follow them live over a WebSocket. A Next.js web app holds the storefront (search,
cart, checkout, card and Pix payment) and the seller dashboard (products). The courier app (React
Native with Expo) does the courier's side from a phone, with sandbox GPS and an offline queue for
positions.

## Architecture

```
services/catalog   Spring Boot 3.5, Java 21, Postgres 16, Flyway, OpenSearch 2.19
services/orders    Spring Boot 3.5, Java 21, Postgres 16, Flyway, Vintém Java SDK, Kafka producer (outbox)
services/shipping  Spring Boot 3.5, Java 21, Postgres 16, Flyway, Kafka consumer (inbox), WebSocket
apps/courier       React Native, Expo SDK 58, TypeScript: the courier app (ADR 0010)
libs/vintem-sdk    the Vintém SDK, vendored as source (ADR 0004)
libs/reliability   spring-outbox-idempotency-starter, vendored as source (ADR 0008)
apps/web           Next.js 16, React 19, TypeScript: storefront and seller dashboard (ADR 0006)
```

```
operator ──HTTP (admin token)──▶ catalog ──▶ catalog DB (source of truth)
seller   ──HTTP (API key)──────▶    │            └── search_outbox
shopper  ──HTTP──────────────────▶  │                     │
                                    │        indexer (leases rows, bulk, external versions)
                                    └── /search ──▶ OpenSearch alias "products" ◀──┘
```

Postgres holds sellers and products. Every product write also marks the product in `search_outbox`,
in the same transaction. A background indexer reads the current product state and writes it to
OpenSearch, using the product's version as the document version. A slow or repeated batch cannot
overwrite a newer document. When OpenSearch is down, writes and product pages keep working, search
answers 503, and the backlog drains when it comes back.

- [ADR 0001](docs/adr/0001-product-name-and-repo-layout.md): product name and monorepo layout
- [ADR 0002](docs/adr/0002-sellers-products-and-optimistic-locking.md): sellers, API keys, SKUs and `If-Match`
- [ADR 0003](docs/adr/0003-search-projection.md): search as a projection fed by an outbox
- [ADR 0004](docs/adr/0004-vendored-payments-sdk.md): the payments SDK is vendored as source
- [ADR 0005](docs/adr/0005-order-saga.md): checkout as an orchestrated saga with a reconciler
- [ADR 0006](docs/adr/0006-web-app.md): one web app for shoppers and sellers, with the services behind it
- [ADR 0007](docs/adr/0007-inventory-stays-in-orders.md): stock stays in orders, with a movement ledger
- [ADR 0008](docs/adr/0008-order-events-over-kafka.md): order events over Kafka, through a vendored outbox
- [ADR 0009](docs/adr/0009-shipments-and-live-tracking.md): shipments, courier claims and live tracking
- [ADR 0010](docs/adr/0010-courier-app.md): the courier app, sandbox GPS and the offline position queue

### Web app

```
browser ──▶ web (Next.js) ──server components and actions──▶ catalog, orders
              cookies: cart id, seller API key (httpOnly)
```

The browser only talks to the web app. Pages read from the services on the server; every write is a
server action. The seller's API key and the cart id live in httpOnly cookies. Checkout asks for the
delivery address (CEP, state, city, district, street, number), which the orders service requires and
the shipment copies. The pay form keeps an
Idempotency-Key minted on the server, so a double click charges once, and a declined card gives the
form a new key for the next card. A seller's save sends `If-Match` with the version
the page loaded, so an edit made meanwhile in another tab is reported instead of overwritten.

### Orders and payment

```
shopper ──▶ orders ──GET /products/{id}──▶ catalog
              │
              ├── orders DB: carts, orders, stock, reservations, payment attempts
              │
              ├──card authorize/capture/void/refund, Pix charge──▶ Vintém payments (separate repo)
              │◀── webhooks payment.* (optional) ─────────────────┘
              └── reconciler: expires orders, retries captures, polls Pix, finds lost responses
```

Checkout reserves stock in the transaction that creates the order. Paying sends the order to Vintém
with idempotency keys derived from the payment attempt, so a double click, a retried request or a
lost response charges once. Captured or paid → `CONFIRMED`. Declined → pay again with another card.
Unpaid after 15 minutes → `CANCELLED`, stock released, an authorization voided, and a Pix charge paid
later refunded.

### Shipping and tracking

```
orders ──(same transaction as CONFIRMED)──▶ outbox_message ──relay──▶ Kafka balaio.orders.v1
                                                                          │ order.confirmed
shipping ◀── inbox (drops redeliveries) ◀─────────────────────────────────┘
   ├── shipping DB: shipments (one per seller), timeline, couriers, GPS points
   ├── courier ──HTTP (API key)──▶ claim, pick up, positions, deliver
   └── buyer ◀── GET /tracking/{code} and WebSocket /ws/tracking/{code}
```

A paid order queues `order.confirmed` in the transaction that confirms it. The vendored outbox relay
sends the event to Kafka, and shipping creates one shipment per seller with a `BL…` tracking code.
With Kafka down, payment still works and the event waits in the outbox. Couriers claim shipments (one
winner per package), pick them up, send GPS points and deliver. Buyers see the status, the city and
the live position, never the street, over HTTP or a WebSocket that pushes each change after it commits.

A study guide in Portuguese explains each part: [docs/how-it-works.pt-BR.md](docs/how-it-works.pt-BR.md).

## Run locally

Needs Docker. OpenSearch takes about 20 seconds to become healthy on first start.

Payments go to the Vintém sandbox, which runs from its own repository. Start it first if you want to
pay orders; carts and checkout work without it, and payment then answers `503`.

```bash
# in a clone of the vintem repository
docker compose up --build -d          # payments on localhost:8411
```

```bash
docker compose up --build
```

Open the storefront at <http://localhost:8423> (`WEB_PORT`) and the seller dashboard at
<http://localhost:8423/seller>; sign in with a sample seller's key below. The web app is published
on `127.0.0.1` only. The catalog listens on `localhost:8420` (`CATALOG_PORT`), the orders service on
`localhost:8421` (`ORDERS_PORT`) and the shipping service on `localhost:8422` (`SHIPPING_PORT`).
Orders reaches Vintém at `http://host.docker.internal:8411` with Vintém's sample
merchant key; `VINTEM_BASE_URL` and `VINTEM_API_KEY` change them. The sandbox loads a sample
catalog: three sample sellers and 41 sample products, all labeled "(sample)", and one sample courier.
OpenSearch and Kafka are not published to the host.

| Sample seller | API key |
|---|---|
| Casa Aroma (sample) | `bk_test_SampleCasaAromaSandbox0000000001` |
| Oficina Norte (sample) | `bk_test_SampleOficinaNorteSandbox0000002` |
| Fio & Trama (sample) | `bk_test_SampleFioETramaSandbox0000000003` |

| Sample courier | API key |
|---|---|
| João Entregador (sample) | `ck_test_SampleCourierJoaoSandbox00000001` |

The operator token is `sandbox-admin-token`, for all three services. These are sandbox values for a local
stack only. Every sample product has sample stock; the first coffee (`…b200-000000000001`) has 2 units.

### Walkthrough

Search, with a typo and a category filter. The category facet still counts the other categories.

```bash
curl -s 'localhost:8420/search?q=furadera'
curl -s 'localhost:8420/search?q=cafe&category=cozinha&sort=price_asc'
curl -s 'localhost:8420/categories'
curl -s 'localhost:8420/sellers/casa-aroma'
```

List a product as a seller. It starts as a draft, so search does not show it yet.

```bash
KEY='Authorization: Bearer bk_test_SampleCasaAromaSandbox0000000001'
curl -si -X POST localhost:8420/seller/products -H "$KEY" -H 'Content-Type: application/json' \
  -d '{"sku":"CA-COZ-010","title":"Leiteira de inox 1 L","categorySlug":"cozinha","priceMinor":7490,"currency":"BRL"}'
# 201, ETag: "1", Location: /seller/products/<id>
```

Publish it. `PUT` replaces the product and needs the ETag you last read.

```bash
curl -si -X PUT localhost:8420/seller/products/<id> -H "$KEY" -H 'If-Match: "1"' \
  -H 'Content-Type: application/json' \
  -d '{"title":"Leiteira de inox 1 L","categorySlug":"cozinha","priceMinor":7490,"currency":"BRL","status":"ACTIVE"}'
# 200, ETag: "2". Sending If-Match: "1" again now gives 412 version-mismatch.

curl -s 'localhost:8420/search?q=leiteira'      # found within a second
curl -s 'localhost:8420/products/<id>'          # public product page, read from Postgres
```

Create a seller as the operator. The response shows the API key once.

```bash
curl -s -X POST localhost:8420/admin/sellers -H 'Authorization: Bearer sandbox-admin-token' \
  -H 'Content-Type: application/json' -d '{"slug":"nova-loja","name":"Nova Loja"}'
```

### Buy something

Fill a cart and check out (the snippets use `jq`). Checkout reserves the units for 15 minutes.

```bash
CART=$(curl -s -X POST localhost:8421/carts | jq -r .id)
curl -s -X PUT localhost:8421/carts/$CART/items/00000000-0000-4000-b200-000000000002 \
  -H 'Content-Type: application/json' -d '{"quantity": 2}'
ORDER=$(curl -s -X POST localhost:8421/carts/$CART/checkout -H 'Content-Type: application/json' \
  -d '{"buyer": {"name": "Ana Lima", "email": "ana@example.com"},
       "shippingAddress": {"street": "Rua das Flores", "number": "120", "district": "Centro",
                           "city": "Curitiba", "state": "PR", "postalCode": "80010-000"}}' | jq -r .id)
# 201, status AWAITING_PAYMENT, totalMinor 4980. Checking out again returns the same order (200).
```

Pay by card. Vintém's sandbox declines numbers ending in `0005`; pay again with a new key.

```bash
CARD='"card": {"number": "4000000000070005", "expMonth": 12, "expYear": 2030, "cvc": "123", "holderName": "Ana Lima"}'
curl -s -X POST localhost:8421/orders/$ORDER/payments -H 'Idempotency-Key: try-1' \
  -H 'Content-Type: application/json' -d "{\"method\": \"CARD\", $CARD}"
# 402 payment-declined (do_not_honor); the order is AWAITING_PAYMENT again
CARD='"card": {"number": "4111111111111111", "expMonth": 12, "expYear": 2030, "cvc": "123", "holderName": "Ana Lima"}'
curl -s -X POST localhost:8421/orders/$ORDER/payments -H 'Idempotency-Key: try-2' \
  -H 'Content-Type: application/json' -d "{\"method\": \"CARD\", $CARD}"
# 200, status CONFIRMED. Sending try-2 again returns the same result and charges nothing more.
```

Pay by Pix, on a second order (`ORDER2`, made the same way): the response is `202` with the BR Code in `payment.pix.copyPaste`. Play the payer's bank
on Vintém, and the order is `CONFIRMED` within about 5 seconds (the reconciler polls the charge).

```bash
curl -s -X POST localhost:8421/orders/$ORDER2/payments -H 'Idempotency-Key: pix-1' \
  -H 'Content-Type: application/json' -d '{"method": "PIX"}'
TXID=$(curl -s 'localhost:8411/payments?limit=1' \
  -H 'Authorization: Bearer vk_test_SamplePadariaCentralSandbox00001' | jq -r '.data[0].pix.txid')
curl -s -X POST localhost:8411/sandbox/pix/$TXID/pay
curl -s localhost:8421/orders/$ORDER2
```

To confirm within a second instead, register Balaio as a webhook endpoint on Vintém and start orders
with the secret the response shows once:

```bash
curl -s -X POST localhost:8411/webhook-endpoints \
  -H 'Authorization: Bearer vk_test_SamplePadariaCentralSandbox00001' \
  -H 'Content-Type: application/json' -d '{"url": "http://host.docker.internal:8421/webhooks/vintem"}'
VINTEM_WEBHOOK_SECRET=whsec_... docker compose up -d orders
```

Stop Vintém's `payments` container and pay: the answer is `503 payment-unavailable` with
`Retry-After`, the stock stays reserved, and the same request after Vintém is back confirms the order
with one charge.

### Ship and track it

Within a second of payment, the order has one shipment per seller:

```bash
curl -s localhost:8422/orders/$ORDER/shipments
# [{"trackingCode": "BLKXURZSEVBK", "sellerName": "Casa Aroma (sample)", "status": "READY_FOR_PICKUP"}]
CODE=$(curl -s localhost:8422/orders/$ORDER/shipments | jq -r '.[0].trackingCode')
```

Follow it live with any WebSocket client, for example `websocat ws://localhost:8422/ws/tracking/$CODE`.
The first message is a snapshot, then every change arrives as it happens. Act as the sample courier in
another terminal. The available list shows the seller and the district, not the tracking code: only
the courier who claims a package gets its code and address. On a fresh stack, the first package from
that seller is yours:

```bash
K='Authorization: Bearer ck_test_SampleCourierJoaoSandbox00000001'
SELLER=$(curl -s localhost:8422/orders/$ORDER/shipments | jq -r '.[0].sellerName')
ID=$(curl -s -H "$K" localhost:8422/courier/shipments/available | jq -r --arg s "$SELLER" 'map(select(.sellerName == $s))[0].id')
curl -s -X POST -H "$K" localhost:8422/courier/shipments/$ID/claim     # ASSIGNED, with trackingCode and address; a second courier gets 409
curl -s -X POST -H "$K" localhost:8422/courier/shipments/$ID/pickup    # PICKED_UP
curl -s -X POST -H "$K" -H 'Content-Type: application/json' localhost:8422/courier/shipments/$ID/positions \
  -d "{\"positions\": [{\"lat\": -25.4284, \"lng\": -49.2733, \"recordedAt\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}]}"
curl -s localhost:8422/tracking/$CODE                                  # status, city, live position; no street
curl -s -X POST -H "$K" localhost:8422/courier/shipments/$ID/deliver   # DELIVERED; the socket closes
```

Run `docker compose stop kafka` and pay another order: it is `CONFIRMED`, and its event waits in the
orders outbox. After `docker compose start kafka`, its shipments appear within seconds.

The broker keeps its topics and consumer offsets in the `kafka-data` volume, so `docker compose down`
and `up` do not lose an event that shipping has not read yet. `scripts/check-kafka-durability.sh`
checks this: it writes a record, recreates the broker container and expects the record to be there.

### The courier app

[`apps/courier`](apps/courier/README.md) does the same steps from a phone. Start it with
`cd apps/courier && npm ci && npm start` (Node 22.13+), open it in a simulator or the browser, and sign
in with the sample courier key. Claim the package in Available, confirm pickup, and the app sends a
sandbox GPS point every 5 seconds. The tracking socket above receives each one. Points recorded
without a connection wait on the phone and go out when it is back.

### Stock

Receive or write off units with an adjustment. Adjustments add to what checkouts left, so they never
overwrite reserved units. The same `Idempotency-Key` applies once:

```bash
P=00000000-0000-4000-b200-000000000001; A='Authorization: Bearer sandbox-admin-token'
curl -s -X POST localhost:8421/admin/stock/$P/adjustments -H "$A" -H 'Idempotency-Key: restock-1' \
  -H 'Content-Type: application/json' -d '{"delta": 10, "reason": "received from supplier"}'
curl -s localhost:8421/admin/stock/$P -H "$A"   # available, reserved, sold and the latest movements
```

A write-off larger than the available units answers `409 insufficient-stock`. `PUT /admin/stock/{id}`
with `{"available": n}` sets the count outright, for a first load or a recount.

### API

Catalog (`:8420`):

| Method and path | Who | What |
|---|---|---|
| `GET /search` | anyone | `q`, `category`, `seller`, `minPrice`, `maxPrice`, `sort` (`relevance`, `price_asc`, `price_desc`, `newest`), `page`, `size` (1 to 50) |
| `GET /products/{id}` | anyone | Active products only |
| `GET /categories` | anyone | |
| `GET /sellers/{slug}` | anyone | Name and active product count |
| `GET /seller/me` | seller | The key's own seller: id, slug, name, active product count |
| `POST /seller/products` | seller | `409 duplicate-sku` names the existing product |
| `GET /seller/products` | seller | `status`, `page`, `size` |
| `GET /seller/products/{id}` | seller | Returns an `ETag` |
| `PUT /seller/products/{id}` | seller | Needs `If-Match`; the SKU cannot change; omitting `status` keeps it |
| `POST /admin/sellers` | operator | 404 when no operator token is configured |

Orders (`:8421`). Cart and order ids are unguessable UUIDs; whoever holds one can use it (no shopper
accounts yet).

| Method and path | What |
|---|---|
| `POST /carts` | New empty cart |
| `GET /carts/{id}` | Items with current catalog prices; a product no longer for sale shows `available: false` |
| `PUT /carts/{id}/items/{productId}` | `{"quantity": 1..10}` sets the quantity; up to 30 products |
| `DELETE /carts/{id}/items/{productId}` | |
| `POST /carts/{id}/checkout` | `{"buyer": {"name", "email"}, "shippingAddress": {"recipient"?, "street", "number", "complement"?, "district", "city", "state" (UF), "postalCode" (CEP)}}`; `409 out-of-stock` names what is short and reserves nothing |
| `GET /orders/{id}` | Status, shipping address, lines at checkout prices, current payment, `expiresAt` while unpaid |
| `POST /orders/{id}/payments` | Needs `Idempotency-Key`. `{"method": "PIX"}` or `{"method": "CARD", "card": {...}}`. 200 paid, 202 pending, 402 declined, 409 when the order or this payment ended unpaid, 503 retry with the same key |
| `POST /orders/{id}/cancel` | Unpaid orders; `409` while a card payment is in progress |
| `POST /webhooks/vintem` | Vintém payment events; 404 unless `VINTEM_WEBHOOK_SECRET` is set |
| `PUT /admin/stock/{productId}` | Operator: `{"available": n}` (first load or recount) |
| `POST /admin/stock/{productId}/adjustments` | Operator, needs `Idempotency-Key`: `{"delta": ±n, "reason"}`; `409 insufficient-stock` |
| `GET /admin/stock/{productId}` | Operator: available, reserved, sold, latest 50 movements |

Shipping (`:8422`). Tracking codes and order ids are capabilities, like cart ids.

| Method and path | Who | What |
|---|---|---|
| `GET /orders/{orderId}/shipments` | anyone | Tracking code, seller and status per package; empty until the event arrives |
| `GET /tracking/{code}` | anyone | Status, timeline, items, destination city and state, position while on the way |
| `WS /ws/tracking/{code}` | anyone | `snapshot`, then `status` and `position` messages; closes `1000` when finished, `4404` for an unknown code |
| `GET /courier/shipments/available` | courier | Packages waiting for a courier, oldest first (`limit` 1 to 100) |
| `GET /courier/shipments` | courier | My assigned and picked-up packages, with the full address |
| `GET /courier/shipments/{id}` | courier | One of mine |
| `POST /courier/shipments/{id}/claim` | courier | `409 shipment-taken` if another courier won |
| `POST /courier/shipments/{id}/release` | courier | Give it back before pickup |
| `POST /courier/shipments/{id}/pickup` / `deliver` | courier | Repeating a step returns the current state |
| `POST /courier/shipments/{id}/fail` | courier | `{"reason": "RECIPIENT_ABSENT" \| "ADDRESS_NOT_FOUND" \| "REFUSED" \| "DAMAGED"}` |
| `POST /courier/shipments/{id}/positions` | courier | `{"positions": [{"lat", "lng", "recordedAt", "accuracyM"?}]}`, 1 to 100, only after pickup; resends are deduplicated |
| `POST /admin/couriers` | operator | `{"name"}`; the key is shown once |

Errors are RFC 7807 `application/problem+json` with `type` `https://balaio.dev/problems/<slug>`.
Prices are integer cents (`priceMinor`) in BRL.

## Tests

```bash
./gradlew build
```

Integration tests start Postgres 16, OpenSearch 2.19 and Kafka 3.9 with Testcontainers, so Docker must be running.
The orders tests run against in-memory fakes of the catalog and of Vintém that can fail on purpose
(down, lost responses, failing captures).
They cover tenancy (a seller cannot read or edit another seller's product), parallel edits with the
same `If-Match` (one wins, nine get 412), an edit landing while the indexer is mid-batch, stale
versions arriving after newer ones, OpenSearch being unreachable, and an index rebuilt from Postgres.
For orders: ten parallel checkouts for three units (three win, stock ends at zero), a double click on
pay (one charge, one capture), a lost authorization response found again by the reconciler, a failed
capture retried, a Pix charge paid after cancellation and refunded, and duplicate or forged webhooks.
Stock: the ledger of an order's life, replayed and refused adjustments, and one `order.confirmed` per
paid order on a real Kafka. For shipping: redelivered and malformed events, eight couriers claiming
one package (one wins), resent and out-of-order GPS batches, the public view hiding the address, and
the WebSocket feed from snapshot to the close after delivery.

The courier app has its own checks, run from `apps/courier`: `npm run lint && npm run typecheck && npm test`
(Jest screen tests with a fake API, plus the position queue offline, after a restart and with lost
answers), and `npm run e2e`, which drives the web build against compose (see its README).

Web app (`apps/web`, Node 20):

```bash
cd apps/web
npm ci
npm run lint && npm run typecheck && npm test   # unit tests: money, search URLs, cart, payment keys, forms
npm run dev                                     # on :8423, against the services from docker compose
npx playwright install chromium                 # once
npx playwright test                             # e2e against `docker compose up` (stop npm run dev first)
SCREENSHOTS=1 npx playwright test screenshots   # every screen at 390 and 1440 px into e2e/screenshots/
```

The e2e tests create their own sellers, products and stock through the services, so they run on the
sample data without touching it. They cover search with facets, an unknown product, checkout refused
for lack of stock, the seller sign-in, a duplicate SKU and an edit made in another tab (412). With the
Vintém sandbox running they also pay: a declined card and then a good one on the same page (one
order confirmed), and Pix paid by the sandbox bank. Without Vintém those two are skipped with a reason.

## Decisions

See [`docs/adr/`](docs/adr/).

---

Built with AI under the direction and review of Heitor Schleder.
