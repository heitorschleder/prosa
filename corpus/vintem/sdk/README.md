# vintem SDKs

TypeScript and Java clients for the [vintem](https://github.com/heitorschleder/vintem) payments
API: card and Pix payments, refunds, webhooks, API keys and the card blocklist. Both clients
generate idempotency keys, retry only what is safe to retry, turn problem+json errors into typed
exceptions, page through lists and verify signed webhooks.

vintem is a sandbox. Nothing here moves real money. This repository is a portfolio project.

## What's here

| Path | What it is |
|---|---|
| [`openapi/vintem-payments.yaml`](openapi/vintem-payments.yaml) | OpenAPI 3.1 description of the merchant API and the webhook event. Both clients are checked against it. |
| [`openapi/upstream/`](openapi/upstream/) | A copy of the document vintem payments serves. The spec above is checked against it. |
| [`typescript/`](typescript/) | `@vintem/sdk`: Node 20+, zero runtime dependencies, `fetch` + WebCrypto. Types generated from the spec. |
| [`java/`](java/) | `dev.vintem:vintem-sdk`: Java 21, the JDK `HttpClient` and Jackson. Records checked against the spec by a test. |
| [`fixtures/webhook-vectors.json`](fixtures/webhook-vectors.json) | Signature test vectors both SDKs run. |
| [`scripts/e2e.sh`](scripts/e2e.sh) | Starts vintem with Docker Compose and runs both end-to-end suites against it. |
| [`docs/adr/`](docs/adr/) | Decisions. Study guide in Portuguese: [`docs/how-it-works.pt-BR.md`](docs/how-it-works.pt-BR.md). |

```
   vintem payments /v3/api-docs ── docs/openapi/payments.json (vintem CI)
                                    │ copied to openapi/upstream/
                                    │ npm run check:upstream (this CI)
             openapi/vintem-payments.yaml
              │                      │
   openapi-typescript         SpecConformanceTest
   (types only, CI diff)      (records vs schemas)
              │                      │
        typescript/                java/
              └──────── HTTP ────────┘
                        │
              vintem payments :8411
```

Why a handwritten spec plus handwritten clients instead of a code generator:
[ADR 0001](docs/adr/0001-one-spec-two-handwritten-clients.md). Why the spec is checked against
the served document rather than generated from it:
[ADR 0004](docs/adr/0004-spec-checked-against-the-served-document.md).

## Install

The packages are not published. Build them from source:

```bash
cd typescript && npm ci && npm pack        # vintem-sdk-0.1.0.tgz, install with npm i ./vintem-sdk-0.1.0.tgz
cd java && ./gradlew publishToMavenLocal   # dev.vintem:vintem-sdk:0.1.0-SNAPSHOT in ~/.m2
```

You need a running vintem to talk to. In a vintem checkout, `docker compose up` starts payments
on `http://localhost:8411` with a sample merchant whose key is
`vk_test_SamplePadariaCentralSandbox00001`.

## TypeScript

```ts
import { VintemApiError, VintemClient } from '@vintem/sdk';

const vintem = new VintemClient({ apiKey: process.env.VINTEM_API_KEY! }); // baseUrl defaults to http://localhost:8411

// Pix: create a charge of R$ 45,90, then play the payer's bank (sandbox only).
const { data: charge } = await vintem.payments.createPix({ amountMinor: 4590, currency: 'BRL', description: 'Order 1001' });
console.log(charge.pix?.copyPaste);
await vintem.sandbox.payPix(charge.pix!.txid);

// Card: authorize with your own key so a retry after a crash cannot charge twice.
const auth = await vintem.payments.createCard(
  {
    amountMinor: 12000,
    currency: 'BRL',
    description: 'Order 1002',
    card: { number: '4111111111111111', expMonth: 12, expYear: 2030, cvc: '123', holderName: 'Ana Lima' },
  },
  { idempotencyKey: 'order-1002-authorize' },
);
if (auth.data.status === 'DECLINED') console.log(auth.data.declineReason);

await vintem.payments.capture(auth.data.id);
try {
  await vintem.payments.refund(auth.data.id, { amountMinor: 2000 });
} catch (e) {
  if (!(e instanceof VintemApiError && e.code === 'amount-exceeds-available')) throw e;
  // ...
}

for await (const payment of vintem.payments.listAll({ pageSize: 50 })) {
  // newest first; the next page is fetched when this one is consumed
}
```

Receiving webhooks (Express). The signature covers the raw body, so the route must not parse JSON
first:

```ts
import express from 'express';
import { verifyWebhook, WebhookVerificationError } from '@vintem/sdk';

app.post('/hooks/vintem', express.raw({ type: 'application/json' }), async (req, res) => {
  try {
    const event = await verifyWebhook({ secret: process.env.VINTEM_WEBHOOK_SECRET!, headers: req.headers, body: req.body });
    // Delivery is at least once: dedupe on event.id (equal to the webhook-id header).
    if (event.type === 'payment.captured') { /* ... */ }
    res.sendStatus(200);
  } catch (e) {
    if (e instanceof WebhookVerificationError) return res.status(400).send(e.reason);
    throw e;
  }
});
```

## Java

```java
VintemClient vintem = VintemClient.builder()
        .apiKey(System.getenv("VINTEM_API_KEY"))
        .build(); // baseUrl defaults to http://localhost:8411

Payment charge = vintem.payments()
        .createPix(new CreatePixCharge(4590, "BRL", "Order 1001", null))
        .value();
vintem.sandbox().payPix(charge.pix().txid());

Idempotent<Payment> auth = vintem.payments().createCard(
        new CreateCardPayment(12000, "BRL", "Order 1002",
                new CardDetails("4111111111111111", 12, 2030, "123", "Ana Lima")),
        RequestOptions.idempotencyKey("order-1002-authorize"));

vintem.payments().capture(auth.value().id());
try {
    vintem.payments().refund(auth.value().id(), new RefundPayment(2000));
} catch (VintemApiException e) {
    if (!e.code().equals("amount-exceeds-available")) throw e;
}

vintem.payments().listAll(50).forEach(payment -> { /* newest first, lazily paged */ });
```

Receiving webhooks (Spring MVC):

```java
@PostMapping("/hooks/vintem")
ResponseEntity<String> receive(@RequestHeader Map<String, String> headers, @RequestBody String body) {
    try {
        WebhookEvent event = Webhooks.verify(secret, headers, body);
        if (WebhookEvent.PAYMENT_CAPTURED.equals(event.type())) { /* ... */ }
        return ResponseEntity.ok().build();
    } catch (WebhookVerificationException e) {
        return ResponseEntity.badRequest().body(e.reason().code());
    }
}
```

## Retries and idempotency

Every POST under `/payments` carries an `Idempotency-Key`: yours, or a UUID the SDK generates once
for the call. Retries reuse that key, so a dropped connection after the server committed a card
authorization ends as one payment, returned with `replayed: true`. The result includes the key so
you can store it with your order. When the retries run out, the error carries it instead
(`idempotencyKey` on the API and connection errors): call again later with that key and the server
finishes or replays the operation rather than charging twice.

| Request | Retried? |
|---|---|
| GET | yes |
| POST under `/payments` | yes, with the same key |
| Other POSTs (webhook endpoint, API key, blocklist, delivery retry) and DELETEs | no: the server cannot dedupe them |

Retried on: connection errors and timeouts, `503` (the ledger is down; the server finishes the
operation when the same key comes back) and `409 idempotency-in-progress`. Default: 2 retries.
The wait is `Retry-After` when the server sends it (at most 10 s), otherwise 0.5 s, 1 s, 2 s… up to
5 s, with ±20 % jitter. Details in [ADR 0002](docs/adr/0002-idempotency-keys-and-retry-safety.md).

## Errors

| Error | When |
|---|---|
| `VintemApiError` / `VintemApiException` | The server answered non-2xx. `status`, `code`, `detail`, `retryAfterSeconds`. |
| `VintemConnectionError` / `VintemConnectionException` | No answer: connection refused, reset or timed out, after the retries. |
| `WebhookVerificationError` / `WebhookVerificationException` | A webhook failed verification. `reason`: `missing-header`, `invalid-timestamp`, `timestamp-out-of-tolerance`, `invalid-signature`, `invalid-secret`. |

`code` is the last segment of the problem `type`. The server's codes: `validation`,
`unauthenticated`, `not-found`, `payment-not-found`, `invalid-state`, `amount-exceeds-available`,
`insufficient-balance`, `pix-charge-expired`, `unsupported-currency`, `idempotency-conflict`,
`idempotency-in-progress`, `ledger-unavailable`, `api-key-not-found`, `last-api-key`,
`blocked-card-not-found`, `endpoint-limit`, `endpoint-not-found`, `delivery-not-found`,
`internal`. A response without a problem body (an HTML 502 from a proxy) gets `code: unknown`.

New statuses, fields and event types on the server do not break older clients: unknown fields are
ignored, Java maps an unknown enum value to `UNKNOWN`, and event `type` is a plain string.

## Tests

```bash
npm ci && npm run lint:spec                                   # the spec (Redocly)
npm run test:scripts && npm run check:upstream                # the spec against vintem's served document
cd typescript && npm ci && npm run check:generated && npm run typecheck && npm test
cd java && ./gradlew build                                     # includes SpecConformanceTest
scripts/e2e.sh ../vintem                                       # both SDKs against a real vintem (Docker)
```

The unit suites run against in-process stub servers that can drop connections, hang, and answer
`503` with `Retry-After`. The end-to-end suites start vintem's compose file and run the same
scenario in both languages: Pix charge and sandbox payment, card authorize, replay, key conflict,
capture, partial refund, over-refund, processor decline, paging, webhook endpoint, not-found.
Before the suites, `scripts/e2e.sh` checks the spec against that vintem's live `/v3/api-docs`, so
it needs a vintem checkout that serves it (vintem#17, P8, or later).

### Keeping the spec in step with vintem

When vintem changes its API, its `docs/openapi/payments.json` changes in the same commit. To pick
that up here:

```bash
git -C ../vintem fetch
scripts/sync-upstream.sh                 # origin/main of ../vintem; or: scripts/sync-upstream.sh <ref> <checkout>
                                         # (until vintem#17 merges: scripts/sync-upstream.sh origin/p8-payments-openapi)
npm run check:upstream                   # lists every difference, one per line
```

Fix `openapi/vintem-payments.yaml`, then run `npm run generate` in `typescript/` and update the Java
records (`SpecConformanceTest` names the ones that changed). Operations the SDK leaves out on purpose,
and places where the served document is wrong, are listed with a reason in
[`scripts/check-upstream.mjs`](scripts/check-upstream.mjs). An entry that stops matching fails the
check.

## Decisions

- [ADR 0001](docs/adr/0001-one-spec-two-handwritten-clients.md): one handwritten spec, two handwritten clients checked against it
- [ADR 0002](docs/adr/0002-idempotency-keys-and-retry-safety.md): the SDK owns idempotency keys and retries only what is safe
- [ADR 0003](docs/adr/0003-webhook-verification.md): webhook verification on the raw body, event types as open strings
- [ADR 0004](docs/adr/0004-spec-checked-against-the-served-document.md): the spec is checked against the document payments serves

---

Built with AI under the direction and review of Heitor Schleder.
