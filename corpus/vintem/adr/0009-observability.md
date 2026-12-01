# 0009 - Traces and metrics with Micrometer, OpenTelemetry, Tempo and Prometheus

- Status: proposed
- Date: 2026-11-29

## Context and problem

A payment touches two services, two databases, Kafka and a merchant's endpoint, and half of that
work happens after the HTTP response is sent (outbox relay, webhook fan-out, dispatcher). When a
merchant says "my webhook arrived late" or "capture was slow", logs alone do not show where the time
went. We need request traces that cross the asynchronous hops, latency and error metrics per route,
and a few domain numbers (declines, outbox backlog, webhook failures). Everything has to run in the
local compose file, with no paid service.

## Considered options

1. **OpenTelemetry Java agent** attached to each JVM. No code, broad automatic coverage. But the
   agent is a jar baked into the image and configured through system properties, the tests do not
   run with it, and the outbox hop (request → database row → relay) still needs code, because no
   agent knows that a row in `outbox_event` belongs to a request.
2. **Micrometer Observation with the OpenTelemetry bridge** (Spring Boot's built-in path). HTTP
   server and client, Kafka producer and listener are instrumented by Spring; custom spans and
   meters use the same API; the tests run with tracing on and assert on finished spans in memory.
3. Vendor SDKs or a hosted APM. Ruled out: not local, not free.

## Decision

Option 2.

- **Traces:** Micrometer Tracing with the OpenTelemetry bridge, exported over OTLP/HTTP straight to
  Tempo. The exporter is configured only when `MANAGEMENT_OTLP_TRACING_ENDPOINT` is set (compose
  sets it), so tests and a plain `bootRun` export nothing. Spans are batched in memory; if Tempo is
  down they are dropped and requests are unaffected.
- **No collector yet.** With one backend and no tail sampling there is nothing for an OpenTelemetry
  Collector to do but forward. It becomes worth adding with a second backend, tail sampling, or
  attribute scrubbing outside the application.
- **Sampling:** 100 % (`TRACING_SAMPLING_PROBABILITY`, default `1.0`). The sandbox has little
  traffic and every trace is useful for the demo. Production would sample a fraction at the head or
  keep slow and failed traces with tail sampling in a collector.
- **Across the outbox:** `outbox_message.trace_parent` (`outbox_event` before ADR 0015) stores the W3C `traceparent` of the request that
  queued the event. The relay publishes each event inside an `outbox.publish` span continuing that
  context; the Kafka producer observation then writes the `traceparent` header and the webhook
  listener continues it. One trace shows request → ledger → outbox → Kafka → consumer. Rows without a
  value (written outside a request, or before the column existed) are published as new traces.
- **Webhook sends** are their own traces (`webhook.send`, one per attempt). An attempt can run hours
  after the request that caused it, and retries would stretch a request trace beyond use. The span
  carries the event id and type, so the two can be joined by search. The endpoint URL is not on the
  span: merchants put tokens in it.
- **Noise:** an `ObservationPredicate` drops observations of `/actuator/*` requests (Prometheus
  scrapes every 5 s, compose health checks every 3 s) and of `@Scheduled` executions (the relay
  polls every 500 ms). Scheduled work that does something opens its own span.
- **Metrics:** Prometheus scrapes `/actuator/prometheus` on both services every 5 s. Request and
  ledger-client timers publish histogram buckets, so p95/p99 are computed in PromQL and carry
  exemplars (trace ids) that Grafana links to Tempo. Domain meters: `vintem.payments` (method,
  status, decline reason; counted after commit), `vintem.risk.signals` (rule), `reliability.outbox.*`
  (backlog, oldest age, publish results; from the outbox starter since ADR 0015), `vintem.webhooks.*` (attempts by result, backlog). Tags
  are bounded sets; no ids or URLs.
- **Grafana** is provisioned from files (datasources and one dashboard), with anonymous admin access
  and no login form. That is acceptable only because it runs on a developer machine with sandbox
  data; a shared deployment needs real authentication.
- **Ports:** Grafana and Prometheus are published on `127.0.0.1` only, so another machine on the
  same network cannot reach them. Tempo, and its OTLP receiver on 4318, is not published at all: the
  services and Grafana reach it inside the compose network. To open Grafana to other machines, add
  real authentication first, then change the binding. ADR 0012 applies the same rule to the
  service ports.

## Consequences

- Observability code is ordinary Spring code covered by tests (`TracingTest`, `OutboxTracingTest`,
  `PaymentMetricsTest`, `WebhookObservabilityTest`).
- JDBC calls do not get spans. The ledger's server span and the payments' client span show database
  time indirectly; adding datasource spans is a dependency away if a slow query needs finding.
- Logs carry `traceId`/`spanId` (Spring Boot's correlation pattern), so a log line leads to its trace.
  Logs are not shipped anywhere; `docker compose logs` is the log store.
- Three more containers in compose (about 170 MB of memory together at idle on the dev machine).
