# 0002 - Stored balances and row locking

- Status: proposed
- Date: 2026-11-29

## Context and problem

Every payment will read and change balances. Two requests that debit the same wallet at the same
time must not both succeed when the balance covers only one. Reads of a balance must be cheap.

## Considered options

1. Compute balances on read with `SUM` over postings. Always correct, but cost grows with history,
   and the overdraft check still needs a lock.
2. Store the balance on the account row and use optimistic locking (version column, retry on
   conflict). Under contention on a hot account most attempts fail and retry.
3. Store the balance on the account row and lock the rows with `SELECT ... FOR UPDATE` inside the
   posting transaction.

## Decision

Option 3. `PostingService` locks every account in the entry, ordered by id, checks currency and the
final balance of each account, writes the postings with the running balance (`balance_after_minor`),
and updates the account rows, all in one transaction.

Locking in id order means two entries that touch the same accounts always wait in the same order,
so they cannot deadlock. A `CHECK (allow_negative OR balance_minor >= 0)` constraint backs up the
service check.

Accounts that may go negative (sandbox cash, clearing accounts) set `allowNegative`.

## Consequences

- Balance reads are a primary-key lookup.
- Writes to one account are serialized. A single very hot account (a platform fee account) will be
  the first throughput limit; the usual fix is to split it into several sub-accounts. The P4 load
  test will measure it.
- `ConcurrencyTest` covers overdraft races and opposite transfers. Removing `FOR UPDATE` makes both
  tests fail.
- `LedgerInvariantTest` checks that every stored balance equals the replay of its postings.
