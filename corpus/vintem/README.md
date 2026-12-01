# Vintém

A payments sandbox for Brazilian merchants: double-entry ledger, Pix and card flows, merchant API and
a digital account app. Nothing here moves real money. This repository is a portfolio project.

Status: the ledger and payments services are in place, with merchants and API keys, signed
webhooks, card antifraud rules, tracing and metrics, a documented load test and a merchant
dashboard. The digital account is in place too: a wallet service (sign-in, balance, statement, Pix
between account holders) and a Flutter app.

## Demo

Recorded by Playwright against `docker compose up`, with sample data created through the APIs.

The merchant dashboard: sign in with an API key, the payments list with today's figures, a
R$ 20,00 refund on a captured card payment that shows up in its history, and a new API key shown once.

![Merchant dashboard: payments list, a partial refund and a new API key](docs/images/demo-dashboard.gif)

The wallet app (Flutter web build at 390 px): Ana sends R$ 12,34 to Bruno by email key through the
three Pix steps, sees the receipt, the new line on home, then her statement and Pix keys tabs.

<img src="docs/images/demo-wallet.gif" width="390" alt="Wallet app: sign in, send Pix by key, receipt, statement and Pix keys">

To record them again, with the stack up and ffmpeg installed: `npm run demo` in `apps/dashboard`
and in `apps/mobile/e2e` (see its [README](apps/mobile/e2e/README.md) for the web build).

## Architecture

```
services/ledger     Spring Boot 3.5, Java 21, Postgres 16, Flyway
services/payments   Spring Boot 3.5, Java 21, Postgres 16, Flyway, Kafka (outbox relay, webhook consumer)
services/wallet     Spring Boot 3.5, Java 21, Postgres 16, Flyway (account holders, sessions, Pix keys and transfers)
libs/pix            BR Code (Pix copy-and-paste) encoding and parsing, shared by payments and wallet
libs/reliability    Vendored outbox starter (spring-outbox-idempotency-starter); payments relays its events with it
apps/dashboard      Next.js 16, React 19, TypeScript; server-side calls to payments only
infra/              Tempo (traces), Prometheus (metrics), Grafana (dashboard), all in compose
load/               k6 load test
```

```mermaid
flowchart LR
  merchant["Merchant server"] -- "HTTP + API key" --> payments
  browser["Merchant (browser)"] --> dashboard["dashboard<br/>Next.js BFF"]
  dashboard -- "API key from session cookie" --> payments
  app["Wallet app<br/>Flutter"] -- "session token" --> wallet

  subgraph core["Vintém services"]
    payments["payments<br/>Spring Boot"]
    wallet["wallet<br/>Spring Boot"]
    ledger["ledger<br/>Spring Boot"]
  end

  payments -- "Idempotency-Key payments:{operationId}" --> ledger
  wallet -- "Idempotency-Key wallet:transfer:{id}" --> ledger

  subgraph pg["Postgres 16"]
    paymentsdb[("payments DB<br/>payments, outbox,<br/>webhook_delivery")]
    walletdb[("wallet DB")]
    ledgerdb[("ledger DB<br/>accounts, journal")]
  end

  payments --- paymentsdb
  wallet --- walletdb
  ledger --- ledgerdb

  paymentsdb -- "outbox relay" --> kafka[["Kafka<br/>vintem.payments.v1"]]
  kafka -- "webhook consumer" --> paymentsdb
  payments -. "signed POST, retried" .-> endpoint["Merchant webhook endpoint"]

  core -. "OTLP traces" .-> tempo["Tempo"]
  prometheus["Prometheus"] -. "scrapes /actuator/prometheus" .-> core
  grafana["Grafana"] --> tempo
  grafana --> prometheus
```

A card capture, end to end (ADRs 0004, 0005, 0007):

```mermaid
sequenceDiagram
  autonumber
  participant M as Merchant server
  participant P as payments
  participant PDB as payments DB
  participant L as ledger
  participant K as Kafka
  participant E as Merchant endpoint

  M->>P: POST /payments/{id}/capture<br/>API key, Idempotency-Key
  P->>PDB: reserve (one transaction): claim the key,<br/>lock the payment, insert operation PENDING
  P->>L: POST /journal-entries<br/>Idempotency-Key = payments:{operationId}
  L-->>P: entry posted (debits = credits)
  P->>PDB: apply (one transaction): operation SUCCEEDED,<br/>payment CAPTURED, outbox row, stored response
  P-->>M: 200 CAPTURED (same key again: stored response replayed)
  Note over P,L: Ledger down: 503 with Retry-After, the operation stays PENDING.<br/>A retry or the background resumer posts it, once, under the same ledger key.
  P->>K: outbox relay publishes payment.captured
  K->>P: webhook consumer queues one delivery per endpoint
  loop until 2xx, up to 8 attempts (15 s, 30 s, 60 s, ...)
    P->>E: POST with webhook-id, webhook-signature (HMAC-SHA256)
    E-->>P: 2xx, or error / timeout
  end
```

The ledger is the source of truth for every balance. Each change is a journal entry with two or more
postings whose debits equal their credits in each currency. Account balances are stored on the
account row and updated in the same transaction as the postings, with the involved rows locked.

- [ADR 0001](docs/adr/0001-product-name-and-repo-layout.md): product name and monorepo layout
- [ADR 0002](docs/adr/0002-materialized-balances-and-row-locking.md): stored balances and row locks
- [ADR 0003](docs/adr/0003-idempotent-journal-entries.md): idempotency keys on journal entries
- [ADR 0004](docs/adr/0004-payments-service-and-ledger-operations.md): payments service, recorded operations, API idempotency
- [ADR 0005](docs/adr/0005-transactional-outbox.md): transactional outbox to Kafka
- [ADR 0006](docs/adr/0006-merchants-and-api-keys.md): merchants, API keys, per-merchant data
- [ADR 0007](docs/adr/0007-webhooks.md): webhooks from the event stream, signed and retried
- [ADR 0008](docs/adr/0008-antifraud-rules.md): rules-based antifraud for card payments
- [ADR 0009](docs/adr/0009-observability.md): traces and metrics with Micrometer, OpenTelemetry, Tempo and Prometheus
- [ADR 0010](docs/adr/0010-merchant-dashboard.md): merchant dashboard as a backend-for-frontend
- [ADR 0011](docs/adr/0011-wallet-service-and-holder-sessions.md): wallet service, holder sessions, Pix transfers through the ledger
- [ADR 0012](docs/adr/0012-loopback-only-ports.md): every published port bound to `127.0.0.1`
- [ADR 0013](docs/adr/0013-dashboard-on-trama.md): dashboard on Trama; summary and operations endpoints for its figures and timeline
- [ADR 0014](docs/adr/0014-wallet-on-urdume.md): wallet app on a vendored Urdume; tabs, balance card, stepped Pix flow
- [ADR 0015](docs/adr/0015-outbox-from-the-starter.md): payment events through the vendored outbox starter
- [ADR 0016](docs/adr/0016-openapi-from-code.md): payments serves an OpenAPI document generated from code; the build fails when the committed copy drifts

The payments service never touches balances. A capture, a Pix settlement or a refund is first
recorded as a `PENDING` operation, then posted to the ledger with the operation id as the ledger's
idempotency key, then applied. If the ledger is down the operation waits and is finished by a retry
or by a background job, and the money still moves once.

Every merchant call carries an API key, and a merchant only sees its own payments. Webhooks are fed
from the same Kafka topic as any other consumer and retried with exponential backoff, so a slow
merchant endpoint never slows down a payment. Card payments are scored by four rules before the
sandbox processor sees them.

Case study (decisions, tests, load test, review findings): [docs/case-study.md](docs/case-study.md).
Study guide in Portuguese: [docs/how-it-works.pt-BR.md](docs/how-it-works.pt-BR.md).

## Run locally

Requires Docker.

```bash
docker compose up --build
```

The ledger listens on `http://localhost:8410`, payments on `http://localhost:8411`, the merchant
dashboard on `http://localhost:8412` and the wallet on `http://localhost:8413` (set `LEDGER_PORT` /
`PAYMENTS_PORT` / `DASHBOARD_PORT` / `WALLET_PORT` to change them). Every published port is bound
to `127.0.0.1`, so other machines on your network cannot reach the stack
([ADR 0012](docs/adr/0012-loopback-only-ports.md)). Compose loads sample
accounts: a sandbox cash account, a fee revenue account, and two sample customer wallets. Ana's
wallet starts with R$ 1.500,00.

Move R$ 25,00 from Ana to Bruno:

```bash
curl -s -X POST localhost:8410/journal-entries \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-1' \
  -d '{
    "description": "Ana pays Bruno",
    "postings": [
      {"accountId": "00000000-0000-4000-8000-000000000003", "direction": "DEBIT",  "amountMinor": 2500, "currency": "BRL"},
      {"accountId": "00000000-0000-4000-8000-000000000004", "direction": "CREDIT", "amountMinor": 2500, "currency": "BRL"}
    ]
  }'
```

Send the same request again and you get the same entry back with `200` and
`Idempotent-Replayed: true`. The balance moves once.

Read Ana's balance and statement:

```bash
curl -s localhost:8410/accounts/00000000-0000-4000-8000-000000000003
curl -s localhost:8410/accounts/00000000-0000-4000-8000-000000000003/postings?limit=20
```

### Payments walkthrough

Compose seeds a sample merchant, "Padaria Central (sample)", whose wallet is ledger account
`00000000-0000-4000-8000-000000000007`, with the sandbox API key below. Every payments call except
the sandbox and admin ones needs it:

```bash
export KEY='Authorization: Bearer vk_test_SamplePadariaCentralSandbox00001'
```

The API is described by an OpenAPI 3 document generated from the code. The running service serves
it without a key, and [`docs/openapi/payments.json`](docs/openapi/payments.json) is the committed
copy that other repositories read:

```bash
curl -s localhost:8411/v3/api-docs        # JSON (YAML at /v3/api-docs.yaml)
./gradlew :services:payments:updateOpenApi # after an API change: regenerate the copy, then commit it
```

`./gradlew build` (and CI) fails when the copy no longer matches the code.

Create a Pix charge of R$ 45,90:

```bash
curl -s -X POST localhost:8411/payments/pix -H "$KEY" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-pix-1' \
  -d '{"amountMinor": 4590, "currency": "BRL", "description": "Order 1001"}'
```

The response has `status: PENDING` and `pix.copyPaste`, a BR Code payload with the amount and a
25-character `txid`. The charge expires after `expiresInSeconds` (60 to 86400, default 1800).
Play the payer's bank and pay it (sandbox endpoint, no key):

```bash
curl -s -X POST localhost:8411/sandbox/pix/<txid>/pay
curl -s localhost:8410/accounts/00000000-0000-4000-8000-000000000007   # balanceMinor: 4590
```

Card: authorize R$ 120,00, capture it, refund R$ 20,00.

```bash
curl -s -X POST localhost:8411/payments/card -H "$KEY" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-card-1' \
  -d '{"amountMinor": 12000, "currency": "BRL", "description": "Order 1002",
       "card": {"number": "4111111111111111", "expMonth": 12, "expYear": 2030, "cvc": "123", "holderName": "Ana Lima"}}'
curl -s -X POST localhost:8411/payments/<id>/capture -H "$KEY" -H 'Idempotency-Key: demo-cap-1'
curl -s -X POST localhost:8411/payments/<id>/refunds -H "$KEY" -H 'Idempotency-Key: demo-ref-1' \
  -H 'Content-Type: application/json' -d '{"amountMinor": 2000}'
curl -s "localhost:8411/payments?limit=10" -H "$KEY"
```

Sandbox cards (any future expiry, any CVC):

| Number | Result |
|---|---|
| `4111111111111111` (or any other Luhn-valid number) | `AUTHORIZED` |
| `4000000000070005` (ends in `0005`) | `DECLINED`, `do_not_honor` |
| `4000000000000051` (ends in `0051`) | `DECLINED`, `insufficient_funds` |
| any number with a past expiry | `DECLINED`, `expired_card` |
| a number that fails the Luhn check | `422 validation` |

Card numbers are never stored or logged; the payment keeps the last four digits and a keyed
fingerprint.

#### Webhooks

Start a receiver on your machine that prints what it gets and answers `200`:

```bash
python3 -c '
import http.server as h
class R(h.BaseHTTPRequestHandler):
    def do_POST(s):
        print(s.headers["webhook-id"], s.rfile.read(int(s.headers["content-length"])).decode(), flush=True)
        s.send_response(200); s.end_headers()
h.HTTPServer(("", 9000), R).serve_forever()'
```

Register it (the payments container reaches your machine as `host.docker.internal`). The response
holds the signing secret; it is not shown again:

```bash
curl -s -X POST localhost:8411/webhook-endpoints -H "$KEY" \
  -H 'Content-Type: application/json' -d '{"url": "http://host.docker.internal:9000/hooks"}'
```

Create or capture a payment and the receiver prints the event within a second or two. Stop the
receiver, refund something, and look at the delivery log: the attempt failed and the next one is
scheduled 15 s later, then 30 s, 60 s and so on (8 attempts in total). Start the receiver again and
the next attempt goes through.

```bash
curl -s "localhost:8411/webhook-deliveries?status=PENDING" -H "$KEY"
curl -s localhost:8411/webhook-deliveries/<id> -H "$KEY"            # every attempt
curl -s -X POST localhost:8411/webhook-deliveries/<id>/retry -H "$KEY" # a FAILED one, by hand
```

Each request carries `webhook-id` (the event id, the same on every retry: dedupe on it),
`webhook-timestamp` and `webhook-signature`, following the Standard Webhooks spec: `v1,` + base64
HMAC-SHA256 of `<webhook-id>.<webhook-timestamp>.<body>` with the base64-decoded part of the
`whsec_` secret as key.

#### Antifraud

Card payments carry `risk: {score, signals}`. A score of 100 or more declines the payment with
`risk_declined` before the processor is called:

| Rule | Fires when | Points |
|---|---|---|
| `high_amount` | amount ≥ R$ 5.000,00 | 40 |
| `card_velocity` | 5 or more payments with this card in the last 10 minutes (any merchant) | 60 |
| `repeated_declines` | 3 or more processor declines for this card in the last hour | 100 |
| `blocked_card` | the merchant blocked this card | 100 |

Try it: pay four times with `4000000000000051` (declined by the processor three times, then
`risk_declined`). Or block the card of a payment and pay with it again:

```bash
curl -s -X POST localhost:8411/risk/blocked-cards -H "$KEY" \
  -H 'Content-Type: application/json' -d '{"paymentId": "<id>", "reason": "Chargeback"}'
```

#### Dashboard

Open `http://localhost:8412` and sign in with the sample key above
(`vk_test_SamplePadariaCentralSandbox00001`). The dashboard lists the merchant's payments and lets
it capture, void and refund them, create and revoke API keys, add and delete webhook endpoints, and
read the delivery log with every attempt and a manual retry for failed deliveries. The payments page
opens with today's figures from `GET /payments/summary` (received by card capture or Pix, card approval rate, refunded; the
sample merchant's figures are sandbox data), and each payment shows its history as a timeline from
`GET /payments/{id}/operations`.

| Payments | Payment |
| --- | --- |
| ![Payments list with today's figures](docs/screenshots/dashboard/payments-1440.png) | ![Payment with its history](docs/screenshots/dashboard/payment-1440.png) |

The components and the theme come from Trama, the portfolio's shared React kit, vendored as a
tarball in `apps/dashboard/vendor/` ([ADR 0013](docs/adr/0013-dashboard-on-trama.md)).

The dashboard is a Next.js server: the browser never sees the API key. It stays in an `httpOnly`
cookie and only server code calls the payments API with it ([ADR 0010](docs/adr/0010-merchant-dashboard.md)).
Each payment form carries its own idempotency key, so a double click refunds once. Dates are shown in
`DASHBOARD_TIME_ZONE` (default `America/Sao_Paulo`).

Develop it outside Docker against the compose services:

```bash
cd apps/dashboard
npm ci
PAYMENTS_BASE_URL=http://localhost:8411 npm run dev   # http://localhost:8412
```

#### More merchants

Create a merchant on any other BRL liability account of the ledger (Bruno's sample wallet here). The
response holds its first API key:

```bash
curl -s -X POST localhost:8411/admin/merchants -H 'X-Admin-Token: sandbox-admin-token' \
  -H 'Content-Type: application/json' \
  -d '{"name": "Livraria Norte", "ledgerAccountId": "00000000-0000-4000-8000-000000000004"}'
```

The admin token is a sandbox value set in `compose.yaml` (`PAYMENTS_ADMIN_TOKEN`). Without one the
admin API is off.

Watch the events:

```bash
docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 --topic vintem.payments.v1 --from-beginning --property print.key=true
```

`docker compose down -v` removes the database volume. If you ran an older version of this compose
file, run it once before `up`: the database user changed to `vintem`. Payments created before
merchants existed are moved to one merchant per wallet by the migrations.

### Digital account walkthrough

The wallet service is the backend of the digital account app. Compose seeds two sample account
holders whose wallets are the ledger's sample accounts. Both use the password `vintem-sandbox`.
The CPFs are made up (they only pass the check digits).

| Holder (sample) | CPF | Pix keys | Ledger wallet |
|---|---|---|---|
| Ana Lima | `529.982.247-25` | `ana.lima@example.com`, `+5511987650001`, `52998224725`, `3f1c2b4e-8a6d-4e0f-9b7a-2c5d8e1f4a60` | `…0003`, R$ 1.500,00 |
| Bruno Souza | `111.444.777-35` | `bruno.souza@example.com`, `+5521987650002`, `11144477735`, `b7e4d2a1-5c3f-4a8e-9d6b-1e2f3a4b5c6d` | `…0004`, R$ 0,00 |

Sign in as Ana (the snippet uses `jq`). The token is valid for 12 hours or until you sign out:

```bash
TOKEN=$(curl -s -X POST localhost:8413/sessions -H 'Content-Type: application/json' \
  -d '{"document": "52998224725", "password": "vintem-sandbox"}' | jq -r .token)
export AUTH="Authorization: Bearer $TOKEN"
curl -s localhost:8413/me -H "$AUTH"    # name, balanceMinor, pixKeys
```

Check who owns a key, then send R$ 12,34 to Bruno:

```bash
curl -s localhost:8413/pix/keys/bruno.souza@example.com -H "$AUTH"   # name and masked CPF ***.444.777-**
curl -s -X POST localhost:8413/pix/transfers -H "$AUTH" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: demo-transfer-1' \
  -d '{"key": "bruno.souza@example.com", "amountMinor": 1234, "description": "Lunch"}'
```

The transfer is `COMPLETED` when the response arrives: one journal entry debits Ana's wallet and
credits Bruno's. Sending the same request again returns the same transfer with `200` and
`Idempotent-Replayed: true`. Ana's statement now starts with the Pix and names Bruno:

```bash
curl -s "localhost:8413/me/statement?limit=20" -H "$AUTH"
```

Receive with a copy-and-paste code (a static BR Code for one of your keys, amount optional), and
read a pasted code before paying it:

```bash
curl -s -X POST localhost:8413/pix/codes -H "$AUTH" -H 'Content-Type: application/json' -d '{"amountMinor": 500}'
curl -s -X POST localhost:8413/pix/codes/read -H "$AUTH" -H 'Content-Type: application/json' \
  -d '{"copyPaste": "<copyPaste from the previous call>"}'
```

Five failed sign-ins in a row lock the CPF for 15 minutes (`429 too-many-attempts` with
`Retry-After`), whether or not a holder has it. `DELETE /sessions/current` signs out.

#### The app

The Flutter app in [`apps/mobile`](apps/mobile/README.md) is the wallet's client: sign in as Ana
or Bruno, see the balance and statement, send Pix by key or copy-and-paste code, and receive with
a key or a code shown as QR and copy-and-paste text. It needs Flutter 3.50.1 (pinned for
[fvm](https://fvm.app) in `apps/mobile/.fvmrc`) and the wallet from `docker compose up`:

```bash
cd apps/mobile
fvm flutter pub get
fvm flutter run -d chrome                     # or an iOS simulator (iOS 15 or later)
fvm flutter run -d <android-emulator> --dart-define=WALLET_URL=http://10.0.2.2:8413
```

The app reads the wallet address at build time from `WALLET_URL` (default
`http://localhost:8413`). The session lives in memory, so after a restart you sign in again.

## Observability

`docker compose up` also starts Tempo, Prometheus and Grafana.

| | URL |
|---|---|
| Grafana, *Vintém payments* dashboard (home page, no login) | <http://localhost:3410> |
| Prometheus | <http://localhost:9410> |

Set `GRAFANA_PORT` / `PROMETHEUS_PORT` to change them. Both listen on `127.0.0.1` only, so other
machines on your network cannot open them: Grafana gives anonymous visitors admin rights, and
Prometheus has no login.

**Traces.** Both services trace with Micrometer and OpenTelemetry and send spans to Tempo. A
merchant call is one trace across services and across the asynchronous part: the payments
request, the ledger posting, then the outbox publish, the Kafka send and the webhook consumer. The
request's `traceparent` is saved on the outbox row, so the relay continues the same trace. Each
webhook attempt is a trace of its own (`webhook.send`) tagged with the event id. In Grafana, open
*Explore → Tempo* and search by service, or click an exemplar dot on a latency panel. Log lines
carry `traceId` and `spanId`, so `docker compose logs payments` leads to a trace too.

**Metrics.** Prometheus scrapes `/actuator/prometheus` on both services every 5 s. Beyond request
latency (p50/p95/p99 per route), errors, connection pools and JVM metrics, payments exports:

| Metric | Labels | Meaning |
|---|---|---|
| `vintem_payments_total` | `method`, `status`, `reason` | New payments, counted after commit (replays are not counted) |
| `vintem_risk_signals_total` | `rule` | Antifraud rules that fired |
| `reliability_outbox_pending`, `reliability_outbox_oldest_age_seconds` | | Events not yet on Kafka, and how long the oldest has waited (from the outbox starter) |
| `reliability_outbox_sent_total` | `result` | Relay publishes and failures |
| `vintem_webhooks_attempts_seconds` | `result` (`success`, `http_error`, `network_error`) | Webhook send time and count |
| `vintem_webhooks_backlog` | | Deliveries still pending |

**Ledger latency has two panels.** *Ledger calls from payments* is the payments service's HTTP
client timer: the whole round trip. *Ledger server time* is the ledger's own timer, which starts
when a ledger worker thread picks up the request. When the first climbs and the second stays flat,
the time is spent before the ledger starts handling the request or after it answers: network, new
connections, or requests queued for a ledger worker thread.

Health checks and scrapes are not traced or counted. If Tempo is down, spans are dropped and
payments keep working.

## Load test

[k6](load/payments.js) runs a merchant's mix against payments: card authorize and capture, Pix
charge and payment, payment lists, and retries with the same idempotency key.

```bash
docker compose --profile load run --rm k6                        # 50 iterations/s, 2 min
RATE=300 DURATION=1m RAMP=20s docker compose --profile load run --rm k6
```

Results on an Apple M3 Pro laptop, with the whole stack and k6 in Docker
([method, analysis and raw summaries](docs/load-test.md)):

| Iterations/s | Requests/s | p50 | p95 | p99 | Failed |
|---:|---:|---:|---:|---:|---:|
| 50 | 86 | 3.1 ms | 8.8 ms | 14.4 ms | 0 % |
| 300 | 498 | 2.3 ms | 9.1 ms | 68.5 ms | 0 % |
| 600 | 995 | 2.7 ms | 29.0 ms | 163.9 ms | 0 % |
| 1000 | 1,146 | 94.2 ms | 559.3 ms | 756.8 ms | 0 % |

It holds up to about 600 iterations/s. Past that, postings to the one merchant wallet in the test
wait on each other's row locks in the ledger. The test also found two defects, both fixed: the
outbox relay could only publish about 200 events/s, so at high load webhooks fell minutes behind;
and each capture scanned the whole idempotency table, because a lookup column had no index.

## API

### Ledger (`:8410`)

| Method | Path | Notes |
|---|---|---|
| `POST` | `/accounts` | `code`, `name`, `type` (`ASSET`, `LIABILITY`, `EQUITY`, `REVENUE`, `EXPENSE`), `currency`, `allowNegative` |
| `GET` | `/accounts/{id}` | Balance in minor units on the account's normal side |
| `POST` | `/journal-entries` | Requires `Idempotency-Key`. `201` new, `200` replay, `409` key reused with another body |
| `GET` | `/journal-entries/{id}` | Entry with its postings |
| `GET` | `/accounts/{id}/postings` | Newest first. `limit` 1 to 100 (default 50), `before` cursor from `nextBefore` |

### Payments (`:8411`)

Every request needs `Authorization: Bearer <API key>`, except `/sandbox/*`, `/admin/*` and
`/actuator/*` (health and metrics). Every payment `POST` requires `Idempotency-Key` (1 to 255 characters), scoped
to the merchant. A repeated key returns the first response again with `Idempotent-Replayed: true`.
Another merchant's payment, key, endpoint or delivery answers `404`.

| Method | Path | Notes |
|---|---|---|
| `POST` | `/payments/card` | `amountMinor`, `currency` (`BRL`), `description`, `card`. `201` `AUTHORIZED` or `DECLINED`, with `risk` |
| `POST` | `/payments/pix` | `amountMinor`, `currency`, `description`, `expiresInSeconds`. `201` `PENDING` |
| `GET` | `/payments` | Newest first. `limit` 1 to 100 (default 20), `startingAfter=<payment id>`; returns `data`, `hasMore` |
| `GET` | `/payments/{id}` | A `PENDING` Pix charge past its expiry reads as `EXPIRED` |
| `GET` | `/payments/{id}/operations` | The payment's captures, Pix settlement and refunds, oldest first: `type`, `amountMinor`, `status`, `failureReason`, `createdAt`, `completedAt` |
| `GET` | `/payments/summary` | `from` (required), `to` (default now), `currency` (default `BRL`); window up to 31 days. Payments created in the window (`paymentCount`, `cardApproved`, `cardDeclined`) and money that moved in it (`volumeMinor` captured or paid, `refundedMinor`, `refundCount`) |
| `POST` | `/payments/{id}/capture` | Optional `amountMinor` up to the authorized amount (default all). Once |
| `POST` | `/payments/{id}/void` | `AUTHORIZED` only. No money moves |
| `POST` | `/payments/{id}/refunds` | `amountMinor`; partial refunds add up to the captured amount |
| `GET` | `/merchant` | The calling merchant (`id`, `name`, `ledgerAccountId`) and `apiKeyId`, the key the request used |
| `GET` `POST` | `/api-keys` | List (hint, label, `lastUsedAt`, `revokedAt`) or create (`label`; `201` with `key`, shown once) |
| `DELETE` | `/api-keys/{id}` | Revoke. `409 last-api-key` for the only active key |
| `GET` `POST` | `/webhook-endpoints` | List or create (`url`; `201` with `secret`, shown once). At most 5 |
| `DELETE` | `/webhook-endpoints/{id}` | Stops deliveries; pending ones become `FAILED` |
| `GET` | `/webhook-deliveries` | Newest first. Filters `endpointId`, `status` (`PENDING`, `SUCCEEDED`, `FAILED`), `limit` |
| `GET` | `/webhook-deliveries/{id}` | With every attempt: time, response status or error, duration |
| `POST` | `/webhook-deliveries/{id}/retry` | `FAILED` only. `202`, due now with 8 new attempts |
| `GET` `POST` | `/risk/blocked-cards` | List, or block the card of one of your card payments (`paymentId`, `reason`). `201` new, `200` already blocked |
| `DELETE` | `/risk/blocked-cards/{id}` | Unblock |
| `POST` | `/sandbox/pix/{txid}/pay` | Sandbox: the payer's bank sends the Pix |
| `POST` | `/admin/merchants` | Operator: `X-Admin-Token`, `name`, `ledgerAccountId` (BRL `LIABILITY`). `201` with the first key |

Statuses: card `AUTHORIZED → CAPTURED → PARTIALLY_REFUNDED → REFUNDED`, `AUTHORIZED → VOIDED`,
`DECLINED`; Pix `PENDING → PAID → PARTIALLY_REFUNDED → REFUNDED`, or `EXPIRED`.

Ledger entries: a capture or a Pix settlement debits the sandbox clearing account
(`sandbox:card:receivables` or `sandbox:pix:settlement`) and credits the merchant wallet; a refund
does the reverse and fails with `422 insufficient-balance` if the wallet no longer has the money.

Payments problem types: `unauthenticated` (`401`), `validation`, `payment-not-found`,
`unsupported-currency`, `merchant-account-invalid`, `merchant-exists`, `api-key-not-found`,
`last-api-key`, `endpoint-not-found`, `endpoint-limit`, `delivery-not-found`,
`blocked-card-not-found`, `invalid-state`, `amount-exceeds-available`, `pix-charge-expired`,
`insufficient-balance`, `idempotency-conflict`, `idempotency-in-progress`, and
`ledger-unavailable` (`503` with `Retry-After`; retry with the same key).

### Wallet (`:8413`)

Every request needs `Authorization: Bearer <session token>`, except `POST /sessions` and
`/actuator/*`. `POST /pix/transfers` requires `Idempotency-Key` (1 to 255 characters), scoped to the
holder. Browser origins allowed by CORS: `http://localhost:*` and `http://127.0.0.1:*` (set
`WALLET_CORS_ORIGINS` in compose to change them).

| Method | Path | Notes |
|---|---|---|
| `POST` | `/sessions` | `document` (CPF, digits or formatted), `password`. `201` with `token`, `expiresAt`, `holder` |
| `DELETE` | `/sessions/current` | Sign out. `204` |
| `GET` | `/me` | Profile, `balanceMinor` (read from the ledger), `pixKeys` |
| `GET` | `/me/statement` | Newest first. `limit` 1 to 50 (default 20), `before` cursor from `nextBefore`. Lines have `kind` (`PIX_SENT`, `PIX_RECEIVED`, `OTHER`), `title`, `counterpartyName`, `direction` (`IN`, `OUT`) |
| `GET` | `/pix/keys/{key}` | Owner's name and masked CPF. Keys are normalized by shape: a CPF with dots and dash, a phone with spaces, dashes or parentheses (`+55` added when missing), e-mail and random keys in any case |
| `POST` | `/pix/transfers` | `key`, `amountMinor` (at most 500000 per Pix), optional `description` (140). `201` `COMPLETED`, `200` replay |
| `GET` | `/pix/transfers?status=PENDING` | Your own transfers in one status (`PENDING`, `COMPLETED`, `FAILED`), newest first, at most 10. The app lists `PENDING` ones as processing |
| `GET` | `/pix/transfers/{id}` | Your own transfers only |
| `POST` | `/pix/codes` | Optional `key` (one of yours; default your random key) and `amountMinor`. `201` with `copyPaste` |
| `POST` | `/pix/codes/read` | `copyPaste`. Key, amount and the recipient's name and masked CPF. A zero amount or a currency other than `986` is `invalid-pix-code`; an amount over the per-Pix limit is `limit-exceeded` |

Wallet problem types: `unauthenticated` and `invalid-credentials` (`401`, the same answer for an
unknown CPF and a wrong password), `too-many-attempts` (`429`), `validation`, `pix-key-not-found`,
`self-transfer`, `limit-exceeded` (with `maxAmountMinor`, the per-Pix limit), `insufficient-balance` (the key is released; retrying it later
is evaluated again), `idempotency-conflict`, `transfer-rejected` (the ledger refused the entry for a reason no retry
fixes; the transfer is `FAILED` and no money moved), `invalid-pix-code`, `transfer-not-found`, and
`ledger-unavailable` (`503` with `Retry-After: 2`; the transfer stays `PENDING`, and a retry with
the same key or a background job finishes it once).

### Errors

Errors are `application/problem+json` with a stable `type`, for example
`https://vintem.dev/problems/insufficient-balance`. Other types: `validation`, `unbalanced-entry`,
`currency-mismatch`, `account-not-found`, `entry-not-found`, `idempotency-conflict`,
`duplicate-account-code`.

Amounts are integers in minor units (`2500` is R$ 25,00). There is no floating point anywhere in the
money path.

## Tests

Requires Docker (Testcontainers starts Postgres 16 and Kafka) and any JDK 17 or newer to run Gradle. The code
compiles for Java 21; Gradle downloads a JDK 21 if the machine has none.

```bash
./gradlew build
```

Besides API tests, the suite races 20 parallel debits against a balance that covers 10 of them,
runs opposite transfers between two accounts at the same time, sends one idempotency key from 10
threads, and then audits the whole ledger: debits equal credits per currency, and every stored
balance equals the replay of its postings.

The payments tests run against the real ledger, started in the same JVM, plus real Postgres and
Kafka containers. They cover the card and Pix state machines, replays and key conflicts, 10 parallel
refunds of 30 against a capture of 100 (exactly 3 succeed), 10 parallel captures (one ledger
entry), a ledger outage in the middle of a capture (503, then the retry or the resumer finishes it
with one entry), a refund the merchant can no longer cover, and Kafka refusing events (they stay
queued and go out in order later).

P3 added: requests without a valid key, another merchant's payments and keys (404, and the same
`Idempotency-Key` used by two merchants creates two payments), key revocation, each risk rule
including the decline window clearing after an hour, the card blocklist, the Standard Webhooks
reference signature, fan-out deduplication when Kafka delivers an event twice, the real path from
the outbox through Kafka to a delivery row, retries with backoff against a local receiver
(500, then 200; always 503 until `FAILED`; connection refused), and two dispatchers racing over 10
deliveries (each sent once).

P4 added: one trace from a capture request through the ledger, the outbox and Kafka to the webhook
consumer; outbox rows without a trace starting a new one; no traces for health checks and scrapes;
payment counters that skip replays and rolled-back transactions; outbox and webhook metrics; a
relay run that drains more than one batch; and query-plan checks that the idempotency lookups use
an index.

P6 added the wallet tests, again against the real ledger in the same JVM: sign-in, lockout after
five wrong passwords, expired and signed-out tokens; key lookup and masking; transfers with replays,
key conflicts, the per-Pix limit and an insufficient balance whose key works again after a deposit;
10 parallel transfers of R$ 200 from a R$ 1.000 wallet (exactly 5 complete, balance 0); one key
sent from 8 threads (one transfer, money moves once); a ledger outage in the middle of a transfer
(503, `PENDING`, then the retry or the resumer finishes it with one entry); statement lines named
from both sides; copy-and-paste codes that are malformed, corrupted or name a key nobody holds;
and CORS for the app running in a browser.

The app has its own tests (Flutter 3.50.1), and an end-to-end suite that drives the web build
against the wallet from compose ([`apps/mobile/e2e`](apps/mobile/e2e/README.md)):

```bash
cd apps/mobile && fvm flutter analyze && fvm flutter test
```

### Dashboard

Requires Node 20.9 or newer.

```bash
cd apps/dashboard
npm ci
npm run lint && npm run typecheck && npm test   # unit tests (Vitest)
npm run e2e                                     # end-to-end (Playwright), against a running stack
```

`npm run e2e` needs `docker compose up --build` first and a Chromium for Playwright
(`npx playwright install chromium`). Each test creates its own merchant through the admin API. The
suite signs in with a wrong key, lists and opens payments, checks that another merchant's payment is
not found, submits one refund form twice and checks that the money moved once, has a too-large refund
refused, creates a key that is shown once, revokes the session's own key and lands on the sign-in
page, revokes the session's key through the API and then opens a page and submits a form (both land
on sign-in), adds the fifth webhook endpoint and sees its secret, confirms the delete of an endpoint
that is already gone, and follows a webhook delivery to a closed port. `DASHBOARD_URL`, `PAYMENTS_URL` and
`LEDGER_URL` override the default ports.

## Decisions

See [`docs/adr/`](docs/adr/).

---

Built with AI under the direction and review of Heitor Schleder.
