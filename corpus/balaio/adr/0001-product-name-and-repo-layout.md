# 0001 - Product name and repository layout

- Status: proposed
- Date: 2026-11-29

## Context and problem

The marketplace showcase needs its own name (no reference-company names or visuals) and a layout
that will hold several services (catalog, orders, inventory, shipments), two web apps and a mobile app.

## Considered options

- One repository per service and app.
- One monorepo for the whole showcase, like the payments showcase (`vintem`).

## Decision

The product is called **Balaio**, the woven basket of Brazilian street markets. It is short, Brazilian,
and not used by a marketplace we know of. The repository is `balaio`.

One monorepo: `services/` for backend services, `apps/` for the storefront, seller dashboard and
courier app (later items), `docs/adr/` for decisions. Gradle builds all Java services from the root.
The wrapper (9.5.1) and conventions match `vintem`: Spring Boot 3.5, Java 21 toolchain, `JdbcClient`
with explicit SQL, RFC 7807 problems, Testcontainers.

## Consequences

- One clone and one `docker compose up` bring up the whole showcase.
- Checkout (next item) calls the payments showcase over HTTP through its SDK; the two stay separate
  repositories because they are separate products.
