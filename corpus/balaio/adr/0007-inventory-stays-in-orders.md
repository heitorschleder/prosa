# 0007 - Stock stays in the orders service, with a movement ledger

- Status: proposed
- Date: 2026-11-29
- Numbered 0006 until the M4 merge took 0006; the Flyway migration comments still say 0006.

## Context and problem

ADR 0005 kept stock and reservations in the orders database "for now" and expected the inventory item
(M3) to move them into a service of their own. M3 also needs an inventory that an operator can run:
receiving goods, writing off damaged units, and seeing why a number changed.

The only stock operation so far was `PUT /admin/stock/{product}` with an absolute number. An absolute
set races with checkouts. Say the operator reads 10 units and receives 5 more, while a checkout takes 2.
Sending `15` wipes out the 2 reserved units, and the product can then oversell.

## Considered options

- **An inventory service with its own database.** Checkout would call it to reserve, with an
  idempotency key per order, and orders would commit or release the reservation later. The reservation
  stops being atomic with the order, so a crash between the two leaves either an order with no stock
  or stock held by no order. Fixing that takes a TTL on the inventory side, and that TTL must never
  expire before the order's 15-minute payment window, or a paid order loses its units. That is a second
  saga, built to solve a scaling problem Balaio does not have.
- **Keep stock in orders, add a ledger and delta adjustments.** Checkout keeps reserving in the
  transaction that creates the order.

## Decision

Stock stays in the orders database. Two changes:

1. **`stock_movement` ledger.** Each change to `stock.available` writes one row in the same
   transaction, with its kind (`SET`, `ADJUSTED`, `RESERVED`, `RELEASED`, `SOLD`), the delta, the
   available count after it, and the order or the operator's reason. A sale moves reserved units out
   without changing `available`, so a `SOLD` row has delta 0. `GET /admin/stock/{product}` shows
   available, reserved and sold units and the latest 50 movements.
2. **Delta adjustments.** `POST /admin/stock/{product}/adjustments` with `{"delta": 5, "reason": …}` and
   an `Idempotency-Key`. It is one conditional `UPDATE … available + :delta WHERE available + :delta >= 0`,
   so it adds to whatever checkouts left. A write-off can never touch reserved units: it is refused with
   `409 insufficient-stock`. The key runs through the vendored starter's `Idempotency` (ADR 0008). A retry
   applies once, and a refused request leaves the key unused. `PUT` stays for first loads and recounts,
   and the ledger records it as `SET`.

## Consequences

- Checkout keeps its guarantee: parallel checkouts cannot oversell (`CheckoutConcurrencyTest`), and a
  reservation exists exactly when its order does.
- Stock answers "why is this 7?" from the ledger (`StockLedgerTest.ledgerFollowsAnOrder`).
- Stock and orders scale together. Splitting becomes worth its cost when a second writer of stock
  appears, such as a warehouse feed or a seller-managed inventory with its own lifecycle. At that point
  the ledger's movement kinds become the events the new service publishes.
- Sellers cannot manage their own stock yet. Their keys live in the catalog. The seller dashboard (M4)
  decides how orders checks a seller key.
