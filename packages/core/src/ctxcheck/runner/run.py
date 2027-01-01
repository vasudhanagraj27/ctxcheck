"""Run compiled queries against one read-only snapshot of the database."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import psycopg

from ctxcheck.engine.base import CompiledQuery

Status = Literal["ok", "error", "timeout", "truncated", "budget", "connection"]
Row = tuple[Any, ...]
Connect = Callable[[str], psycopg.Connection]


@dataclass(frozen=True)
class Limits:
    statement_seconds: float = 30
    total_seconds: float = 300
    row_limit: int = 10_000
    connection_attempts: int = 3


@dataclass(frozen=True)
class Outcome:
    status: Status
    rows: tuple[Row, ...] = ()
    message: str = ""


@dataclass(frozen=True)
class Run:
    outcomes: tuple[Outcome, ...]
    snapshot_time: datetime | None
    query_count: int


class _Lost(Exception):
    pass


def connect_to(url: str) -> psycopg.Connection:
    return psycopg.connect(url, connect_timeout=10)


@contextmanager
def session(url: str, connect: Connect = connect_to) -> Iterator[psycopg.Connection]:
    """One transaction that sees the database as it was when it started and cannot write."""
    with connect(url) as connection:
        connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        connection.read_only = True
        with connection.transaction():
            connection.execute("SET LOCAL TIME ZONE 'UTC'")
            yield connection


def execute(
    connection: psycopg.Connection, query: CompiledQuery, seconds: float, row_limit: int
) -> Outcome:
    """Run one query inside a savepoint, so a failure does not spoil the transaction."""
    try:
        with connection.transaction():
            connection.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(max(int(seconds * 1000), 1)),),
            )
            cursor = connection.execute(query.sql.encode(), query.params)
            rows = cursor.fetchmany(row_limit + 1)
    except psycopg.errors.QueryCanceled:
        return Outcome("timeout", message="the query exceeded its time limit")
    except psycopg.Error as error:
        if connection.closed or connection.broken:
            raise _Lost from error
        # The primary message only: details and hints can quote data.
        return Outcome("error", message=error.diag.message_primary or type(error).__name__)
    if len(rows) > row_limit:
        return Outcome("truncated", message=f"more than {row_limit} rows")
    return Outcome("ok", tuple(rows))


def _key(query: CompiledQuery) -> str:
    return f"{query.sql}\n{sorted(query.params.items())!r}"


def run(
    url: str, queries: list[CompiledQuery], limits: Limits, connect: Connect = connect_to
) -> Run:
    """Identical queries run once. A lost connection restarts everything on a new snapshot."""
    for attempt in range(limits.connection_attempts):
        try:
            return _attempt(url, queries, limits, connect)
        except (_Lost, psycopg.OperationalError):
            if attempt + 1 < limits.connection_attempts:
                time.sleep(0.5 * 2**attempt)
    # The driver's message can contain the address, so it is not passed on.
    failed = Outcome("connection", message="could not keep a connection to the database")
    return Run(tuple(failed for _ in queries), None, 0)


def _attempt(url: str, queries: list[CompiledQuery], limits: Limits, connect: Connect) -> Run:
    deadline = time.monotonic() + limits.total_seconds
    done: dict[str, Outcome] = {}
    executed = 0
    with session(url, connect) as connection:
        row = connection.execute("SELECT now()").fetchone()
        assert row is not None
        for query in queries:
            key = _key(query)
            if key in done:
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                done[key] = Outcome("budget", message="the total time budget ran out")
                continue
            seconds = min(limits.statement_seconds, remaining)
            done[key] = execute(connection, query, seconds, limits.row_limit)
            executed += 1
    return Run(tuple(done[_key(q)] for q in queries), row[0], executed)
