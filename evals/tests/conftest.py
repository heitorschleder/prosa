from __future__ import annotations

from collections.abc import Iterator

import pytest
from prosa_agent import db as agent_db
from prosa_knowledge import db as knowledge_db
from testcontainers.community.postgres import PostgresContainer


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    """One pgvector database with the knowledge tables and the agent schema."""
    with PostgresContainer("pgvector/pgvector:pg16", driver=None) as container:
        url: str = container.get_connection_url()
        with knowledge_db.connect(url) as conn:
            knowledge_db.migrate(conn)
        with agent_db.connect(url) as conn:
            agent_db.migrate(conn)
        yield url
