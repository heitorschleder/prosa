# 0004 - The payments SDK is vendored as source

- Status: proposed
- Date: 2026-11-29

## Context and problem

Checkout pays orders through the Vintém payments sandbox. Vintém has a Java SDK (`vintem-sdk`) with
idempotency keys, retries and webhook verification already written and tested. It is not published to
Maven Central or any other registry, and publishing it is the owner's call, not this repository's.
A fresh clone must build with `./gradlew build` and nothing else, in CI too.

## Considered options

- **Gradle composite build** (`includeBuild("../vintem-sdk/java")`): needs a sibling checkout, so a
  fresh clone and CI break.
- **Git submodule**: the SDK repository is private, so CI would need a token secret.
- **GitHub Packages**: needs publishing and a read token in CI.
- **Copy the SDK's main sources into `libs/vintem-sdk`** as a Gradle subproject.

## Decision

Copy the sources, unmodified, into `libs/vintem-sdk`. `VENDORED.md` names the upstream commit and the
copy command. Fixes go upstream first, then the copy is refreshed. The SDK's own tests stay upstream;
here the integration is tested through the orders service against a fake Vintém and by hand against
the real one.

## Consequences

- Clone and build work offline from Vintém, with no credentials.
- The copy can drift from upstream. `VENDORED.md` makes the version explicit, and the copy is replaced
  whole, never edited in place.
- When the SDK is published, this directory becomes one dependency line.
