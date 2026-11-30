# 0006 - Merchants, API keys and per-merchant data

- Status: proposed
- Date: 2026-11-29

## Context and problem

Up to P2 any caller could create a payment for any ledger account by sending its id, and could read
or refund any payment. Idempotency keys were global, so two clients choosing the same key would get
each other's stored responses. The gateway needs tenants.

## Decision

- A **merchant** owns exactly one ledger account (BRL `LIABILITY`, unique). Operators create
  merchants with `POST /admin/merchants`, guarded by a shared token (`PAYMENTS_ADMIN_TOKEN`); with no
  token configured the admin API answers 404. The response carries the first API key.
- **API keys** look like `vk_test_` + 32 random alphanumerics (about 190 bits). Only their SHA-256
  is stored, plus the last four characters as a hint. A slow password hash (bcrypt, argon2) protects
  low-entropy secrets chosen by people; for random 190-bit keys it would only add latency to every
  request. Keys are shown once, can be listed (hint, label, last use) and revoked; the last active
  key cannot be revoked, so a merchant never locks itself out.
- A servlet filter turns `Authorization: Bearer <key>` into the request's merchant. `/admin`,
  `/sandbox` and `/actuator` are not merchant APIs and pass through. Failure is
  `401 unauthenticated` with `WWW-Authenticate: Bearer`.
- Requests no longer send `merchantAccountId`; the key decides the merchant. Payments store
  `merchant_id`; reading or changing another merchant's payment answers `404 payment-not-found`
  (not 403, so ids from other tenants reveal nothing).
- Idempotency records are keyed by `(merchant_id, key)`.
- `last_used_at` is written at most once a minute per key.

## Consequences

- Payments made before this change got one merchant per ledger account they paid into (migration V3).
- Keys are sandbox keys only (`vk_test_`); there is no live mode.
- A leaked database exposes key hashes, which cannot be turned back into keys.
- Admin authentication is a single shared token: enough for a local sandbox, not for real operators.
