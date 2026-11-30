# 0002 - Sellers, API keys, products and concurrent edits

- Status: proposed
- Date: 2026-11-29

## Context and problem

Many sellers list products on one marketplace. Each seller must manage only its own products, a
retried create must not produce two listings, and two people editing the same product (a seller's
staff, or a seller and an import job) must not silently overwrite each other.

## Considered options

- Edits: last write wins; pessimistic lock held across a read-edit-save cycle; optimistic locking
  with a version number exposed as an HTTP `ETag`.
- Duplicate creates: an `Idempotency-Key` header with stored responses; a natural key.

## Decision

- **Sellers** are created by an operator (`POST /admin/sellers`, shared token `CATALOG_ADMIN_TOKEN`;
  without a token the admin API answers 404). The response carries the seller's first API key.
- **API keys** are `bk_test_` plus 32 random alphanumerics. Only the SHA-256 is stored, plus the last
  four characters. The keys are random and long, so a slow password hash would only add latency
  (same reasoning as the payments showcase). A Spring MVC interceptor on `/seller/**` turns
  `Authorization: Bearer <key>` into the request's seller. It uses the same path matching as routing,
  so encoded or parameterized paths (`/%73eller/…`, `/seller;x=1/…`) cannot reach a seller handler
  around it, and it runs before the body is read. The operator token is checked the same way on `/admin/**`.
- **Tenancy:** every seller query filters by `seller_id`. Another seller's product answers
  `404 not-found`, never 403, so ids from other tenants reveal nothing.
- **Duplicate creates:** the SKU is the natural key, unique per seller and immutable. A second create
  with the same SKU answers `409 duplicate-sku` with the existing product's id, so a client that
  retried after a timeout can tell its first call worked. A separate idempotency key would add a table
  and still need the SKU rule.
- **Edits:** `product.version` starts at 1, increments on every update and is the `ETag`. `PUT` requires
  `If-Match` (`428 precondition-required` without it) and runs
  `UPDATE … WHERE id = ? AND seller_id = ? AND version = ?`; zero rows on an existing product is
  `412 version-mismatch`. No lock is held while a person edits.
- **Status:** `DRAFT` (default), `ACTIVE`, `ARCHIVED`. Only `ACTIVE` is public. Products are never
  deleted, because orders will point at them.
- Prices are integer minor units; the catalog accepts BRL only, the currency checkout settles in.

## Consequences

- Ten parallel `PUT`s with the same `If-Match` give one 200 and nine 412 (tested).
- Clients must read before they write. That is the point: the 412 tells them someone else changed the product.
- One API key per seller for now; rotation and revocation come with the seller dashboard.
- Admin authentication is a single shared token: enough for a local sandbox, not for real operators.
