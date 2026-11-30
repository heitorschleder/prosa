# 0001 - Product name and repository layout

- Status: proposed
- Date: 2026-11-29

## Context and problem

The payments showcase needs its own name (no reference-company names or visuals) and a repository
layout that will hold several services, a web dashboard and a mobile app.

## Considered options

- One repository per service and app.
- One monorepo for the whole showcase.

## Decision

The product is called **Vintém**, after the old Brazilian coin. It is short, Brazilian, and not used
by a payments company we know of. The repository is `vintem`.

One monorepo: `services/` for backend services, `apps/` for the dashboard and mobile app, `infra/`
for shared compose and observability config, `docs/adr/` for decisions. Gradle builds all Java
services from the root (`settings.gradle.kts`). The Gradle wrapper is 9.5.1, which runs on JDK 21
through 25; services compile for the Java 21 toolchain.

## Consequences

- One clone and one `docker compose up` bring up the whole showcase.
- Cross-service changes land in one pull request.
- CI builds everything on each push. Fine at this size; path filters can come later if builds get slow.
