# E5 — Balaio buyer accounts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Buyers on Balaio can sign up and sign in with email and password, see "My orders" with status and
tracking, get name/CPF/address pre-filled at checkout, still check out as guests, and Prosa's widget
knows the signed-in buyer so `track_my_order` needs no order id.

**Architecture:** Accounts live in the orders service (it already owns buyers' orders): `buyer_account`,
`buyer_session` and a per-email sign-in throttle, BCrypt via `spring-security-crypto` (same as Vintém's
wallet). A session token (`bs_…`) is the web app's httpOnly cookie; each session also carries a
read-only **support pass** (`sp_…`), which Balaio's page hands to Prosa's widget through a
`<meta name="prosa-buyer-pass">` tag. Prosa calls `GET /support/orders` on Balaio with that pass, so
Balaio stays the authority and no shared secret is needed. Two PRs: `balaio` (E5) and `prosa` (E5,
widget side). `vitrine` needs no change.

**Tech Stack:** Spring Boot 3.5 / Java 21 / Postgres 16 / Flyway (orders), Next.js 16 + trama (web),
FastAPI + psycopg (Prosa agent), TypeScript widget loader (Prosa web).

**Spec:** `docs/superpowers/plans/2026-11-29-roadmap-backlog.md` item E5; `docs/DESIGN-RULES.md`.

## Global Constraints

- Java 21, Spring Boot 3.x, Postgres 16; Web Next.js + TypeScript strict, Node 22; Prosa Python 3.12.
- Public text in English; `docs/how-it-works.pt-BR.md` in Portuguese.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Sandbox only: no e-mail verification, labelled as sandbox in the UI.
- Icons: lucide-react via trama `Icon`, always beside a label or with an accessible name.
- Balaio migration is **V7** and ADR **0019** (E4, balaio#19, takes V6 and ADR 0018; merge E4 first).

## Review Focus

1. Unknown email vs wrong password: same 401, same BCrypt cost, same lockout (enumeration). Test in Task 1.
2. Email case/whitespace: `Ana@Example.com ` signs in to `ana@example.com`. Test in Task 1.
3. Checkout with an expired/forged buyer token: 401, never silently a guest order. Test in Task 2.
4. A support pass from a signed-out session stops working at once. Test in Task 3.
5. Prosa: no-argument `track_my_order` without a pass must not count as a failed lookup and must tell
   the model to ask for order number and email. Test in Task 7.

---

## Balaio (`~/projects/portfolio/balaio`, branch `e5-buyer-accounts`)

### Task 1: Accounts, sessions and the sign-in throttle (orders)

**Files:**
- Create: `services/orders/src/main/resources/db/migration/V7__buyer_accounts.sql`
- Create: `services/orders/src/main/java/dev/balaio/orders/buyer/{BuyerController,BuyerService,BuyerRepository,BuyerSessionRepository,BuyerSignInThrottle,BuyerTokens,BuyerAuthInterceptor,BuyerWebConfig,CurrentBuyer,BuyerProperties}.java`
- Modify: `services/orders/build.gradle.kts` (add `org.springframework.security:spring-security-crypto`), `OrdersException.java` (`emailTaken()`, `invalidCredentials()`, `tooManyAttempts(Duration)` with Retry-After), `application.yml` (`orders.buyers.*`)
- Test: `services/orders/src/test/java/dev/balaio/orders/buyer/BuyerAccountTest.java`, `BuyerSignInThrottleTest.java`

**Schema (V7):**
```sql
CREATE TABLE buyer_account (id UUID PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  password_hash TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE buyer_session (id UUID PRIMARY KEY, buyer_id UUID NOT NULL REFERENCES buyer_account (id),
  token_hash BYTEA NOT NULL UNIQUE, support_pass_hash BYTEA NOT NULL UNIQUE,
  expires_at TIMESTAMPTZ NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE TABLE buyer_sign_in_throttle (email_hash BYTEA PRIMARY KEY, failures INT NOT NULL,
  locked_until TIMESTAMPTZ, last_failed_at TIMESTAMPTZ NOT NULL);
ALTER TABLE customer_order ADD COLUMN buyer_id UUID REFERENCES buyer_account (id);
CREATE INDEX customer_order_buyer ON customer_order (buyer_id, created_at DESC) WHERE buyer_id IS NOT NULL;
```

**Interfaces — Produces:**
- `POST /buyers` `{name (1–120), email (≤254, @Email), password (10–128 chars)}` → `201 SessionView`; duplicate email (after `strip().toLowerCase(Locale.ROOT)`) → `409 email-taken`.
- `POST /buyers/sessions` `{email, password}` → `201 SessionView`; bad → `401 invalid-credentials`; locked → `429 too-many-attempts` + `Retry-After`.
- `DELETE /buyers/sessions/current` (Bearer `bs_…`) → `204`.
- `GET /buyers/me` (Bearer) → `BuyerProfile {id, name, email, checkoutDefaults}` (`checkoutDefaults` filled in Task 2; `null` here).
- `record SessionView(String token, String supportPass, Instant expiresAt, BuyerProfile buyer)`.
- `BuyerAuthInterceptor` on `/buyers/me/**` and `DELETE /buyers/sessions/current`; puts `CurrentBuyer(UUID buyerId, UUID sessionId)` in request attribute `CurrentBuyer.ATTRIBUTE`. Missing/bad/expired → `401 unauthenticated`.
- `BuyerService.resolve(String bearerToken): Optional<CurrentBuyer>` (used by Task 2 checkout).
- `BuyerTokens.session()` = `"bs_" + 32 random bytes base64url`, `BuyerTokens.pass()` = `"sp_" + …`, `BuyerTokens.hash(String): byte[]` sha256.
- Properties `orders.buyers.session-ttl` (default `7d`), `max-failed-sign-ins` (5), `lockout` (15m), `bcrypt-strength` (10; tests 4).

- [ ] **Step 1: Write failing tests** `BuyerAccountTest`: `signUpSignsIn` (201, token starts `bs_`, pass `sp_`, `GET /buyers/me` with it returns name/email); `emailIsNormalized` (sign up `Ana@Example.com `, sign in `ana@example.com`); `duplicateEmailIs409EmailTaken`; `shortPasswordIs400`; `wrongPasswordAndUnknownEmailAreTheSame401`; `signOutEndsTheSession` (`/buyers/me` → 401 after DELETE); `expiredSessionIs401` (fixed clock bean from `ClockConfig` advanced past ttl); `passwordHashIsBcrypt` (`password_hash` starts `$2`).
  `BuyerSignInThrottleTest`: `fifthFailureLocksTheEmail` (5×401 then 429 with `Retry-After` ≤ 900, also for the right password); `unknownEmailLocksToo`; `successResetsFailures` (4 fails, success, 4 fails → still 401 not 429); `lockLiftsAfterLockout` (clock + 15m → 201).
- [ ] **Step 2:** `./gradlew :services:orders:test --tests '*buyer*'` → FAIL (404s / compile).
- [ ] **Step 3:** Implement. `BuyerService.signIn` mirrors Vintém's `SessionService`: throttle row keyed by sha256 of the normalized email, decided inside a `TransactionTemplate`, dummy BCrypt hash compared when the email is unknown or locked. Sign-up hashes outside the transaction; unique-violation → `emailTaken()`.
- [ ] **Step 4:** same command → PASS; then `./gradlew :services:orders:test` → PASS.
- [ ] **Step 5:** Commit `orders: buyer accounts, sessions and a per-email sign-in throttle`.

### Task 2: Orders belong to buyers (orders)

**Files:**
- Modify: `order/OrderController.java` (optional `Authorization` header on checkout), `order/CheckoutService.java` (`Buyer` gets `UUID accountId`), `order/OrderRepository.java` (insert `buyer_id`; `listForBuyer`, `latestForBuyer`), `buyer/BuyerController.java`
- Create: `buyer/BuyerOrderSummary.java`, `buyer/CheckoutDefaults.java`
- Test: `buyer/BuyerOrdersTest.java`

**Interfaces — Produces:**
- `POST /carts/{id}/checkout` with `Authorization: Bearer bs_…` → order with `buyer_id`; the order's buyer email is **forced to the account email** (body email ignored). Bad/expired bearer → `401`. No header → guest, as today.
- `GET /buyers/me/orders?limit=` (1–50, default 20) → `[BuyerOrderSummary {id, status, totalMinor, refundedMinor?, currency, createdAt, itemCount, firstItemTitle}]`, newest first.
- `BuyerProfile.checkoutDefaults` = `{taxId, shippingAddress}` from the buyer's newest order, or `null`.

- [ ] **Step 1: Failing tests** `checkoutWithSessionLinksTheOrder` (order appears in `/buyers/me/orders`, `itemCount` = sum of quantities, `firstItemTitle`); `checkoutUsesTheAccountEmail` (body email `other@x.com` → order buyer email = account's); `guestCheckoutStillWorks` (no header → 201, absent from any list); `forgedTokenIs401AndNoOrder` (cart stays OPEN); `anotherBuyerSeesNoneOfMyOrders`; `checkoutDefaultsComeFromTheLatestOrder` (two orders, second address wins; `taxId` 11 digits); `noOrdersMeansNullDefaults`; `limitOutOfRangeIs400`.
- [ ] **Step 2:** run `--tests '*BuyerOrdersTest*'` → FAIL.
- [ ] **Step 3:** Implement; `OrderController.checkout` resolves the bearer via `BuyerService.resolve`, throwing `unauthenticated` on a bad token.
- [ ] **Step 4:** PASS; full orders suite PASS.
- [ ] **Step 5:** Commit `orders: orders belong to signed-in buyers; my orders and checkout defaults`.

### Task 3: Support pass for Prosa (orders)

**Files:** Create `buyer/SupportController.java`; Test `buyer/SupportPassTest.java`.

**Interfaces — Produces:** `GET /support/orders` with `Authorization: Bearer sp_…` → `{buyerName, orders: [OrderView]}` (the 5 newest, full `OrderView` as `GET /orders/{id}`). Unknown/expired pass or a signed-out session → `401`. A session token (`bs_`) is not a pass → `401`.

- [ ] **Step 1: Failing tests** `passListsTheBuyersOrdersNewestFirst`; `atMostFiveOrders`; `passStopsWorkingAfterSignOut`; `sessionTokenIsNotAPass`; `expiredPassIs401`.
- [ ] **Step 2:** FAIL. **Step 3:** implement (lookup by `support_pass_hash` and `expires_at > now`). **Step 4:** PASS + full suite.
- [ ] **Step 5:** Commit `orders: read-only support pass for Prosa's widget`.

### Task 4: Web — sign up, sign in, sign out, header

**Files:**
- Create: `apps/web/lib/buyer-session.ts` (cookies `balaio_buyer` and `balaio_support_pass`, httpOnly, `sameSite: "lax"`, path `/`, `maxAge` from `expiresAt`), `apps/web/lib/buyers.ts` (orders calls), `apps/web/lib/account-form.ts` (+ `.test.ts`: `parseSignUp`, `parseSignIn` returning `{ok, error}` with exact messages), `apps/web/app/(shop)/account/{sign-in,sign-up}/page.tsx` + `AccountForm.tsx`, `apps/web/app/(shop)/account/actions.ts` (`signUp`, `signIn`, `signOut`), `apps/web/app/(shop)/account/account.module.css`
- Modify: `apps/web/app/(shop)/layout.tsx` (header: signed out → "Sign in" link with `LogIn` icon; signed in → trama `Avatar` initials + first name linking to `/account/orders`), `apps/web/lib/types.ts`

**Copy:** invalid credentials → "Email or password is wrong."; 429 → "Too many attempts. Try again in N minutes."; taken → "An account with this email already exists. Sign in instead." (link); password rule → "Use at least 10 characters." Sign-up page notes "Sandbox: no e-mail is sent and the address is not verified."
`signIn`/`signUp` accept a `next` path (only relative paths starting with `/` and not `//`), default `/account/orders`. A buyer cookie the orders service rejects is treated as signed out in the header; page-level code that needs a session redirects to `/account/sign-in`.

- [ ] **Step 1:** vitest `account-form.test.ts` + `safeNext` cases (`//evil.com` → default, `/cart` kept) → FAIL.
- [ ] **Step 2:** implement → `npm test`, `npm run typecheck`, `npm run lint` PASS.
- [ ] **Step 3:** Commit `web: buyer sign-up, sign-in and sign-out`.

### Task 5: Web — My orders, checkout pre-fill, widget pass; e2e

**Files:**
- Create: `apps/web/app/(shop)/account/orders/page.tsx` (table at ≥ 720 px, stacked rows on phones: date, items text "Coffee beans + 1 more", total, `StatusBadge` from `lib/order-status.ts`, "Track" link to `/orders/{id}`; trama `EmptyState` with `ShoppingBag` and a "Browse the store" action), `apps/web/e2e/buyer-account.spec.ts`
- Modify: `apps/web/app/(shop)/cart/page.tsx` + `CheckoutForm.tsx` (defaults from profile; signed in: email shown read-only with "Signed in as …"; guests see "Have an account? Sign in" linking `/account/sign-in?next=/cart`), `apps/web/app/(shop)/cart/actions.ts` (pass the buyer token to `orders.checkout`; a 401 → sign the buyer out and ask to sign in again), `apps/web/lib/orders.ts` (`checkout(..., buyerToken?)`), `apps/web/app/(shop)/layout.tsx` (`<meta name="prosa-buyer-pass" content=…>` only when the widget is on and a pass cookie exists), `apps/web/e2e/prosa-widget.spec.ts` (meta present when signed in, absent when signed out)
- e2e `buyer-account.spec.ts`: sign up → header shows the name → add product → checkout has name/email pre-filled → place order → My orders lists it with its status → sign out → header "Sign in" → sign in → checkout pre-fills address and CPF from the last order. Guest checkout is covered by the existing specs.

- [ ] **Step 1:** write the e2e spec; run against `docker compose up -d --build` → FAIL.
- [ ] **Step 2:** implement; vitest/typecheck/lint/`next build` PASS; e2e suite PASS.
- [ ] **Step 3:** Commit `web: my orders, checkout pre-fill and the buyer pass for Prosa`.

### Task 6: Docs, screenshots

- ADR `docs/adr/0019-buyer-accounts.md` (accounts in orders; per-email lockout, no per-IP limit in the service — an edge limiter such as Comporta goes in front; email not verified so guest orders with the same email are **not** claimed; support pass instead of a shared HMAC secret; email forced to the account's at checkout).
- README (status, architecture list, API, tests paragraph), `docs/how-it-works.pt-BR.md` section.
- Screenshots 390/1440 px in `docs/screenshots/e5/`: sign-in, sign-up, header signed in, My orders (with orders and empty), checkout pre-filled.
- Commit `docs: buyer accounts ADR, README, study guide, screenshots`.

## Prosa (`~/projects/portfolio/prosa`, branch `e5-signed-in-buyer`)

### Task 7: Agent — the signed-in buyer's orders

**Files:**
- Create: `services/agent/src/prosa_agent/migrations/0003_buyer_pass.sql` (`ALTER TABLE agent.conversations ADD COLUMN buyer_pass text`)
- Modify: `widget_api.py` (read header `X-Balaio-Buyer-Pass` on create and on each message; must match `^sp_[A-Za-z0-9_-]{20,100}$`, else treated as absent; store it or set NULL), `clients.py` (`BalaioClient.support_orders(pass_: str) -> dict`, `GET /support/orders` with Bearer; a 401 → `NotFound`-like `SignedOut` exception), `customer_tools.py`, `prompts.py`
- Test: `services/agent/tests/test_customer_tools.py`, `tests/test_widget_api.py`

**Behaviour of `track_my_order(order_id?, email?)`** (schema: both optional):
- No `order_id`, pass stored and accepted → `{"signedIn": true, "order": <view of newest>, "otherRecentOrders": [{orderId, status, createdAt, totalMinor}]}`; no orders → `{"signedIn": true, "orders": [], "note": "This customer has no orders yet."}`.
- No `order_id`, no pass or Balaio 401 → error "The customer is not signed in to Balaio. Ask for the order number and the email used at checkout." — **not** a failed lookup.
- `order_id` in the pass's orders → that view, no email needed. Otherwise the email path as today (email required; failures counted).
- Prompt: "Call track_my_order with no arguments first; if the customer is signed in it returns their orders. Only if it says they are not signed in, ask for the order number and email."

- [ ] **Step 1: Failing tests** `test_signed_in_buyer_needs_no_order_id`, `test_signed_in_buyer_with_no_orders`, `test_no_pass_asks_for_number_and_email_without_counting_a_failure`, `test_expired_pass_falls_back`, `test_order_id_from_the_pass_needs_no_email`, `test_other_order_id_still_needs_the_email`; widget API: `test_message_stores_the_buyer_pass`, `test_message_without_pass_clears_it`, `test_malformed_pass_is_ignored`.
- [ ] **Step 2:** `uv run pytest -q` → FAIL. **Step 3:** implement. **Step 4:** `uv run pytest -q && uv run ruff check && uv run mypy src` PASS.
- [ ] **Step 5:** Commit `agent: the signed-in buyer's orders without an order id`.

### Task 8: Widget — carry the pass from the host page

**Files:** Modify `apps/web/src/widget/loader.ts` (read `meta[name="prosa-buyer-pass"]` from the host document each time; post `{type: "prosa:buyer", pass: string | null}` to the frame, target origin = Prosa origin, on frame `load` and on every open), `frame.ts` (accept `prosa:buyer` only when `event.source === window.parent`; keep the latest pass in memory, never in storage), `api.ts` (`setBuyerPass(pass: string | null)`; sends `X-Balaio-Buyer-Pass` on create and message posts). Tests `loader.test.ts`, `api.test.ts`.

- [ ] **Step 1: Failing tests** loader posts the meta's pass on open and on frame load, `null` when the meta is gone; api sends the header when set and not after `setBuyerPass(null)`.
- [ ] **Step 2:** FAIL. **Step 3:** implement. **Step 4:** `npm test && npm run typecheck && npm run lint && npm run build` PASS.
- [ ] **Step 5:** ADR `docs/adr/0013-signed-in-buyers-in-the-widget.md` (amends 0007: the pass is a Balaio capability, read-only, ends with the session; the host page can read it, it grants only what the order ids already grant), README; commit.

## Finish

Live check with `vitrine` (`./demo up --lite` with both branches checked out): sign in on the storefront,
open Help, ask "where is my order?" with no id → the answer names the latest order's status. Open both
PRs; balaio's body says "merge after balaio#19 (V6/ADR 0018)".
