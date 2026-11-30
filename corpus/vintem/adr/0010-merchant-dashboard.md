# 0010 - Merchant dashboard as a backend-for-frontend

- Status: proposed
- Date: 2026-11-29

## Context and problem

Merchants need a web dashboard for their payments, refunds, API keys and webhook log. The payments
API authenticates with secret API keys (ADR 0006). There are no dashboard users or passwords yet,
and a browser must never hold a key that can move money: any script injected into the page could
read it.

## Considered options

1. A single-page app that calls the payments API from the browser with the key. Needs CORS on the
   payments service and puts the key in browser memory or storage.
2. Dashboard user accounts (email and password or SSO) in a new service, with the dashboard acting
   for the merchant through its own credential.
3. A Next.js server that holds the key in an `httpOnly` cookie and is the only caller of the
   payments API.

## Decision

Option 3, as a sandbox shortcut toward option 2.

- `apps/dashboard` is a Next.js App Router app. Pages are server components and every change is a
  server action. The browser receives HTML and action results, never the key.
- Sign-in takes an API key, checks it with `GET /merchant` and stores it in the `vintem_session`
  cookie: `httpOnly`, `SameSite=Strict`, 8 hours, `Secure` when `DASHBOARD_COOKIE_SECURE=true`.
  Server actions also check the request origin (Next.js does this by default).
- A `401` from the payments API ends the session. A page cannot change cookies while it renders,
  so it redirects to `/session/end`, a route handler that deletes the cookie and opens the sign-in
  page with a reason.
- Each payment form (capture, void, refund) carries an idempotency key generated when the page is
  rendered. A double click, a resubmitted form or a retried request sends the same key, and the
  payments API applies the operation once. Reloading the page makes new keys, which is the intent:
  a new page is a new request. The dashboard does not check refund amounts first; the API does, and
  a pre-check would turn a replayed refund into an error although the money moved.
- New API keys and webhook signing secrets appear only in the result of the action that created
  them. They never go into a URL, a redirect or a log.
- `GET /merchant` was added to the payments API: the merchant's name and the id of the key used,
  so the dashboard can mark the key the session runs on and sign out when it is revoked.
- Styling is plain CSS Modules on CSS custom properties (`app/tokens.css`), with no UI library. The
  tokens are the start of the design system that S3 extracts.

## Consequences

- Any of the merchant's keys can open the dashboard, with full access. Production needs option 2:
  dashboard users with roles, and the dashboard calling the API with a credential scoped to them.
- The key sits in a cookie on the merchant's machine. `httpOnly` and `SameSite=Strict` keep it from
  scripts and other sites, but anyone with access to the browser profile can read it.
- No payments call leaves the browser, so the payments service needs no CORS and keeps one
  authentication path.
- The dashboard is a server: it runs as its own container (`dashboard`, port 8412) and needs
  `PAYMENTS_BASE_URL`.
