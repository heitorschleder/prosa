# U7 — Prosa widget and operator console on Trama 0.2.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Prosa chat widget and operator console adopt Trama 0.2.0 (icons, avatars, status badges, empty states, the Prosa theme) and get the "visual richness" redesign the owner asked for.

**Architecture:** The chat frame stays vanilla DOM (it appends messages once into a live region and keeps composer focus across polls; a React rewrite would risk that for no gain). It uses Trama's CSS classes (`tr-avatar`, `tr-icon`, `tr-badge`, `tr-button`, `tr-empty`) and lucide's vanilla package (`lucide@1.84.0`, the same release as Trama's `lucide-react`) for icons. The console is React and uses Trama components directly. One backend change: the copilot history (`GET /conversations/{id}`) reports `isError` per tool call, so restored tool-call cards show their real result.

**Tech Stack:** Vite 8, React 19, TypeScript strict, Vitest + Testing Library, Playwright; Python 3.12 FastAPI + psycopg (agent), pytest with Testcontainers.

**Spec:** `docs/superpowers/plans/2026-11-29-roadmap-backlog.md` item U7, and `docs/DESIGN-RULES.md` "Visual richness".

## Global Constraints

- One icon library: lucide (`lucide-react` 1.84.0 for the console, `lucide` 1.84.0 for the frame and loader), exact pins. Sizes and stroke from Trama's `.tr-icon` classes.
- An icon never carries meaning alone: label next to it or an accessible name.
- No emoji, no gradients/glows, no invented metrics, no button without a backend.
- Theme: Trama `themes/prosa.css` (wine accent `#83325e`) for frame and console; the loader copies those values (host page does not load Trama).
- Motion ≤200 ms and off under `prefers-reduced-motion`.
- Public text in English. Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Keep every accessible name the e2e and demo rely on: heading "Support", buttons "Close", "Send", "Talk to a person", "Start a new conversation", "Chat with support", "Claim", "Return to queue", "Close conversation", "Send reply", "Ask", "Confirm refund", "Reject", link "Open", tab names, label "Reply to the customer", "Ask the copilot", and the status lines.

## Review Focus

- Polls every 2 s must not re-render bubbles or steal composer focus — existing view tests keep passing; new header avatar updates in place.
- Operator name with no letters (e.g. "(sample)") → avatar shows "?" not a crash (Trama `initials` handles; use it, do not reimplement).
- Unknown tool name in a trace (provider adds a tool later) → generic card with a `Wrench` icon and the raw name, not a crash. Test in Task 4.
- Wait-time badge with `handoffAt: null` → "—" without a tone badge. Test in Task 5.
- Copilot history from before this change (no `isError`) → card shows no result badge rather than a false "Done". Test in Task 4.

---

### Task 1: Trama 0.2.0, lucide pins, Prosa theme, Prosa mark

**Files:**
- Modify: `apps/web/package.json`, `apps/web/package-lock.json`, `apps/web/vendor/` (tarball 0.1.0 → 0.2.0 via `npm run vendor -- ../prosa/apps/web` in trama)
- Modify: `apps/web/src/widget/frame.ts`, `apps/web/src/console/main.tsx` (import `themes/prosa.css` instead of balaio)
- Create: `apps/web/src/brand/mark.ts` — `MARK_PATHS: string[]` (SVG path data, viewBox 0 0 24 24) and `markSvg(className: string): SVGSVGElement`
- Create: `apps/web/src/brand/Mark.tsx` — `Mark({ size }: { size: "sm" | "md" | "lg" })`, decorative (`aria-hidden`)
- Create: `apps/web/src/widget/icons.ts` — `icon(node: IconNode, size: "sm"|"md"|"lg"): SVGElement` using lucide's `createElement`, adds `tr-icon tr-icon--<size>`, `aria-hidden="true"`, `focusable="false"`
- Test: `apps/web/src/widget/icons.test.ts`

- [ ] Test: `icon(Send, "md")` returns an `svg` with classes `tr-icon tr-icon--md`, `aria-hidden="true"`; `markSvg("x")` returns svg with class `x` and `aria-hidden`.
- [ ] Run, fails; implement; passes. Full `npm test`, lint, typecheck, build green (theme swap must not break tests).
- [ ] Commit.

### Task 2: Widget frame — header avatar/status, bubbles, typing indicator, icons

**Files:** Modify `apps/web/src/widget/view.ts`, `widget.css`; Test `view.test.ts`

- Header: avatar slot (Prosa mark in accent circle while `new|bot|waiting|closed`; operator's `tr-avatar` initials when `assigned`), `h1` "Support", subtitle `pw-who` with a decorative status dot and text: new/bot "Assistant", waiting "Waiting for a person", assigned "`<name>`, support", closed "Conversation closed". Close button: X icon + accessible name "Close" (visually icon-only, `aria-label`).
- Status bar keeps the explanatory line; "Talk to a person" gets a `Headset` icon.
- Empty state: `MessagesSquare` icon, title "Ask the assistant", existing text.
- Messages: assistant/operator bubbles left with a small avatar (mark / initials), customer right; author + `<time>` kept (labels "You", "Assistant", "Ana (support)").
- Typing indicator: when pending and status not waiting/assigned, a bubble with three animated dots (aria-hidden) plus visible text "The assistant is answering…" in `role="status"`.
- Send: `SendHorizontal` icon + "Send". Restart: `MessageSquarePlus` icon.

- [ ] Tests: assigned to "Ana" → header has `img` named "Ana" with text "A" and subtitle "Ana, support"; bot → subtitle "Assistant"; operator message has avatar `aria-hidden` initials; pending → `.pw-typing` visible containing "The assistant is answering…"; header avatar node is the same element across two `update` calls with the same status (no re-render).
- [ ] Fail → implement → pass; commit.

### Task 3: Loader — launcher icon and Prosa colours

**Files:** Modify `apps/web/src/widget/loader.ts`, `loader.test.ts`

- Launcher: `MessageCircle` icon + "Help"; while open the icon is `X` (label "Help" stays; `aria-expanded` conveys state). Colours from `themes/prosa.css` (accent `#83325e`, hover `#6a284c`, focus `#a3427a`, border `#dcd8db`), radius 999px pill, `--shadow-2`-like shadow.
- [ ] Test: launcher contains an `svg[aria-hidden="true"]`; after click the svg is swapped (data-icon `close`) and back after close message.
- [ ] Fail → implement → pass; commit.

### Task 4: Tool-call cards (console) + backend `isError` in copilot history

**Files:**
- Modify: `services/agent/src/prosa_agent/conversations.py` (`transcript`: select `tool_call_id`, `is_error`; each assistant `toolCalls` entry gets `isError` from the matching tool row; absent row → omit)
- Test: `services/agent/tests/test_agent.py::test_transcript_reports_tool_errors`
- Create: `apps/web/src/console/ToolCallCard.tsx` — `ToolCallCard({ call }: { call: ToolCallTrace })`, `TOOLS: Record<string, { icon: IconComponent; label: string; detail(args): string | null }>`: `search_docs` BookOpen "Searched the docs" (query), `get_payment` CreditCard "Looked up a payment" (payment_id), `track_order` Truck "Tracked an order" (order_id), `track_my_order` Truck "Looked up the customer's order" (order_id), `propose_refund` Undo2 "Proposed a refund" (amount via `formatMinor` + payment id), `handoff_to_human` Headset "Handed over to a person" (reason); unknown → Wrench + raw name. Result: `isError === true` → StatusBadge "Failed" danger; `false` → "Done" success; `undefined` → none.
- Modify: `api.ts` (`ToolCallTrace.isError?: boolean`; `copilotHistory` returns `lines: CopilotLine[]` where `CopilotLine = {role:"operator"|"copilot", text} | {role:"tool", call: ToolCallTrace}` in transcript order), `Copilot.tsx` (renders tool lines as cards between the question and reply; POST turn appends question, tool cards, reply), `Conversation.tsx` ("What the assistant looked up" lists cards).
- Tests: `ToolCallCard.test.tsx` (each known tool's label + icon present; unknown name; three result states), `Copilot.test.tsx` (after Ask, "Proposed a refund" card with "Done" appears before the reply; history without `isError` shows no badge).
- [ ] Python test fails → implement → pass (`uv run pytest tests/test_agent.py -k transcript`, ruff, mypy). Commit.
- [ ] Web tests fail → implement → pass. Commit.

### Task 5: Console — header identity, queue badges/avatars/icons, conversation page

**Files:** Modify `App.tsx`, `Queue.tsx`, `Conversation.tsx`, `Transcript.tsx`, `Copilot.tsx`, `SignIn.tsx`, `console.css`, `format.ts`; Tests `Queue.test.tsx`, `Conversation.test.tsx`, `format.test.ts`

- Header: Mark + "Prosa" + muted "Support console", SandboxTag, Avatar(operator, decorative) + "Signed in as …" + Sign out with `LogOut` icon.
- `waitTone(iso, now): Tone | null` in `format.ts`: null when iso null; <5 min "neutral", 5–14 "warning", ≥15 "danger".
- Queue: tabs with icons (Clock Waiting, MessagesSquare In progress, CircleCheck Closed); waiting column = StatusBadge with `Clock` icon and `since()` label (closed tab: plain text); customer cell = neutral icon avatar (`UserRound`, decorative) + last message preview; "Assigned to" = Avatar sm decorative + name; row "Open" link with `ArrowRight` icon; EmptyState icons (Inbox, MessagesSquare, Archive).
- Conversation: back link `ArrowLeft`; actions with icons (Claim `Hand`, Return `Undo2`, Close `CircleCheck`); transcript lines get avatars (customer `UserRound`, assistant Mark, operator initials) and bubbles; reply Send icon; Copilot heading with Mark, proposed-refund card with `Undo2` icon, Ask with `Send` icon.
- SignIn: Mark above heading, `KeyRound` adornment not needed (keep fields plain).
- [ ] Tests: `waitTone` thresholds (4→neutral, 5→warning, 15→danger, null→null); queue row shows badge "4 min" with warning tone class? (use fixed `now` via `since`), assigned-to shows avatar "B"; closed tab has no badge; conversation transcript shows operator initials avatar.
- [ ] Fail → implement → pass; full web suite; commit.

### Task 6: Docs, screenshots, GIFs, CLAUDE.md

- Copy current `docs/screenshots/*.png` to `docs/screenshots/u7/before/`; run `SCREENSHOTS=1 npm run e2e -- screenshots`; copy results to `docs/screenshots/u7/after/`; inspect every image at 390 and 1440.
- `npm run e2e` all green. `npm run demo` if Prosa/Balaio/Vintém stacks and Ollama are available; else record why in the PR.
- ADR `docs/adr/0010-ui-identity-and-icons.md` (Prosa theme, mark, vanilla lucide in frame, host-themed widget as possible follow-up). README "Chat widget and handoff" mentions the redesign; CLAUDE.md gets the "Visual richness" section verbatim; how-it-works.pt-BR one paragraph.
- Commit.
