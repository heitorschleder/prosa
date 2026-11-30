# 0003 - Idempotent journal entries

- Status: proposed
- Date: 2026-11-29

## Context and problem

Clients retry. A timeout after the ledger committed, a retried webhook, a double click: the same
request arrives twice and must produce one entry.

## Decision

`POST /journal-entries` requires an `Idempotency-Key` header (1 to 255 characters). The key is unique
in `journal_entry`, stored with a SHA-256 of the request (description and postings, in order).

The posting transaction starts with `INSERT ... ON CONFLICT (idempotency_key) DO NOTHING`:

- Inserted: this request owns the key and continues.
- Not inserted: another request already used it. Same hash, return that entry with `200` and
  `Idempotent-Replayed: true`. Different hash, `409 idempotency-conflict`.

When two requests with the same key arrive together, Postgres makes the second insert wait on the
unique index until the first transaction ends. If the first commits, the second sees the conflict
and replays. If the first rolls back, the second proceeds.

A request that fails validation or business rules rolls back, so its key is not stored. Retrying
with the same key after fixing the cause (say, after funding the account) works.

## Consequences

- No separate idempotency table or cache, and the key is consistent with the entry by construction.
- Failed attempts are not remembered: a client that retries a `422` with the same key gets a fresh
  evaluation, not the cached error. Acceptable for a ledger, where a later retry may legitimately
  succeed.
- Keys never expire. Payments (P2) will add their own idempotency layer at the API edge with a
  retention window; the ledger key stays as the last guard.
