# 0012 — Publish every port on loopback only

- Status: accepted
- Date: 2026-11-30

## Context and problem

`docker compose up` published the ledger (8410), payments (8411), the merchant dashboard (8412) and
the wallet (8413) on all interfaces. Anyone on the same network as the developer's machine (an
office or café Wi-Fi) could post journal entries to the ledger, which has no authentication, sign
in to the wallet with the sample passwords from the README, or call payments with the sample
merchant key. ADR 0009 already bound Grafana and Prometheus to `127.0.0.1` for the same reason.

## Considered options

1. Keep all interfaces, document the risk.
2. Bind every published port to `127.0.0.1`.
3. Bind to `127.0.0.1` by default with a variable (for example `BIND_ADDRESS`) to open it.

## Decision

Option 2. Every `ports:` entry in `compose.yaml` starts with `127.0.0.1:`. Postgres, Kafka and Tempo
stay unpublished. Nothing needs a host-to-container path from another machine:

- Webhooks go the other way: the payments container calls a receiver on the host through
  `host.docker.internal`, which does not depend on how its own port is published.
- The iOS simulator and the browser run on the same Mac and reach `localhost`. The Android emulator
  reaches the host's loopback through `10.0.2.2`.

Option 3 adds a knob that only matters for one case (the app on a physical phone), and that case
is a local, one-off edit of the binding.

## Consequences

- `docker compose ps` shows `127.0.0.1:<port>` for every published port, and the LAN address of the
  machine refuses connections.
- Trying the Flutter app on a physical phone needs a local change to the wallet's binding (see
  `apps/mobile/README.md`).
- A shared deployment would need real network policy and authentication; this setup is for a
  developer machine with sandbox data.
