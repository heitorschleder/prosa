# 0008 - Rules-based antifraud for card payments

- Status: proposed
- Date: 2026-11-29

## Context and problem

Stolen cards get tested with many small attempts, reused across shops, or used for one large
purchase. The gateway should stop the obvious cases before the processor sees them and tell the
merchant why. A machine-learning model would need data the sandbox does not have.

## Decision

- Card payments only. A Pix charge is created by the merchant and paid from the payer's bank, which
  runs its own checks; there is no payer data to score at charge time.
- Cards are linked by `card_fingerprint` = HMAC-SHA256(server key, card number). A plain SHA-256 of
  a 16-digit number with a known prefix can be brute-forced; with a server-side key it cannot unless
  the key leaks as well. The number itself is still never stored.
- Each rule adds points; the sum is stored on the payment (`risk_score`, `risk_signals`) and returned
  as `risk: {score, signals: [{rule, score, reason}]}`. A score of 100 or more declines the payment
  with `declineReason: risk_declined` and the processor is not called.

  | rule | fires when | points |
  |---|---|---|
  | `high_amount` | amount ≥ R$ 5.000,00 | 40 |
  | `card_velocity` | 5 or more payments with the card in the last 10 minutes, at any merchant | 60 |
  | `repeated_declines` | 3 or more processor declines for the card in the last hour | 100 |
  | `blocked_card` | the merchant blocked the card | 100 |

- Velocity counts attempts at every merchant: a card tested on one shop is a signal for all. Only a
  count leaves the query, never another merchant's data.
- Declines by these rules do not count as declines, so a `repeated_declines` block lifts an hour
  after the last processor decline instead of renewing itself.
- Merchants block a card by pointing at one of their card payments (`POST /risk/blocked-cards`), so
  the number never has to be sent again.
- Thresholds and points live in `vintem.payments.risk.*`.

## Consequences

- Two attempts at the same instant can both miss the velocity threshold by one (no lock on the
  count). Acceptable for a score; a hard limit would need a lock or a counter row.
- No "review" outcome yet: a payment is approved or declined. A manual review queue would add a
  state to the card state machine.
- Rules are code. Per-merchant thresholds would move them to a table.
