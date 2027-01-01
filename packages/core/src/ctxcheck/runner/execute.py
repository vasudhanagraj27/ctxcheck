from typing import Any

import psycopg

from ctxcheck.engine.base import CompiledQuery


def execute(connection: psycopg.Connection, query: CompiledQuery) -> list[tuple[Any, ...]]:
    """Run one query read-only, with dates and month boundaries in UTC."""
    with connection.transaction():
        connection.execute("SET TRANSACTION READ ONLY")
        connection.execute("SET LOCAL TIME ZONE 'UTC'")
        return connection.execute(query.sql.encode(), query.params).fetchall()
