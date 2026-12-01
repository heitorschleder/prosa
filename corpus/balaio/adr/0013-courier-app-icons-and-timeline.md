# 0013 - Courier app: icons, a step timeline, and an icon drawn from the mark

- Status: proposed
- Date: 2026-12-01

## Context and problem

The owner found the apps too plain and asked for icons and a recognisable identity (DESIGN-RULES
"Visual richness"). The courier app had text-only tabs, rows and buttons, status labels in colour
and words, no progress view on a shipment, and Expo's template icon and splash (ADR 0010).
The web app uses Trama, which is React DOM only, so the app cannot share its components.

## Decision

- **Lucide, as on the web.** `lucide-react-native` 1.84.0, pinned to the Lucide release Trama's
  `lucide-react` uses, so the same glyphs mean the same things in both apps. Icons are drawn through
  `src/ui/Icon.tsx`: three sizes (16, 20, 24) and a 1.75 stroke, like Trama. An icon either sits
  next to visible words and is hidden from screen readers, or has its own accessible name.
  Button names do not change when an icon is added; the e2e tests select by those names.
- **Status, step and tone come from pure functions.** `ui/status.ts` maps a status to words, icon
  and tone; a status the app does not know shows as sent, in the neutral tone. `ui/timeline.ts`
  turns a status into claimed → picked up → delivered (or delivery failed, with its reason).
- **The timeline has one time.** The courier API returns `updatedAt`, not a time per step, so only the
  latest step shows a time. Adding per-step times would mean exposing shipping's event timeline on
  the courier API; the buyer tracking page (ADR 0011) already shows it, and a courier does not need it.
- **The next step is the large button.** Sign in, confirm pickup and mark delivered are 56 px tall
  with an icon; secondary actions, and Claim inside the dense Available rows, keep the 44 px height.
- **Icons are generated.** `scripts/app-icons.mjs` draws the app icon, the Android adaptive layers,
  the favicon and the splash image from the Balaio mark with the Chromium Playwright already installs.
  The splash is the mark in the accent on the app background (`expo-splash-screen` plugin).

## Consequences

- Two icon packages exist in the repository (`lucide-react` in the web app, `lucide-react-native`
  here); upgrade them together.
- Jest maps `lucide-react-native` to its CommonJS build, because the package's `react-native` entry
  is an ES module Jest does not transform.
- Changing the mark means editing it in `apps/web/components/BalaioMark.tsx`,
  `apps/courier/src/ui/BalaioMark.tsx` and the script, then running the script.
