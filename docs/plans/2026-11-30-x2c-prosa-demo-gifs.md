# X2c — Prosa demo GIFs and architecture diagrams Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prosa's README opens with two recorded demos: a Balaio buyer using the chat widget and
being handed to a person, and an operator taking that handoff in the console and refunding through
the copilot. Mermaid diagrams replace the three ASCII sketches. `npm run demo` records both again.

**Architecture:** The X2a/X2b approach (vintem#11, balaio#7). Playwright specs under
`apps/web/demo/` with their own `playwright.demo.config.ts`, so `npm run e2e` never runs them. They
record the real UI against the running stacks: Prosa (`docker compose up`, host Ollama
`qwen2.5:7b`), Balaio and Vintém. Each run seeds its own sample data through the public APIs (a
seller, a product, an order paid by Pix through Vintém's sandbox bank), then `scripts/demo-gif.sh`
(copied from balaio) turns the `.webm` into a GIF in `docs/images/`.

**Tech Stack:** Playwright 1.65 (already in `apps/web`), ffmpeg, Mermaid.

**Spec:** `docs/superpowers/specs/2026-11-29-portfolio-roadmap-design.md` (§2 "README em inglês com
vídeo/GIF de demo", "arquitetura documentada (ADRs, diagramas)"; §3 "a demo é vídeo/GIF gravado").

## Global Constraints

- Everything local: Prosa, Balaio and Vintém compose stacks, Ollama on the host. No hosted services; no Claude API.
- Public text in English. Sample seller labelled "(sample)" (DESIGN-RULES "Seed data").
- Demos never fake UI or answers: every reply on screen comes from the real model and services.
- Balaio's storefront does not embed the widget. The demo adds the widget's one script tag to the real storefront page with `page.addScriptTag`, exactly what a merchant's page would contain, and the README says so. Do not change Balaio in this item.
- No new runtime dependencies. ffmpeg is a documented prerequisite for recording.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- The model is not deterministic. Assertions check what the code guarantees (a reply bubble appears, the tool was called per the operator API's `toolCalls`, a pending action exists), never the model's wording. Handoff uses the "Talk to a person" button, not the model's judgement.
- Re-runs: each run seeds a fresh seller/order and closes every conversation it opened, so the handoff queue is empty for the next run. Each spec passes twice in a row.
- Leftover waiting/assigned handoffs from other runs would show in the console GIF. The console demo stops with a clear message when the queue is not empty, unless `DEMO_CLEAR_QUEUE=1` (same opt-in pattern as balaio's `DEMO_CLEAR_AVAILABLE`), which closes them as operator "Demo dispatcher".
- Refund really lands: after "Confirm refund" the demo checks Vintém's payment shows `refundedMinor == 2490`.
- Demo specs excluded from `npm run e2e` (different `testDir`) and from vitest (`src/**` only); covered by lint and typecheck (`tsconfig` includes `demo`).

---

### Task 1: `scripts/demo-gif.sh`

**Files:** Create `scripts/demo-gif.sh`, `scripts/demo-gif.test.sh` (copied from balaio `x2b-demo-gifs-diagrams`, same interface).

- [ ] Add the test first; `bash scripts/demo-gif.test.sh` → FAIL (script missing).
- [ ] Add the script; test → `all passed`.
- [ ] Commit `feat(demo): script to turn recorded videos into GIFs`.

### Task 2: Widget and console demos (`apps/web`)

**Files:**
- Create: `apps/web/playwright.demo.config.ts`, `apps/web/demo/record.ts`, `apps/web/demo/sandbox.ts`, `apps/web/demo/widget.demo.ts`, `apps/web/demo/console.demo.ts`
- Modify: `apps/web/package.json` (`"demo": "playwright test -c playwright.demo.config.ts"`), `apps/web/tsconfig.json` (include `demo`)
- Output: `docs/images/demo-widget.gif`, `docs/images/demo-console.gif`

**Interfaces (`demo/sandbox.ts`):**
- `servicesAreUp(): Promise<string | null>`: null, or the name of the first service whose health check fails (Prosa agent `:8611/health`, Vintém `:8411/actuator/health`, Balaio orders `:8421/actuator/health`, Balaio web `:8423`).
- `placePaidOrder(): Promise<{ orderId: string; productId: string; paymentId: string }>`: new seller `Café Monte Verde (sample)`, product `Café moído para coado 250 g` R$ 24,90 (`cafe`), stock 5, cart with 2, checkout as `Ana Lima` / `ana@example.com` in Curitiba, Pix paid through `/sandbox/pix/{txid}/pay`, waits for `CONFIRMED` (60 s). Same calls as balaio's `demo/order.ts`.
- `startHandoff(text: string): Promise<{ id: string; token: string }>`: widget API conversation, one customer message sent while in `waiting` (handoff first, then the message, so the model is not called).
- `operator(name)` helpers over the handoff API: `queue(status)`, `claim(id)`, `reply(id, text)`, `close(id)`.
- `refundedMinor(paymentId): Promise<number>` from Vintém.

- [ ] **Step 1:** Config like balaio's web demo config: `testDir: "demo"`, `testMatch: "*.demo.ts"`, 1 worker, viewport and video 1280x720, slowMo 250, timeout 300 s (model turns take ~15 s). No webServer.
- [ ] **Step 2:** `widget.demo.ts` — `records a buyer tracking an order and asking for a person`:
  - Skip with the reason when a service is down. Seed `placePaidOrder()`.
  - Open the product page on the storefront (`/products/<productId>` or the route Balaio uses), `addScriptTag` the widget loader, open "Chat with support".
  - Type (pressSequentially) `Oi! Onde está meu pedido <orderId>? Comprei com ana@example.com` → "The assistant is answering…" → an assistant reply appears (wait up to 90 s). Check through the operator API (`GET /handoffs/{id}` after handoff) that `track_my_order` was called.
  - Press "Talk to a person" → "Waiting for a person…". Type `Um dos dois pacotes chegou rasgado.`.
  - Operator `Rita` claims and replies through the handoff API: `Oi Ana, aqui é a Rita. Vou devolver o valor do pacote rasgado.` → widget shows "Rita from support is here." and the reply. Hold, save `demo-widget` at width 960, then close the handoff.
- [ ] **Step 3:** `console.demo.ts` — `records an operator taking a handoff and refunding through the copilot`:
  - Skip when a service is down. Queue check / `DEMO_CLEAR_QUEUE=1` (Review Focus). Seed `placePaidOrder()`, then `startHandoff("Pedido <orderId>: um dos dois pacotes de café chegou rasgado. Quero o dinheiro de volta.")`.
  - On screen: sign in as `Rita` with the sandbox token → queue row → Open → Claim → reply `Oi Ana, vou ver isso agora.` → copilot: `Order <orderId>: one of the two packs arrived torn. Refund R$ 24,90 for it.` → wait for "Waiting for your confirmation" (90 s) → Confirm refund → "Refunded" → Close conversation.
  - Assert `refundedMinor(paymentId) == 2490`. Save `demo-console` at width 960.
- [ ] **Step 4:** Run `npm run demo` twice → PASS both, GIFs ≤ 4 MB. Extract frames and look at them.
- [ ] **Step 5:** `npm run lint && npm run typecheck && npm test && npm run build` green; `npx playwright test --list` does not list demos.
- [ ] **Step 6:** Commit `feat(web): recorded demos of the chat widget and the operator console`.

### Task 3: README — demos and Mermaid diagrams

- [ ] Replace the screenshot table with a "Demo" section: both GIFs with alt text, a sentence that replies are the real `qwen2.5:7b` in real time (about 15 s a turn), that the widget script is added to Balaio's storefront by the demo, and how to record again (stacks up, `cd apps/web && npm run demo`, ffmpeg).
- [ ] Replace the three ASCII sketches with Mermaid, checked against the code and ADRs 0003–0008:
  - `flowchart LR` knowledge: corpus → chunk → embed (Ollama) → Postgres pgvector + tsvector → vector rank + text rank → RRF.
  - `flowchart LR` agent: operator → agent loop ↔ model; tools → knowledge / Vintém / Balaio; `propose_refund` → PENDING action; confirm → row lock → Vintém refund with `prosa-action-<id>`.
  - `sequenceDiagram` widget and handoff: buyer → widget iframe → widget API → (bot) agent loop with customer tools / (waiting, assigned) stored for the person; polling with `after=`; operator claim (row lock, one winner, 409) → reply → close.
- [ ] Render each block from the README with the cached `mmdc` → no parse errors; look at the SVG/PNG.
- [ ] Commit `docs: demo GIFs and Mermaid diagrams in the README`.

### Task 4: Verify and open the PR

- [ ] Full suite: each Python service `uv run pytest -q` + ruff + mypy (unchanged code, sanity), web `lint/typecheck/test/build/e2e`, `bash scripts/demo-gif.test.sh`.
- [ ] §10 self-review; inspect GIF frames for leftover data, wrong labels, unreadable text.
- [ ] Code review, fixes, copy this plan to `docs/plans/`, push, open `[X2c] ...`.
