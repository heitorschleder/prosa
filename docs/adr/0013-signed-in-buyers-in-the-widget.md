# 0013 - Signed-in Balaio buyers in the widget, through Balaio's support pass

- Status: proposed
- Date: 2026-12-08
- Amends: ADR 0007

## Context and problem

ADR 0007 treats every widget visitor as anonymous: `track_my_order` shows an order only to someone who
types its number and the checkout email. Balaio now has buyer accounts (Balaio ADR 0019). A buyer
who is signed in on the storefront and asks "where is my order?" should not have to dig out a UUID.
Prosa must still never trust the host page or the model about who the buyer is.

## Considered options

- **The host page passes the buyer's email.** Anyone can type any email into a page's script, so it
  proves nothing.
- **A signature with a secret shared by Balaio and Prosa** (Balaio signs the buyer id). Prosa would
  still need a Balaio endpoint to list that buyer's orders, and both stacks would need the same secret.
- **Balaio's support pass.** Each Balaio session has a second, read-only token (`sp_...`) that answers
  `GET /support/orders` with that buyer's 5 newest orders. Balaio decides; Prosa only carries it.

## Decision

The third option.

- The storefront writes the pass into its pages as `<meta name="prosa-buyer-pass">`, only while a
  buyer is signed in. The loader reads it when the frame loads and on every open, and posts
  `{type: "prosa:buyer", pass}` to the frame, addressed to Prosa's origin. The frame accepts that
  message only from its parent window, keeps the pass in memory (never in `localStorage`), and sends
  it as `X-Balaio-Buyer-Pass` when it creates a conversation and with each message.
- The chat itself is kept in the frame's `localStorage` so it survives page loads. Once a conversation
  was used with a pass, the frame records a fingerprint of that pass (FNV-1a, not the pass). When the
  page later has no buyer, or a different one, the frame drops the conversation and starts a new one,
  so the next person on a shared computer does not see the previous buyer's orders.
- Each message stores the header's value on the conversation (`buyer_pass`), or clears it when there
  is none, so signing out on Balaio also ends it here at the next message. A value that does not look
  like `sp_...` counts as no pass.
- `track_my_order` takes `order_id` and `email` as optional.
  - Called with no arguments and a pass Balaio accepts, it returns the newest order (the same view as
    before) and a short list of the others.
  - Without a pass, or with one Balaio refuses, it tells the model the buyer is not signed in and to
    ask for the number and the email. That is not a failed lookup.
  - With an order id from the buyer's own list, no email is needed. Any other id still needs the
    checkout email and still counts toward the 5-failure limit.
- The customer prompt tells the model to call `track_my_order` with no arguments first. In the live
  run `qwen2.5:7b` asked a signed-in buyer for the order number anyway. So, like the forced
  documentation search (ADR 0011), when a signed-in buyer's message is about an order (English or
  Portuguese words such as "order", "delivery", "pedido", "encomenda", "cadê") and the model answers
  with no tool, the agent calls `track_my_order` once and lets the model answer again. A message that
  names an order id is left to the model. Like the forced search, this runs only with Ollama: a made-up
  tool call is never replayed to Claude (ADR 0011). See `docs/screenshots/e5-widget-signed-in.png`.

## Consequences

- Prosa learns nothing it can reuse: the pass reads only that buyer's 5 newest orders, cannot change
  anything, and ends when the buyer signs out on Balaio.
- The host page's scripts can read the pass. That is Balaio's trade-off (its ADR 0019): it gives
  access to what the buyer's own order links already show.
- An old Balaio without `/support/orders` answers 404 there, which the tool reports as an error. The
  buyer can still give the number and email.
- The pass is stored on the conversation while the buyer is signed in. Operators never see it; the
  console does not read that column.
