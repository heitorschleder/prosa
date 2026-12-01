# 0014 — The wallet app uses a vendored copy of Urdume, with tabs and a stepped Pix flow

- Status: accepted
- Date: 2026-12-01

## Context and problem

The wallet app (`apps/mobile`) carried its own tokens and widgets. Urdume, the portfolio's
Flutter kit, was later extracted from those widgets (S4). Since then it has added Lucide icons, a
balance card, transaction tiles, quick actions, status chips, avatars and empty states (U4). The
owner asked for richer interfaces: icons, a recognizable identity, timelines and people shown as
avatars (portfolio design rules, "Visual richness"). Urdume's repository is private, and nightly
sessions cannot create CI secrets.

## Decision

- **Urdume is vendored, not fetched.** `apps/mobile/packages/urdume` holds Urdume's `lib/`,
  `pubspec.yaml` and `LICENSE` at a pinned commit. The commit is recorded in `UPSTREAM.md`, and the
  app uses the copy as a path dependency. A git dependency pinned to the same commit would read
  better. But CI's `GITHUB_TOKEN` cannot read another private repository, so `flutter pub get`
  would fail in CI without a deploy key. `tool/vendor_urdume.sh <ref>` refreshes the copy from a
  local clone. Nobody edits the copy in place.
- **The app's own theme, money helpers and shared widgets are gone.** The app now uses
  `buildUrdumeTheme(UrdumePalette.vintem)` and the kit's widgets. Only Vintém-specific pieces stay
  in the app:
  - the logo mark, a painter port of the dashboard's `VintemMark` SVG;
  - the Pix step indicator;
  - the Pix key row;
  - the app bar that always shows the Sandbox label.
- **The signed-in app is a shell with three tabs: Home, Statement and Keys.**
  - Home shows the balance card and four quick actions (send Pix, receive, keys, statement). Then
    the Pix still processing, then the five newest movements.
  - One `AccountModel` (a `ChangeNotifier`) owned by the shell loads the data for every tab.
  - The tabs sit in an `IndexedStack`, so switching keeps the scroll position and the statement
    pages already loaded, with no refetch.
  - Phones get a bottom navigation bar. From 840 px wide, a navigation rail with the mark takes
    its place. The content column is centred in the space beside the rail, so it still lines up
    with the app bar.
- **The statement shows an icon per movement type.** The wallet's `PIX_SENT`, `PIX_RECEIVED` and
  `OTHER` become Urdume's `pixOut`, `pixIn` and `other`. `other` keeps the direction the wallet
  sends, and any kind added later falls back to `other`. Screen readers hear the kind first:
  "Pix sent, Pix sent, Bruno Souza, money out, R$ 12,34, 14:05".
- **The Pix flow shows where the holder is:** Recipient → Amount → Receipt, read as one line
  ("Step 2 of 3: Amount"). The receipt pairs a status icon with a status chip: "Completed", or
  "Processing" while the ledger has not confirmed. The text still says what happened. The
  idempotent retry after a 503 is unchanged.

## Consequences

- An Urdume change reaches the app only when someone re-runs the vendoring script and commits.
  The copy is pinned to the U4 branch head (`45f154a`) because U4 was not merged yet. Once it
  merges, re-vendor at the merge commit.
- Urdume's amount formatter refuses a tenth digit (it keeps the previous value). The app's old
  formatter cut the input to nine digits instead.
- If the repositories become public, or a read-only deploy key is added, the path dependency can
  turn back into a git dependency with `ref:` set to the same commit.
