# 0011 - Wallet service for account holders, opaque sessions, Pix transfers through the ledger

- Status: proposed
- Date: 2026-11-29

## Context and problem

The digital account app needs a backend: a person signs in, sees the balance and statement of
their wallet, and sends or receives Pix to and from other Vintém account holders. Balances already
live in the ledger (ADR 0002), and payments (ADR 0004) already showed how to move money from a
service that has its own database. The questions were where holders, sessions, Pix keys and
transfers live, how the app authenticates, and how a transfer stays correct when the app retries,
taps twice or the ledger is down.

## Considered options

- **Put holders and transfers in payments.** Payments is the merchant API: API keys, charges, card
  flows, webhooks. Holders have other users, other authentication and other failure modes. Mixing
  them would put two tenancy models in one service.
- **Let the app call the ledger directly.** The ledger has no notion of who may move which
  account; every client could debit any wallet.
- **JWT sessions.** No server lookup per request, but sign-out and expiry before the token's own
  `exp` need a deny list anyway, and the sandbox has one service to call.
- **A new `wallet` service with opaque, server-side sessions.** Chosen.

## Decision

`services/wallet` is its own Spring Boot service with its own database `wallet`. It stores account
holders (name, CPF, ledger wallet account, BCrypt password hash), sessions, Pix keys and Pix
transfers. It keeps no balances: `/me` and the statement read the ledger on every call, and
transfers post journal entries.

**Sessions.** Sign-in takes the CPF and password and returns an opaque token, `vw_` plus 32 random
bytes in base64url. Only its SHA-256 is stored, so a database dump does not reveal working tokens.
Tokens expire after 12 hours (`vintem.wallet.session-ttl`); sign-out deletes the row. An unknown
CPF and a wrong password get the same `401 invalid-credentials` and cost the same BCrypt check, so
the API does not reveal who has an account. Five failed sign-ins in a row lock the CPF for 15
minutes (`429 too-many-attempts` with `Retry-After`); the failure counter is committed even though
the request fails. Failures are counted per CPF typed, in `sign_in_throttle`, whether or not a
holder has that CPF, and a locked attempt still runs one BCrypt check. So an unknown CPF locks
exactly like a known one, and neither the status, the body nor the response time tells them apart.
The table keys rows by the CPF's SHA-256, which keeps typed CPFs out of plain sight in the table but
is not secrecy: there are only about 10⁹ valid CPFs, so the digest can be reversed by brute force. Spring Security is not used; one filter resolves the bearer token, and BCrypt
comes from `spring-security-crypto` alone.

The app keeps the token in memory only, so the holder signs in again after restarting the app. A
sandbox app gains little from a persisted token, and memory-only avoids choosing and explaining a
secure storage per platform (Keychain, Keystore, nothing safe on web). A production app would keep
a refresh token in the platform's secure storage.

**Transfers** follow ADR 0004 with the transfer row as the operation:

1. **Reserve.** Insert a `PENDING` transfer under the holder's `Idempotency-Key` (unique on
   `(holder_id, idempotency_key)` among transfers that did not fail). The same key with the same
   request finds the existing transfer; with another request it is `409 idempotency-conflict`.
2. **Post** one journal entry with the ledger key `wallet:transfer:<id>`: debit the sender's wallet,
   credit the recipient's. Only the caller holding a 30-second lease on the row posts, for the
   reason ADR 0004 gives: two callers posting the same key could see one refusal and one success
   if money arrived in between, leaving money moved for a transfer marked `FAILED`. A concurrent
   retry of the same key waits up to 10 seconds for the lease holder and returns its result.
3. **Complete.** Mark the transfer `COMPLETED` with the ledger entry id.

If the ledger is down the client gets `503 ledger-unavailable` with `Retry-After: 2` and the
transfer stays `PENDING`. A retry with the same key finishes it, and `PendingTransferResumer`
finishes transfers older than 10 seconds that nobody retried. The app keeps one key per confirm
screen; leaving that screen while a transfer is unconfirmed asks first, and the home screen lists
the holder's `PENDING` transfers (`GET /pix/transfers?status=PENDING`) as processing, so a holder
who left does not send the same Pix again under a new key. The ledger key makes both safe even
if the first post did reach the ledger. An insufficient balance marks the transfer `FAILED` and
releases the key, so the same key is evaluated again after a deposit (ADR 0003). Any other refusal from
the ledger (a 4xx no retry fixes) marks it `FAILED` with `ledger-rejected` and answers
`422 transfer-rejected`, so a client stops retrying. Parallel
transfers that together exceed the balance are serialized by the ledger's row lock on the sender's
wallet; the wallet never checks the balance itself.

Pix keys are matched exactly after normalizing them by shape: a CPF typed with dots and dash becomes
its 11 digits, a phone typed with spaces, dashes or parentheses becomes `+55` and its digits, e-mail
and random keys go to lower case. Eleven bare digits are read as a CPF. A lookup shows the owner's
name and the CPF masked like Brazilian banks do (`***.444.777-**`), never the full CPF. Copy-and-paste
codes are static BR Codes built and parsed by `libs/pix`, shared with payments.

The wallet is a `LIABILITY` account in the ledger, so a ledger `CREDIT` is money in. Statement lines
whose entry matches a completed transfer are labelled `Pix sent` or `Pix received` with the other
holder's name; anything else shows the ledger's description.

## Consequences

- Money still moves only through the ledger, and each transfer is traceable to one journal entry by
  key.
- Anyone who knows a CPF can lock its holder out for 15 minutes with five wrong passwords, and
  repeat that. This is the trade-off of a per-account lockout that does not depend on who is
  asking. A production deployment would add limits per IP address and per device in front of it,
  and lock out with backoff or a challenge instead of a hard 15-minute window. `sign_in_throttle`
  rows of CPFs that never sign in are not cleaned up yet.
- Every authenticated request costs one indexed lookup of the session. Fine for a sandbox; a cache
  or signed tokens would be the next step under load.
- Expired session rows are not cleaned up yet. A periodic delete is a follow-up.
- Only holders of this sandbox can receive a transfer. Paying a payments charge from the app (a
  merchant's dynamic code) is out of scope: reading such a code returns `404 pix-key-not-found`.
- The per-Pix limit (R$ 5.000,00) is a single setting; daily limits and night-time limits, as
  Brazilian banks have, are not modelled.
