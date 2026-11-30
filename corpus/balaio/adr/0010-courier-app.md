# 0010 - Courier app: Expo, sandbox GPS and an offline position queue

- Status: proposed
- Date: 2026-11-29
- Numbered 0009 until the M4 merge took 0006.

## Context and problem

Couriers work from a phone. They claim a package, pick it up, ride to the buyer and deliver it, and
the buyer follows the package live (ADR 0009). Phones lose signal mid-route, answers to requests get
lost, apps get closed, and two couriers may tap Claim on the same package. Balaio has no geocoder and
no real couriers, so the position must come from somewhere honest.

## Decision

**React Native with Expo (SDK 58), in `apps/courier`.** Routes use Expo Router (file-based routes in
`src/app`, screens in `src/screens`). The same code builds for iOS, Android and the web. The web build is
not a product surface; it exists so Playwright can drive the app against the compose stack and take
screenshots. The shipping service allows the web build's origin on `/courier/**` through
`SHIPPING_COURIER_CORS_ALLOWED_ORIGIN_PATTERNS` (compose: `http://localhost:*`). Native builds send no
`Origin` and do not need it.

**Session.** The courier signs in with the `ck_test_` key the operator created. The app checks it with
`GET /courier/shipments` before keeping it. Native builds keep it in the keychain or keystore through
`expo-secure-store`. The web build keeps it in memory only, so a reload signs out. Any 401 deletes the
key and returns to sign-in.

**Steps are retried, not guessed.** Claim, pickup, deliver and fail are idempotent on the server: a step
already done returns the current state. When an answer is lost, the app shows the connection message
and leaves the same button active; pressing it again is safe. A `409 shipment-taken` on claim removes the
row and says another courier got it. Any other 409 or 404 reloads the shipment and shows its real state.

**Sandbox GPS, labelled as such.** The app does not read the device location. While a package is
`PICKED_UP`, it records one point every 5 s on a simulated route: from the capital of the destination
state, in a straight line toward a point 1 to 3 km away, about 40 m per point. The direction and length
come from a hash of the shipment id. The step comes from the time since pickup, so reopening the app
continues the route. The screen says "Sandbox GPS · simulated route". To use real GPS, replace the
point source with `expo-location` (foreground, or a background task); the queue below stays as it is.

**Offline position queue.** Points go into AsyncStorage, one list per shipment, and are sent oldest
first, at most 100 per request, which is the server's batch limit:

- A batch leaves storage only after the server accepted it. A lost answer means the same batch is
  sent again, and the server drops the repeats by `recordedAt`.
- No connection, 429 or 5xx: points stay, and the screen counts them ("3 points waiting for connection").
- 404 or 409 (the package was delivered, released or is no longer this courier's): that shipment's
  queue is dropped instead of retried forever.
- 422 drops that batch, because the server would refuse it every time. Points older than 24 h, minus a
  5-minute margin, are dropped before sending for the same reason.
- Storage writes are serialised; sends are not, so recording a point never waits on the network. One
  flush per shipment runs at a time.
- Before Mark delivered or a failure report, the app sends what is queued, so the trail is complete
  before the shipment closes (the server refuses points after that).

## Consequences

- Points are recorded only while the app is open on the shipment screen. A real courier app needs a
  background location task and the OS permission prompts that come with it.
- AsyncStorage is not encrypted. The queue holds coordinates and timestamps, never the key or the address.
- There is no push notification for new packages; the Available list refreshes on focus and on pull.
- The app icon and splash are still Expo's template images; Balaio has no app icon yet.
