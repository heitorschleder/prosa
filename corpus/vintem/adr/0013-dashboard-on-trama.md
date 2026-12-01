# 0013 — The dashboard uses Trama, and two read endpoints feed its summary and timeline

- Status: accepted
- Date: 2026-11-30

## Context and problem

The merchant dashboard carried its own copies of the components that were later extracted into
Trama, the portfolio's shared React kit (S3). The owner also asked for richer interfaces: icons,
a recognizable identity, summary figures from real data and status timelines (portfolio design
rules, "Visual richness"). Two of those needed data the payments API did not give: figures for a
period, and the dates of each capture, Pix settlement and refund of a payment.

## Decision

- **Trama 0.2.0 as a vendored tarball** (`apps/dashboard/vendor/`), installed with `file:`, the same
  way Prosa uses it. Trama is private and unpublished, so a tarball is the only way to install it
  in Docker and CI without credentials. `lucide-react` is pinned to Trama's exact version so npm
  installs one copy. The dashboard's own component copies, tokens and money helpers are gone.
  Product-specific pieces stay here: the Vintém mark (`components/VintemMark.tsx`), the method label,
  the timeline.
- **`GET /payments/summary?from=&to=&currency=`** counts the merchant's payments created in
  `[from, to)` (all, approved cards, declined cards) and sums the operations that *succeeded* in it
  (captures and Pix settlements as volume, refunds). Counting by creation time and money by
  completion time means a payment authorized yesterday and captured today is in today's volume,
  which is what a merchant reconciling their day expects. The window is capped at 31 days so the
  query stays cheap, and a partial index on `payment_operation (completed_at) WHERE status =
  'SUCCEEDED'` (V8) keeps the money query to the window's operations instead of every payment the
  merchant ever had. The dashboard labels the volume "Received today" (card captures and Pix
  payments), since Pix is paid, not captured.
- **"Today" is the merchant's day** in `DASHBOARD_TIME_ZONE` (default `America/Sao_Paulo`), the zone
  every date on the dashboard is already shown in. The dashboard computes midnight there and sends
  it as `from`; the API stays time-zone free.
- **`GET /payments/{id}/operations`** lists a payment's operations, oldest first. The timeline is
  built from the payment and its operations in `lib/timeline.ts`. Card authorization is synchronous,
  so it shares the creation time; a void has no operation and is dated by the payment's last update.
  Operations are not added to `PaymentResponse`, which is also the webhook payload.
- **Figures and history are secondary on their pages.** If either call fails, the page says so in a
  notice and still shows the payments list or the payment and its actions.

## Consequences

- A Trama change reaches the dashboard only when someone runs `npm run vendor -- ../vintem/apps/dashboard`
  in Trama and commits the new tarball. That is deliberate: the dashboard is tested against the exact
  kit it ships with.
- This branch vendors Trama from its `u1-kit-components` branch (trama#2), which was not merged when
  the dashboard moved. If Trama changes before it merges, re-vendor.
- The approval rate is card-only. Pix has no approval step; an unpaid charge just expires.
