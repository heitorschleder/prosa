# 0008 - Handoff queue on the conversation row, and polling

- Status: proposed
- Date: 2026-11-30

## Context and problem

A buyer can ask for a person at any time, and the model can hand a conversation over. Operators take
conversations from a queue; two of them must never answer the same buyer at once. The buyer needs to
see the operator's replies without reloading.

## Considered options

- State: a separate `handoffs` table, or columns on `agent.conversations`.
- Claims: optimistic version column, `UPDATE … WHERE status = 'waiting'`, or lock the row and decide.
- Updates to the browser: WebSocket, Server-Sent Events with `LISTEN/NOTIFY`, or polling with a cursor.

## Decision

- **State on the conversation row:** `bot → waiting → assigned → closed`, plus reason, timestamps and
  `assigned_to`. A conversation has at most one handoff, so a second table would only add a join.
- **Every transition locks the row** (`SELECT … FOR UPDATE`) and decides from what it read. Two claims
  at once go one after the other; the second sees `assigned` and gets `409 "<name> has this
  conversation"`. Claiming again as the holder is a no-op. Only the holder can reply, return the
  conversation to the queue, or close it (a waiting one can be closed by anyone).
- **The bot stops after a handoff.** The agent loop checks the status when it starts and again, under
  the same row lock, when it writes the turn. A buyer who presses "Talk to a person" while the model is
  still answering wins: the late answer is dropped and the turn gets `409`; the widget keeps the
  unsent text.
- **Operators name themselves** (1–60 characters) with each request. The sandbox has one shared
  operator token, so the name is not verified; it decides who holds a conversation and is shown to the
  buyer.
- **Polling with a cursor:** `GET /widget/api/conversations/{id}?after=<messageId>` every 2 s while the
  widget is open and the page is visible; the console polls the queue every 5 s and an open
  conversation every 2 s. Message ids come from one sequence, so `after` never skips a message.

## Consequences

- One request type, no long-lived connections, nothing to configure in a proxy.
- A reply reaches the buyer within about 2 s. Every open widget costs one small query every 2 s; at
  support-chat volumes that is fine. The upgrade path is SSE fed by `LISTEN/NOTIFY` on message insert,
  which keeps the same cursor.
- A closed conversation stays closed; the buyer starts a new one.
