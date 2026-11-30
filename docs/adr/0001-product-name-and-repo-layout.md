# 0001 - Product name and repository layout

- Status: proposed
- Date: 2026-11-29

## Context and problem

The applied-AI showcase (a support copilot over the payments and marketplace showcases) needs its own
name, with no reference-company names or visuals, and a layout that will hold a knowledge service, an
agent, an embeddable chat widget and an eval suite.

## Considered options

- One repository per component.
- One monorepo, like `vintem` (payments) and `balaio` (marketplace).

## Decision

The product is called **Prosa**, Brazilian Portuguese for an easy, friendly conversation ("dois dedos de
prosa"). The repository is `prosa`.

One monorepo: `services/` for backend services (`services/knowledge` first), `apps/` for the chat widget
(later item), `corpus/` for the documents the assistant answers from, `docs/adr/` for decisions.

## Consequences

- One clone and one `docker compose up` bring up the showcase.
- Prosa talks to Vintém and Balaio over their public HTTP APIs (agent item); the repositories stay
  separate because they are separate products.
