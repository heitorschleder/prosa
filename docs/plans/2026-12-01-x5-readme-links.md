# X5 — README links to vitrine and gancho Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each showcase README (vintem, balaio, prosa) points to `vitrine` for the all-in-one run, and vintem's webhook walkthrough uses `gancho` instead of the inline Python receiver.

**Architecture:** Docs only, one PR per repo. No code changes. The verification is running the new README steps against the real stacks.

**Tech Stack:** Markdown; Docker Compose stacks of vintem and gancho for the check.

**Spec:** `docs/superpowers/plans/2026-11-29-roadmap-backlog.md` (item X5).

## Global Constraints

- Public-facing text in English, no brand names of reference companies.
- Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- The owner's running stacks stay up; test stacks use their own compose project name (`-p x5-…`).

## Review Focus

- gancho's compose publishes `127.0.0.1:9000`. Vintém's payments container reaches it as `host.docker.internal` on Docker Desktop/OrbStack (checked: a container with `host-gateway` got `200`), but not on Linux Docker Engine, where loopback-bound ports are not reachable from containers → the README must say to run gancho with `--host 0.0.0.0` there (gancho's README already shows the Node form).
- The signing secret is shown once when the endpoint is registered, and gancho takes it at start → register first, then start gancho with `GANCHO_SECRET`.
- The retry part of the walkthrough must still work: stopping gancho makes deliveries fail and reschedule; starting it again lets the next attempt through (gancho keeps captures in memory only, so the inspector starts empty after a restart).
- Links use the GitHub URLs (`https://github.com/heitorschleder/vitrine`, `…/gancho`); repos are private, so relative cross-repo links are not possible.

---

### Task 1: vintem — gancho in the webhook walkthrough, vitrine pointer

**Files:**
- Modify: `vintem/README.md` ("Run locally" intro; "#### Webhooks", lines ~244-280)

- [ ] **Step 1:** In "Run locally", add a short paragraph: to run Vintém together with Talão, Balaio and Prosa, wired to each other and with sample activity, use vitrine's `./demo up` (or `./demo up pay` for Vintém alone with sample activity).
- [ ] **Step 2:** Replace the Python receiver with gancho: clone gancho, register `http://host.docker.internal:9000/hooks` (secret shown once), `GANCHO_SECRET=whsec_… docker compose up -d` in gancho, open `http://127.0.0.1:9000/_gancho/`; events show as `Valid`. Retry demo: `docker compose stop` in gancho, refund, delivery log shows the failed attempt and the next one 15 s later; `docker compose start`, the next attempt goes through. Linux note: run gancho with Node and `--host 0.0.0.0`.
- [ ] **Step 3: Verify** against `docker compose -p x5-vintem up -d --wait` in vintem plus gancho: follow the steps exactly; expected: inspector lists `payment.*` events with verification `valid`; after stop, `GET /webhook-deliveries?status=PENDING` lists the refund event with an error attempt; after start, it turns `SUCCEEDED`.
- [ ] **Step 4:** Commit; tear down `x5-vintem` and `x5-gancho` (`docker compose -p … down -v`).

### Task 2: balaio — vitrine pointer

**Files:** Modify: `balaio/README.md` ("Run locally" intro)

- [ ] **Step 1:** Add the all-in-one paragraph (`./demo up market` starts Vintém and Balaio wired by webhook; `./demo up` adds Talão invoices and Prosa's chat). Keep the existing inline vitrine mentions.
- [ ] **Step 2:** Check the command names against `vitrine/README.md` "Commands". Commit.

### Task 3: prosa — vitrine pointer

**Files:** Modify: `prosa/README.md` ("Run locally", the paragraph on Vintém and Balaio)

- [ ] **Step 1:** Add: `./demo up assist` in vitrine starts Vintém, Balaio and Prosa wired together with a sample order to ask about, using the host's Ollama when one answers.
- [ ] **Step 2:** Check against vitrine's README. Commit.
