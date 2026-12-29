"""Integration tests against a real PostgreSQL."""

import os
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from generate import generate, write_csv
from load import TABLES, load

GOLDEN = Path(__file__).parents[1] / "examples" / "store" / "golden"
Q3 = "{col} >= '2026-07-01Z' AND {col} < '2026-10-01Z'"


@pytest.fixture
def connection() -> Iterator[psycopg.Connection]:
    url = os.environ.get("CTXCHECK_DATABASE_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("CI must provide CTXCHECK_DATABASE_URL")
        pytest.skip("CTXCHECK_DATABASE_URL is not set")
    with psycopg.connect(url, autocommit=True) as conn:
        yield conn


def scalar(conn: psycopg.Connection, query: str) -> object:
    row = conn.execute(query.encode()).fetchone()
    assert row is not None
    return row[0]


def test_generated_store_loads_with_every_row(
    connection: psycopg.Connection, tmp_path: Path
) -> None:
    store = generate(500)
    write_csv(store, tmp_path)
    load(connection, tmp_path)
    for table in TABLES:
        assert scalar(connection, f"SELECT count(*) FROM {table}") == len(store[table].rows)


def test_golden_totals_match_the_hand_worked_values(connection: psycopg.Connection) -> None:
    load(connection, GOLDEN)
    items = (
        "FROM order_items i JOIN orders o USING (order_id) "
        f"WHERE o.status = 'completed' AND {Q3.format(col='o.ordered_at')}"
    )
    gross = scalar(connection, f"SELECT sum(i.unit_price * i.quantity) {items}")
    assert gross == Decimal("2870.00")
    assert scalar(connection, f"SELECT sum(i.discount) {items}") == Decimal("100.00")
    assert scalar(connection, f"SELECT count(DISTINCT o.order_id) {items}") == 17
    refunds = f"SELECT sum(amount) FROM refunds WHERE {Q3.format(col='refunded_at')}"
    assert scalar(connection, refunds) == Decimal("525.00")
    spend = (
        "SELECT sum(amount) FROM ad_spend "
        "WHERE spend_date >= '2026-07-01' AND spend_date < '2026-10-01'"
    )
    assert scalar(connection, spend) == Decimal("700.00")
