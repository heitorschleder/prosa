# 0012 - Web app on Trama, and product images in the catalog

- Status: proposed
- Date: 2026-11-30

## Context and problem

The owner found the storefront and seller dashboard too plain and asked for icons, product images,
summary figures and a recognisable identity (DESIGN-RULES "Visual richness"). The web app also carried
its own copies of components that Trama, the shared React kit, now provides (with icons, avatars,
stat cards and a Balaio theme). Products had no images at all, and no upload exists.

## Decision

- **Trama 0.2.0, vendored.** `apps/web` installs `vendor/heitorschleder-trama-0.2.0.tgz` (built with
  `npm run vendor -- ../balaio/apps/web` in `trama`) and `lucide-react` 1.84.0, pinned to the version
  Trama uses. Its local component copies, CSS modules and tokens are deleted. Re-vendor to upgrade.
- **Images belong to the catalog.** A `product_image` table (V2) keeps each product's photos in order
  with alt text; URLs are paths the catalog serves itself under `/media/` (a CHECK constraint keeps
  them there). `GET /products/{id}` returns `images`; search hits carry their main `image`, read from
  Postgres in one query per page rather than from the index, so a new photo needs no reindex.
- **Sample images are drawn, not found.** `scripts/sample-images/generate.mjs` reads the sample seed
  and writes two flat SVG drawings per sample product plus a generated repeatable seed migration.
  Their alt text and title start with "Sample image"; the storefront labels them as sample images.
  Seller-created products show the category icon and "No photo" until an upload exists.
- **The browser still only talks to the web app (ADR 0006).** `app/media/[...path]` streams
  `/media/*` from the catalog. It forwards only lower-case file names with an image extension (no
  dots elsewhere, so no traversal), caches for a day, and sends `nosniff` and a CSP that forbids
  scripts in case an SVG is opened directly.
- **Real figures only.** The seller dashboard's summary row comes from
  `GET /seller/products/summary` (active, draft, archived counts). Seller order figures wait for M7.

## Consequences

- Visual changes in Trama reach Balaio only when someone re-vendors the tarball.
- A future upload adds rows to `product_image` and files under `/media/`; the storefront needs no change.
- Search pages cost one extra indexed Postgres query.
