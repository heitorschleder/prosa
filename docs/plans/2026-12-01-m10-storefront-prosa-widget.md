# M10 — Storefront embeds the Prosa widget Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Balaio's storefront loads Prosa's chat widget when `PROSA_WIDGET_URL` is set (no tag when unset); `vitrine` sets it when Prosa runs; Prosa's widget demo stops injecting the tag.

**Architecture:** The shop layout (buyer pages only, not the seller dashboard) reads `PROSA_WIDGET_URL` on each request, validates it as an absolute http(s) URL and renders a `next/script` tag (`afterInteractive`, so client navigation loads it once). The seller dashboard is a separate app area: the header's "Seller dashboard" link becomes a full navigation so the widget's launcher (appended to `<body>` by the loader) does not follow the seller. Three PRs: balaio (main), vitrine, prosa.

**Tech Stack:** Next.js 16 app router, vitest, Playwright (balaio); Python 3 unittest (vitrine); Playwright demo (prosa).

**Spec:** `docs/superpowers/specs/2026-11-29-portfolio-roadmap-design.md`; backlog item M10 in `docs/superpowers/plans/2026-11-29-roadmap-backlog.md`.

## Global Constraints

- Everything local; `docker compose up` works on a fresh clone with no extra setup. Unset variable → behaviour identical to today.
- Read at request time (like `SHIPPING_PUBLIC_URL`), never baked into the build.
- English in code/README/ADR; `docs/how-it-works.pt-BR.md` in Portuguese.
- `docs/DESIGN-RULES.md` §10 self-review; screenshots at 390 and 1440 px.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- `PROSA_WIDGET_URL` set to garbage (`prosa`, `javascript:alert(1)`, relative path) → no tag, a server warning, page renders. (Task 1 tests.)
- Empty string (compose's `${PROSA_WIDGET_URL:-}`) → treated as unset. (Task 1 test.)
- Prosa down while the variable is set → script fails to load, storefront unaffected, no console-visible broken UI. (Task 2 e2e with a route that aborts.)
- Shopper goes from storefront to seller dashboard → no launcher on the dashboard. (Task 2 e2e.)
- Client navigation between shop pages → exactly one launcher. (Task 2 e2e; the loader also guards.)

---

### Task 1: `widgetScriptUrl` (balaio)

**Files:** Create `apps/web/lib/prosa-widget.ts`, `apps/web/lib/prosa-widget.test.ts`.

**Interfaces:** Produces `widgetScriptUrl(value: string | undefined, warn?: (message: string) => void): string | null`.

- [ ] Tests: `undefined` → null; `""` and `"  "` → null, no warning; `"http://127.0.0.1:8611/widget/widget.js"` → same string; `https://…` → same; `"prosa"`, `"/widget.js"`, `"javascript:alert(1)"`, `"ftp://x/w.js"` → null and `warn` called once with a message naming `PROSA_WIDGET_URL`.
- [ ] Run `npx vitest run lib/prosa-widget.test.ts` → FAIL (module missing). Implement with `new URL` + protocol check. Run → PASS. Commit.

### Task 2: Shop layout renders the tag; e2e (balaio)

**Files:** Create `apps/web/app/(shop)/ProsaWidget.tsx` (server component returning `<Script src id="prosa-widget" strategy="afterInteractive" />` or null); modify `app/(shop)/layout.tsx` (render it after `<main>`; "Seller dashboard" becomes `<a href="/seller">` with a comment why); create `apps/web/e2e/prosa-widget.spec.ts`.

- [ ] e2e (runs against the stack; the spec reads `PROSA_WIDGET_URL` from the test's env, which must match the stack's):
  - unset → home page has no `script[src*="widget.js"]` and no `[data-prosa-launcher]`;
  - set → `page.route(PROSA_WIDGET_URL)` is left alone; home shows button "Chat with support"; navigate client-side to a product page → still exactly one launcher; click "Seller dashboard" → no launcher;
  - set, but the widget URL aborted via `page.route(...).abort()` → storefront heading still visible, no launcher, no page error.
- [ ] Verify FAIL against the current stack started with `PROSA_WIDGET_URL` (no tag yet); implement; rebuild web (`docker compose up -d --build web`) with the variable; PASS. Also run the full e2e with it unset.
- [ ] Commit.

### Task 3: compose, docs (balaio)

- [ ] `compose.yaml` web: `PROSA_WIDGET_URL: ${PROSA_WIDGET_URL:-}`.
- [ ] README: env var row + a "Support chat (Prosa)" paragraph; ADR 0014 "Prosa widget on the storefront" (shop layout only, request-time, validated, full navigation to seller dashboard, Prosa down = no launcher); pt-BR guide paragraph.
- [ ] Screenshots 390/1440 of home and product page with the widget (Prosa running or loader served locally). Commit.

### Task 4: vitrine sets it

**Files:** `vitrine/environment.py`, `vitrine/cli.py`, `tests/test_environment.py`, README.

**Interfaces:** `stack_env(key, state, environ, ollama_up=host_ollama_up, starting: Collection[str] = ())`; `PROSA_WIDGET = "http://127.0.0.1:8611/widget/widget.js"`.

- [ ] Tests: market with `"assist"` in `starting` → includes `PROSA_WIDGET_URL: PROSA_WIDGET`; without assist → no key; user's own `PROSA_WIDGET_URL` in environ → not overridden. FAIL, implement, PASS; `_up` passes `[s.key for s in stacks]`. Full suite green. README line. Commit.

### Task 5: Prosa demo stops injecting

**Files:** `apps/web/demo/widget.demo.ts`, `README.md`.

- [ ] Remove `addScriptTag`; after `goto`, expect the "Chat with support" button (timeout 10 s) and fail with a message telling to start Balaio with `PROSA_WIDGET_URL` (or via vitrine). README: replace "does not embed … the demo adds the one script tag" with how the storefront embeds it. Typecheck + lint. Commit.
