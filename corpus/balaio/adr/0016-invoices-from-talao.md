# 0016 - Invoices from Talão: a consumer in orders, one invoice per seller package

- Status: proposed
- Date: 2026-12-01

## Context and problem

A Brazilian sale needs an invoice (NF-e). In a marketplace where each seller sells its own goods
(3P), each seller invoices its own part of the order, so an order with two sellers needs two
invoices. Talão, a separate sandbox in its own repository, plays the issuing system and the tax
authority: it registers issuers by CNPJ, numbers invoices per issuer and series, authorizes or
rejects them, and serves their XML. It has no fiscal value.

An invoice needs the buyer's CPF, the seller's tax data (CNPJ, state registration, state, tax
regime), and per item an NCM (tax classification) and a CFOP (kind of operation). Balaio had none of
these: checkout took a name and an e-mail, sellers had a name, products had a category.

The questions: where the code that calls Talão lives, when it runs, and how it avoids issuing the
same invoice twice.

## Considered options

1. **A synchronous call when the order is confirmed.** The saga calls Talão before or after it
   commits the confirmation. Before: Talão being down blocks a paid order. After: a crash between
   the commit and the call loses the invoice, the problem the outbox solves for shipping (ADR 0008).
2. **A new `invoicing` service consuming `order.confirmed`.** Clean ownership, but the event would
   need the buyer's CPF, prices and categories, and the CPF would then sit in Kafka's log. Or the
   service would call orders back for every order. Both add a service for one consumer.
3. **A consumer inside orders, in its own consumer group.** Orders already has the buyer, the lines,
   their prices and the address in its database. It reads its own topic and takes only the order id
   from the event.

## Decision

Option 3: package `dev.balaio.orders.invoice`, consumer group `invoicing` on `balaio.orders.v1`.

- **Confirmation never waits on Talão.** Talão down delays invoices, never orders. The consumer uses
  shipping's error policy: a malformed event is logged and skipped, anything else (Talão down or
  answering 5xx, the database down) is retried every 2 s without limit.
- **The CPF never goes on Kafka.** The event is unchanged; the consumer reads the order from the
  orders database.
- **One invoice per seller package, in the seller's name.** The issuer data lives in orders'
  `seller_fiscal_profile`, seeded for the three sample sellers. A seller without a profile gets
  `SKIPPED` with reason `SELLER_NOT_SET_UP`. The seller is registered in Talão the first time it
  issues, and the Talão issuer id is stored in `talao_issuer_id`. If Talão answers 409 (the CNPJ is
  already there because Talão kept it while Balaio's database was reset), the issuer is looked up
  by CNPJ.
- **NCM by category.** Checkout copies the product's category onto `order_line.category_slug`, and a
  fixed table maps the eight sample categories to an NCM. A line without one (an unknown category,
  or an order placed before this change) makes the seller's invoice `SKIPPED` with `NO_NCM`.
- **CFOP** `5102` when the seller's state is the delivery state, `6102` otherwise. Series 1, no
  discount.
- **Idempotency.** `order_invoice` has the primary key `(order_id, seller_id)`, and a row that exists
  is never issued again. The Talão call sends `Idempotency-Key: <orderId>`; Talão scopes keys per
  issuer, and the issuer is the seller, so the key is unique per invoice. If the process dies after
  Talão answered and before the row is stored, the redelivered event gets the same invoice back.
- **Errors that cannot succeed are stored.** A 4xx problem from Talão (other than the 409 above) is
  stored as `FAILED` with Talão's `detail`. Only an `application/problem+json` whose `type` starts
  with `https://talao.dev/problems/` counts: any other 4xx (a `TALAO_URL` pointing at another
  service, say) is retried like Talão being down. A rejection by the sandbox tax authority is stored
  as `REJECTED` with `"<code>: <reason>"`, with its number and access key. An invoice Talão returns
  in any other status (a replay of one cancelled in Talão since) is stored as `FAILED` with
  `Talão returned the invoice as <status>`, keeping its id, number and access key.
- **Talão's 60-character limits.** The recipient's name and each SKU (the catalog allows 64) are cut
  to 60 UTF-16 characters, Talão's count, one less when the cut would split an emoji.
- **The buyer's CPF** is `buyer.taxId` in the checkout API: optional, so older clients keep working;
  when present it must have the right shape and check digits (422 `validation` otherwise), and it is
  stored as 11 digits in `customer_order.buyer_tax_id`. An order without it gets `SKIPPED` with
  `NO_TAX_ID`. The web checkout asks for it and requires it. `GET /orders/{id}` never returns it.
- **Off when `TALAO_URL` is empty** (the default): no consumer, no XML endpoint, and
  `GET /orders/{id}` has no `invoices` field. With it set, a confirmed order lists one invoice per
  seller, `PENDING` until its row exists, or `SKIPPED` / `NO_TAX_ID` from the start when the order
  has no CPF (what the consumer would store).
- **The XML goes through orders.** `GET /orders/{id}/invoices/{sellerId}/xml` fetches it from Talão
  for an invoice of that order (404 otherwise, 503 when Talão is down). The web app serves it as a
  download named `nfe-<access key>.xml`. Like the order itself, the order id is the capability.

## Consequences

- Orders now depends on Talão at runtime when invoicing is on, but only through the consumer and the
  XML endpoint. Checkout, payment and shipping work the same with Talão down.
- A row is final. An invoice `FAILED` because of a bug in the request stays failed after the fix;
  re-issuing means deleting the row by hand. The same holds for `SKIPPED` invoices of orders paid
  before a seller got a profile.
- If Talão's database is reset while Balaio's is not, the stored `talao_issuer_id` points at
  nothing and `POST /invoices` answers 404 (its only 404). Orders then registers the seller again,
  stores the new id and issues under it, so the reset costs one extra call, not failed invoices.
  Numbering restarts at 1 for that seller, which is what a fresh Talão would do anyway.
- Simplified for the sandbox: the NCM is per category, not per product; fiscal profiles sit in the
  orders database and only the sample sellers have one (a seller settings page would own them);
  the Talão issuer id is cached in orders; there is no cancellation or correction letter.
- Turning `TALAO_URL` on for the first time starts the `invoicing` group at the earliest offset
  Kafka still keeps (7 days by default). Confirmed orders older than that never reach the consumer:
  without a CPF they show `SKIPPED` anyway, with one they stay `PENDING`. Orders has no record of
  when invoicing was turned on or of the topic's retention, so it cannot tell those apart from an
  invoice still in flight; in the sandbox they stay `PENDING`. A backfill would call the issuer for
  each such order (it only issues what has no row yet).
- No inbox for this consumer: the `(order_id, seller_id)` key plays that role, and Talão's
  idempotency covers the gap between its answer and the insert.
- The order page shows the invoices below the delivery section, refreshing while one is `PENDING`.
