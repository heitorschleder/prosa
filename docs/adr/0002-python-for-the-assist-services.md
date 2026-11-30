# 0002 - Python for the assistant services

- Status: proposed
- Date: 2026-11-29

## Context and problem

The roadmap leaves the assistant's language open between TypeScript and Python. Vintém and Balaio are
Java/Spring; their web apps are TypeScript.

## Considered options

- TypeScript (Node): shares a language with the web apps and the chat widget.
- Python: the language most retrieval, agent and evaluation tooling is written in first.
- Java (Spring AI): matches the other showcases but was not one of the options.

## Decision

Python 3.12 with `uv` for dependencies and a committed lock file.

- **FastAPI** for HTTP, **psycopg 3** with explicit SQL (the same stance as the Java services, which use
  `JdbcClient` and no ORM), **pgvector** for vectors in the Postgres we already run.
- **No Alembic.** With no ORM there is nothing to autogenerate. `db.migrate()` applies numbered `.sql`
  files once, in order, in one transaction under an advisory lock (about 40 lines). It plays the role
  Flyway plays in the Java services.
- `ruff` (lint and format), `mypy --strict`, `pytest` with Testcontainers against the real
  `pgvector/pgvector:pg16` image.

## Consequences

- The eval suite (later item) can use the same language and the same retrieval code directly.
- A third language in the portfolio, kept to the assistant.
- If migrations ever need down-scripts or branching, switch to Alembic in raw-SQL mode.
