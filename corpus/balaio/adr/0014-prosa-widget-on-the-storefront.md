# 0014 - Prosa's support chat on the storefront

- Status: proposed
- Date: 2026-12-01

## Context and problem

Prosa, the support assistant, ships a chat widget for Balaio's buyers: one script tag
(`<script src="http://127.0.0.1:8611/widget/widget.js" defer>`) draws a "Help" launcher and opens the
chat in an iframe on Prosa's origin. Until now the storefront did not carry the tag, and Prosa's demo
added it to the page with Playwright. Balaio also has to run on its own, with no Prosa anywhere.

## Considered options

- **Always embed it, pointing at the default port.** Every storefront without Prosa would request a
  script that never loads.
- **A build-time `NEXT_PUBLIC_` variable.** One image per setup, and changing the address means a rebuild.
- **`PROSA_WIDGET_URL`, read on each request** by the shop layout, as `SHIPPING_PUBLIC_URL` is (ADR 0011).

## Decision

The shop layout reads `PROSA_WIDGET_URL` on each request. Unset or blank means no tag at all.

- `lib/prosa-widget.ts` accepts only an absolute `http:` or `https:` address. Anything else
  (`prosa`, a relative path, `javascript:`) logs a warning naming the variable and gives no tag, so a
  typo cannot break the page.
- The tag is a `next/script` with `afterInteractive`: it loads after hydration, once, and stays loaded
  while the shopper moves between shop pages on client navigation. The loader also refuses to draw a
  second launcher.
- Shop pages only. The seller dashboard is for sellers, and Prosa's widget looks up a buyer's order.
  The loader appends its launcher to `<body>`, outside React, so a client navigation would carry it
  into `/seller`, and so would the Back button after a client navigation from the dashboard into the
  shop. Every link that crosses between the two areas is therefore a plain `<a>`: the header's
  "Seller dashboard", and the dashboard's "Store page", "View in the store" and "Back to the
  storefront". Each crossing is a full page load, in both directions.
- When the widget is on, the shop's content gets extra bottom padding, so the end of a page scrolls
  clear of the fixed launcher on a phone.
- Compose passes `PROSA_WIDGET_URL: ${PROSA_WIDGET_URL:-}`: empty by default. `vitrine` sets it when it
  starts Prosa with Balaio.

## Consequences

- The script at `PROSA_WIDGET_URL` runs as the storefront's own JavaScript. It cannot read the
  httpOnly cart and seller cookies, but it can read and change the page. Point it only at a Prosa you
  run. The chat itself lives in Prosa's iframe, on Prosa's origin.
- Prosa down while the variable is set: the script fails to load, there is no launcher, and the shop
  works as before (e2e `prosa-widget.spec.ts`).
- The address is the one the buyer's browser uses, like `SHIPPING_PUBLIC_URL`. Behind a proxy, set it
  to wherever Prosa's `/widget/` is exposed.
