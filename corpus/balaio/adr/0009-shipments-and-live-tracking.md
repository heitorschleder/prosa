# 0009 - Shipments, courier claims and live tracking

- Status: proposed
- Date: 2026-11-29
- Numbered 0008 until the M4 merge took 0006; the Flyway migration comments still say 0008.

## Context and problem

A confirmed order holds products from several sellers, each shipping from their own place. A courier
has to pick each package up and deliver it. The buyer wants to follow it live, without an account,
from a link or a code on the package. Couriers work from a phone (the M5 app) that loses signal, and
two couriers may reach for the same package at the same moment.

## Decision

**One shipment per seller package,** created by `services/shipping` from `order.confirmed` (ADR 0008).
Each shipment has a public tracking code: `BL` plus 10 characters from an alphabet without 0/O/1/I,
about 10^15 values, so codes cannot be enumerated.

**Status machine:** `READY_FOR_PICKUP → ASSIGNED → PICKED_UP → DELIVERED | DELIVERY_FAILED`, and
`ASSIGNED → READY_FOR_PICKUP` when a courier gives a package back. Each step is one conditional
`UPDATE … WHERE status = :from AND courier_id = :me`, together with a timeline row:

- A claim is won by exactly one courier. The others get `409 shipment-taken`
  (`CourierFlowTest.parallelClaimsHaveOneWinner`).
- Repeating a step already done returns the current state and writes nothing, so the app can retry a
  request whose answer it lost.
- A shipment assigned to another courier answers `404`, so couriers cannot read each other's routes.
- The list of packages waiting for a courier shows the seller and the destination district, not the
  street or the tracking code. The code follows the package live, so only the courier who claims it
  gets it.

**Positions** come from the courier app while the package is `PICKED_UP`, in batches of up to 100. They
are keyed by the time the device recorded them, `(shipment, recorded_at)`. A resent batch adds nothing,
points that arrive late still sort correctly, and the live position is the newest recorded point, not
the last one received. Points from the future (more than 1 min of clock skew) or older than 24 h are
refused. Balaio never invents positions. GPS is a sandbox feature driven by the client.

**Public view** (`GET /tracking/{code}`, `GET /orders/{order}/shipments`): status, timeline, items,
destination city and state only, and the position while the package is on its way. There is no street,
number or recipient, and no position once the package is delivered, because the last point would be the
buyer's door.

**Live tracking** over a plain WebSocket, `/ws/tracking/{code}`, with no STOMP, so browsers and React
Native use the built-in client:
- On connect: `{"type":"snapshot","shipment":<view>}`. An unknown code closes with `4404`.
- `{"type":"status","shipment":<view>}` on every status change. Each message carries the whole view, so
  a client that missed one is still correct after the next.
- `{"type":"position","position":{…}}` when a newer point arrives.
- After `DELIVERED` or `DELIVERY_FAILED`, the last status message is sent and the socket closes with
  `1000`.

A new connection is registered before the shipment is read for its snapshot. A change that commits
during the handshake is then either in the snapshot or pushed afterwards, never lost. A push can arrive
just before the snapshot; every message carries `updatedAt`, so a client keeps the newest.

Pushes happen after commit (`@TransactionalEventListener(AFTER_COMMIT)`), so nobody sees a change that
rolled back. Each socket is wrapped in a `ConcurrentWebSocketSessionDecorator` (5 s, 64 KiB), so a slow
client is dropped instead of blocking a courier's request.

## Consequences

- **One shipping instance.** Open sockets live in memory in the instance that accepted them. To run
  several instances, publish `TrackingChanged` on a broadcast channel (Redis pub/sub, or a Kafka topic
  with one consumer group per instance), and let each instance push to its own sockets.
- Couriers authenticate with `ck_test_` keys made by the operator (`POST /admin/couriers`). There is no
  courier sign-up or dispatch logic: whoever claims first gets the package.
- A failed delivery is final in this version. Returning goods to the seller and a second attempt are
  out of scope.
- The tracking code is a capability, like the cart and order ids. Anyone who has it sees the city and
  the live position while the package is on its way.
