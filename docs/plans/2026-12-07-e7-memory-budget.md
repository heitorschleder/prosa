# E7: All Showcases Fit on a 16–18 GB Mac — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `./demo up` (all four showcases, Prosa on the host's Ollama) plus one copilot turn runs inside Docker Desktop's 8 GB VM with no OOM kill and no Postgres restart, and `./demo up --lite` skips Grafana/Tempo/Prometheus.

**Architecture:** Every long-running container gets a compose `mem_limit`. JVM services size their heap from that limit (`JAVA_TOOL_OPTIONS: -XX:MaxRAMPercentage=…`; below 1792 MB the JVM also picks SerialGC on its own), Kafka gets `KAFKA_HEAP_OPTS`, OpenSearch a smaller `OPENSEARCH_JAVA_OPTS`. Limits are chosen from `docker stats` measured with everything up, then re-measured after a copilot turn, a seed round and a short k6 run. `vitrine` learns `--lite`: each `Stack` lists its optional services; lite leaves them out of `up --wait` and stops them if a previous run started them.

**Tech Stack:** Docker Compose 2.x, Spring Boot 3 / Java 21, apache/kafka 3.9.1, OpenSearch 2.19, Python 3.11 stdlib (vitrine).

**Spec:** backlog item E7 in `docs/superpowers/plans/2026-11-29-roadmap-backlog.md`.

## Global Constraints

- Everything runs locally; no cloud. Public text in English. Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- One PR per repo: `vintem`, `balaio`, `talao`, `prosa`, `vitrine` (last). Never force-push.
- Behaviour of each showcase stays the same; only memory settings change.

## Baseline (measured 2026-12-07, all stacks up, one copilot turn, host Ollama)

Total 5.07 GB right after start, with no JVM heap capped (each JVM could grow to ~1.9 GB, 25 % of the VM).
Largest: OpenSearch 932 MB, payments 455 MB, Kafka 421 + 335 MB, wallet 419 MB, ledger 365 MB, talao/shipping 313 MB, Grafana 235 MB.

## Budget (starting values; adjust after Task 5's measurement)

| Container kind | `mem_limit` | Heap |
|---|---|---|
| Spring Boot service | 512m | `-XX:MaxRAMPercentage=60` |
| Kafka | 512m | `KAFKA_HEAP_OPTS=-Xms256m -Xmx256m` |
| OpenSearch | 768m | `-Xms256m -Xmx256m` |
| Postgres (Prosa: pgvector) | 256m (384m) | — |
| Redis | 64m | — |
| Next.js / Python services | 256m | — |
| Grafana / Prometheus / Tempo | 256m each | — |
| Prosa's bundled Ollama | none (runs the 7B model when the host has no Ollama) | — |

## Review Focus

- A JVM at its cap under load: a k6 run (vintem `load` profile, 30 s) must finish with no container exit 137.
- Postgres shared memory counts against its limit: after the run, `docker inspect -f '{{.RestartCount}} {{.State.OOMKilled}}'` is `0 false` for every container and Postgres logs have no "terminated by signal 9".
- OpenSearch with a 256 MB heap still answers catalog search (`GET /products?q=café` on :8420 returns hits).
- Kafka honours `KAFKA_HEAP_OPTS` (the apache/kafka image must not turn it into a broker property): `ps` inside the container shows `-Xmx256m`.
- `--lite` after a full run: Grafana/Tempo/Prometheus are stopped, Vintém's services keep answering (spans dropped, no crash loop).

---

### Task 1: vintem limits

**Files:** Modify `vintem/compose.yaml`, `vintem/README.md` (memory note in "Run locally").

- [ ] Add `mem_limit` per the budget to postgres, kafka, redis, ledger, payments, wallet, tempo, prometheus, grafana, dashboard; `JAVA_TOOL_OPTIONS: -XX:MaxRAMPercentage=60` to ledger/payments/wallet; `KAFKA_HEAP_OPTS` to kafka.
- [ ] `docker compose config -q` passes; `./gradlew build` unchanged (compose only).
- [ ] Commit on branch `e7-memory-limits`.

### Task 2: talao limits

**Files:** `talao/compose.yaml`, `talao/README.md`. Same pattern (postgres, talao).

### Task 3: balaio limits

**Files:** `balaio/compose.yaml`, `balaio/README.md`. Postgres ×3, opensearch (heap 256m), kafka, catalog/orders/shipping, web.

### Task 4: prosa limits

**Files:** `prosa/compose.yaml`, `prosa/README.md`. postgres 384m, knowledge, agent, ingest 256m. Ollama uncapped, with a comment why.

### Task 5: measure

- [ ] `./demo up --build` from vitrine with the four branches checked out; `/tmp/e7/turn.sh` (copilot turn); `./demo seed`; `docker compose --profile load run --rm -e DURATION=30s k6` in vintem.
- [ ] `docker stats --no-stream` table; check RestartCount/OOMKilled for every container; Kafka `ps` shows the heap; catalog search returns hits.
- [ ] Tighten or loosen limits where peak usage is above 85 % or below 40 % of the limit; re-run.

### Task 6: vitrine `--lite`

**Files:** `vitrine/stacks.py` (`Stack.optional: tuple[str, ...] = ()`; pay gets `("tempo", "prometheus", "grafana")`, and its Grafana URL is skipped when lite), `vitrine/compose.py` (`up(..., skip: tuple[str, ...] = ())`, `stop(checkout, services)`), `vitrine/cli.py` (`up --lite`), tests in `tests/test_compose.py`, `tests/test_cli.py`, README ("Requirements" with the measured total, the `--lite` row), ADR `docs/adr/0002-memory-budget.md`.

- [ ] Tests first:
  - `test_up_skips_listed_services`: `up(checkout, {}, skip=("grafana",))` with a lister returning `postgres\ngrafana\npayments` → `up -d --wait postgres payments`.
  - `test_stop_argv`: `stop(checkout, ("grafana", "tempo"))` → `[*BASE, "stop", "grafana", "tempo"]`.
  - `test_up_lite_skips_and_stops_vintem_observability`: `./demo up pay --lite` → up argv lacks tempo/prometheus/grafana, a `stop tempo prometheus grafana` call follows, output has no Grafana line.
  - `test_up_without_lite_starts_everything`: no stop call, Grafana line printed.
- [ ] Implement; `python3 -m unittest discover -s tests -t .`, `uvx ruff check . && uvx ruff format --check .` green.
- [ ] Live: `./demo up --lite` after a full run; `docker ps` shows no grafana/tempo/prometheus; measured lite total in README.
