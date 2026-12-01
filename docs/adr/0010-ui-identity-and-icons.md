# 0010 — UI identity: Prosa theme, mark and icons

- Status: accepted
- Date: 2026-12-01

## Context

The widget and the console used Trama's Balaio theme and had no icons, avatars or mark: the owner
found them too plain (portfolio design rules, "Visual richness"). Trama 0.2.0 added `Icon`,
`StatusBadge` with icons, `EmptyState` with an icon, `Avatar`, elevation tokens and a Prosa theme.
The chat frame is plain DOM on purpose (it appends each message once into a live region and keeps the
composer's text and focus across polls), so it cannot render Trama's React components.

## Decision

- **Prosa theme** (`themes/prosa.css`, wine accent) for both the frame and the console. The loader
  copies its values, because the host page does not load Trama.
- **A mark of our own,** `apps/web/src/brand/mark.ts`: a "P" monogram drawn as an outline on lucide's
  24 px grid. White on the accent, it is the assistant's avatar in the widget and the console, and the
  console's logo.
- **One icon set, two builds of it.** The console uses `lucide-react`; the frame and the loader use
  `lucide` (the vanilla build). Both are pinned to `1.84.0`, the release Trama pins. The frame uses
  Trama's class names (`tr-icon`, `tr-avatar`, `tr-button`), so it keeps the kit's sizes and stroke.
- **Avatars.** Operators get Trama's initials avatar. Customers are anonymous (the widget asks for no
  name), so they get a neutral person icon, not invented initials.
- **Tool calls are cards**: icon per tool, what it did in words, its argument, and the result
  (`Done`/`Failed`). To show the result for copilot history, `GET /conversations/{id}` now adds
  `isError` to each stored tool call that has a stored result. Calls without one show no result
  rather than a guess.
- **Wait-time badges** in the queue: neutral under 5 minutes, amber from 5, red from 15.

## Consequences

- The frame bundle grows by the few icons it imports (about 1 kB gzip); the loader is 3 kB.
- A host that wants the widget in its own colours cannot have that yet; a per-host accent would be a
  loader option that sets `--color-accent` in the frame.
- A lucide upgrade means bumping three pins together (Trama, `lucide-react`, `lucide`).
