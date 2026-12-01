# 0011 - Buyer tracking on the order page

- Status: proposed
- Date: 2026-11-30

## Context and problem

After payment, the order page said "Paid by card" and nothing else. The buyer could only follow a
package with `curl` or a WebSocket client (ADR 0009). The page should show where each seller's
package is, live, and the delivery address the buyer gave at checkout.

ADR 0006 says the browser only talks to the web app. Next.js route handlers cannot proxy a WebSocket,
so a live feed through the web app would mean a second server process or Server-Sent Events relayed
by a socket the server keeps open per viewer.

## Considered options

- **Poll the web app** every few seconds: simple, but a position every 5 s from the courier would show
  late, and every open order page costs a shipping read per interval.
- **Relay the socket as Server-Sent Events** from a route handler: keeps ADR 0006 whole, but adds a
  long-lived connection per viewer on the web server, and the web app's health then depends on it.
- **The browser opens shipping's public socket directly.** ADR 0009 designed `/ws/tracking/{code}` for
  browsers and React Native: plain WebSocket, no credentials, the tracking code is the capability, and
  the view never holds the street or the recipient.

## Decision

The browser opens `ws://<shipping>/ws/tracking/{code}` itself. This is the one exception to ADR 0006,
and it adds no new capability: the codes come from the order page, which the order id already unlocks.

- The order page reads the shipments on the server (`GET /orders/{id}/shipments`, then
  `GET /tracking/{code}` each) and renders them, so the page is complete without JavaScript and the
  socket only has to bring changes.
- The browser's shipping address comes from `SHIPPING_PUBLIC_URL`, read on each request and passed to
  the client component, not a `NEXT_PUBLIC_` variable baked into the build. Server reads use
  `SHIPPING_URL`.
- Every message carries `updatedAt` (positions carry `recordedAt`), and the client keeps the newest.
  A push that lands before the snapshot, or a slow poll answered after a push, cannot move the page
  backwards. That logic lives in `lib/tracking.ts`, without React, and is unit-tested.
- A dropped socket reconnects after 1, 2, 4 … 30 s. From the third failed connection in a row the page
  also polls `GET /api/tracking/{code}` (a route handler that reads shipping on the server) every 10 s,
  and says so. Polling stops when the socket delivers a message again. A close with `4404` (unknown
  code), a poll answered with 404, or a package that is delivered or failed, ends tracking.
- Confirmed but no shipments yet (the event is still on its way through Kafka): the page says it is
  preparing the shipment and refreshes until they appear. Shipping down: the rest of the order page
  renders, with a notice that tracking is unavailable. The Delivery section is streamed behind a
  Suspense boundary, so a slow shipping service delays only that section, not the payment and lines.
- The polling route returns only the buyer's fields (code, status, seller, city and state, items,
  timeline, position, `updatedAt`), copied field by field, so a field shipping adds later does not reach
  the browser by accident.
- The order page shows the full delivery address. The public tracking view still never does.

## Consequences

- Shipping's port has to be reachable from the buyer's browser. In compose it is published on the
  host already; behind a proxy, `SHIPPING_PUBLIC_URL` points at wherever `/ws/tracking` is exposed (a path prefix
  such as `https://host/shipping` is kept).
- Shipping accepts socket connections from any origin (`shipping.tracking.allowed-origins`, default
  `*`). That is intended for a capability URL with public, read-only data; restrict it in a deployment
  that knows its origins.
- The web container now starts after shipping is healthy.
- Reconnects and polling keep running while the tab is hidden. At most one request every 10 seconds
  per open package is accepted for a sandbox; a deployment with many idle tabs could pause them on
  `visibilitychange`.
