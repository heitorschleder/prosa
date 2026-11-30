# 0006 - One web app for shoppers and sellers, with the services behind it

- Status: proposed
- Date: 2026-11-29

## Context and problem

Shoppers need a storefront (search, product pages, cart, checkout, payment) and sellers need a
dashboard (list, create, edit and publish products). The catalog and orders services already expose
everything as JSON over HTTP. Seller API keys are secrets, card numbers must not be kept anywhere,
and payment retries must never charge twice. There are no shopper accounts.

## Considered options

- **Two Next.js apps** (storefront, dashboard): two builds, two copies of the design tokens and
  client, for screens that share the same catalog and look.
- **A single-page app calling the services from the browser**: the seller key would live in browser
  storage, and both services would need CORS.
- **One Next.js app; the browser only talks to it.** Server components read the services, server
  actions do every write.

## Decision

One app, `apps/web`, with two areas: the storefront at `/` and the seller dashboard at `/seller`.

- The browser never calls catalog or orders. Server code does, with `CATALOG_URL` and `ORDERS_URL`.
  Neither service is exposed to the browser for this app, and no CORS is needed.
- The seller key is kept in an httpOnly, `SameSite=Strict` cookie scoped to `/seller`, checked at
  sign-in against `GET /seller/me` (added to catalog for this). A key the catalog rejects ends the
  session.
- The cart id lives in an httpOnly cookie. A cart the service no longer knows, or one already checked
  out, is replaced by a new one on the next add.
- The order page mints a payment Idempotency-Key when it renders and keeps it in the form's action
  state. A double click or a resend sends the same key, so the orders service charges at most once.
  A decline (or any answer that ends that payment) hands the form a new key for the next card. When
  no answer comes back (timeout, 503), the order is already `PAYMENT_PENDING`: the page shows that the
  result is pending and refreshes, and the orders service refuses a second payment until its
  reconciler settles the first. Card fields go to the orders service and are not logged or stored by
  the app.
- The cart cookie keeps pointing at the cart after checkout, so the cart page links back to an
  unpaid order; the order page also shows the full order number with a copy button.
- A seller saves with `If-Match` set to the version the edit page loaded. A 412 is shown as "changed
  since you opened it", and nothing is overwritten.

## Consequences

- Secrets and card data stay on the server side of the app; scripts in the page cannot read them.
- Pages work without client JavaScript except the Pix auto-refresh, the copy button and the
  card/Pix switch.
- Ids from the URL are checked to be UUIDs before they go into a service URL.
- Every page render is a server round trip to the services. That is fine for a sandbox; a public
  storefront would cache search and product pages.
- Not in this change: a seller view of orders and stock (orders has no seller-authenticated API yet,
  and stock and shipments arrive with M3), shipment tracking on the order page, and product photos
  (the catalog has none).

*Update (M3 merge): stock and shipments have arrived, and checkout now asks for the delivery address,
which the orders service requires.*
