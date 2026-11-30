from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from testcontainers.community.postgres import PostgresContainer

from prosa_knowledge.db import connect, migrate


@pytest.fixture(scope="session")
def pg_container() -> Iterator[PostgresContainer]:
    with PostgresContainer("pgvector/pgvector:pg16", driver=None) as container:
        yield container


@pytest.fixture(scope="session")
def pg_url(pg_container: PostgresContainer) -> str:
    url: str = pg_container.get_connection_url()
    with connect(url) as conn:
        migrate(conn)
    return url


@pytest.fixture
def conn(pg_url: str) -> Iterator[psycopg.Connection]:
    with connect(pg_url) as connection:
        yield connection
        connection.rollback()
        connection.execute("TRUNCATE documents RESTART IDENTITY CASCADE")
        connection.commit()
