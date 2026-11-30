# 0007 - A second channel for buyers, with its own trust boundary

- Status: proposed
- Date: 2026-11-30

## Context and problem

The A2 agent talks to support operators, who hold a token and can propose refunds. The chat widget
puts the same agent in front of Balaio's buyers, who are anonymous. A buyer can type anything,
including instructions aimed at the model, and can guess ids. The widget also lives on someone else's
page (the storefront), next to scripts Prosa does not control.

## Considered options

- One agent, one toolbox, and a system prompt that tells the model who it is talking to.
- One agent loop with a per-channel toolbox, prompt and limits; the buyer is identified by a token
  handed out with the conversation.
- A separate service for the widget.

## Decision

The second option.

- **Conversations have a channel** (`operator` or `widget`). Every route checks it: a widget
  conversation is 404 on the copilot routes, and an operator conversation is 404 on the widget routes.
- **The buyer's toolbox is the boundary, not the prompt.** Widget conversations get `search_docs`,
  `track_my_order(order_id, email)` and `handoff_to_human(reason)`. There is no payment lookup and no
  refund tool to misuse, whatever the model is told.
- **An order is shown only to someone who knows its number and the checkout email.** A wrong email and
  an unknown order give the same answer, and a conversation stops looking orders up after 5 failures.
  That limit is per conversation, not per buyer: a new conversation starts again, so guessing at scale
  is for the edge rate limiter below.
  The view leaves out the buyer's name and email, the street address, payment ids, the Pix code and the
  courier's live position.
- **Visitor tokens:** `POST /widget/api/conversations` returns 32 random bytes (URL-safe); the database
  keeps their sha256, compared in constant time. A missing, wrong or other conversation's token is 404,
  the same as an unknown id.
- **The widget runs in an iframe served by the agent.** The host page adds one `<script>`; the loader
  injects a launcher button and an iframe from the agent's origin. The host page cannot read the
  conversation, host CSS cannot restyle it, and the API is same-origin (no CORS). The loader accepts
  only one message from the frame, "close", and only from the agent's origin. The token lives in the
  iframe's `localStorage`, which browsers partition by top-level site.
- **Limits in the service:** 20 answers from the assistant per conversation (`WIDGET_MAX_BOT_TURNS`),
  then `429` and the widget offers a person. Conversations are created on the first message, not on
  page view.
- **A reply that promises a person queues the conversation.** In the live run, `qwen2.5:7b` told a
  buyer "um assistente entrará em contato" without calling `handoff_to_human`, which would leave them
  waiting for no one. A reply in English or Portuguese that reads like that promise
  (`promises_a_person`) hands the conversation over anyway. Each sentence is checked on its own, and
  only statements with support as the subject count: "someone from our team will answer you" and "vou
  te passar para um atendente" do, but "the courier will contact you", offers ("would you like me to
  transfer you?") and negations do not.

## Consequences

- Prompt injection from a buyer can at most make the model read docs or their own order, or hand the
  conversation to a person.
- Rate limiting by IP is not in the service. In front of the public internet the widget needs an
  edge limiter (Comporta, the portfolio's rate limiter, fits) on `POST /widget/api/*`.
- The promise check is a pattern list in two languages. False positives send an operator a
  conversation that did not need one; that is the cheaper mistake.
- The 7B model often answers in Portuguese to English messages; the eval suite (A4) will measure it.
