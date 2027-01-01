"""The engine's answers against SQL written separately by hand, on real PostgreSQL."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
from ctxcheck.engine.base import CompiledQuery
from ctxcheck.engine.native import NativeEngine
from ctxcheck.model.loader import load_project
from ctxcheck.model.project import Project
from ctxcheck.model.types import Question, TimeRange
from ctxcheck.runner.run import execute
from generate import generate, write_csv
from load import load

STORE = Path(__file__).parents[1] / "examples" / "store"
DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy
PROJECT = load_project(DEFINITIONS)


@pytest.fixture(params=["golden", "generated"])
def store(request: pytest.FixtureRequest, connection: psycopg.Connection, tmp_path: Path) -> str:
    if request.param == "golden":
        load(connection, STORE / "golden")
    else:
        write_csv(generate(3000), tmp_path)
        load(connection, tmp_path)
    return str(request.param)


def answer(connection: psycopg.Connection, query: CompiledQuery) -> list[tuple[Any, ...]]:
    with connection.transaction():
        connection.execute("SET LOCAL TIME ZONE 'UTC'")
        outcome = execute(connection, query, 30, 100_000)
    assert outcome.status == "ok", outcome
    return list(outcome.rows)


def ask(
    connection: psycopg.Connection,
    metrics: list[str],
    dimensions: list[str] | None = None,
    project: Project = PROJECT,
    **extra: Any,
) -> list[tuple[Any, ...]]:
    question = Question(
        id="test",
        text="test",
        owner="test",
        tier=1,
        metrics=tuple(metrics),
        dimensions=tuple(dimensions or []),
        time_range=TimeRange(start=date(2026, 7, 1), end=date(2026, 10, 1)),
        **extra,
    )
    return answer(connection, NativeEngine(project).compile(question))


def in_q3(column: str) -> str:
    return f"{column} >= '2026-07-01 00:00+00' AND {column} < '2026-10-01 00:00+00'"


ITEMS = (
    "FROM order_items i, orders o WHERE i.order_id = o.order_id "
    f"AND o.status = 'completed' AND {in_q3('o.ordered_at')}"
)
ORDERS = f"FROM orders o WHERE o.status = 'completed' AND {in_q3('o.ordered_at')}"
GROSS = f"(SELECT coalesce(sum(i.unit_price * i.quantity), 0) {ITEMS})"
DISCOUNTS = f"(SELECT coalesce(sum(i.discount), 0) {ITEMS})"
REVENUE = f"({GROSS} - {DISCOUNTS})"
COGS = f"(SELECT coalesce(sum(i.unit_cost * i.quantity), 0) {ITEMS})"
ORDER_COUNT = f"(SELECT count(*) {ORDERS})"
NEW = f"(SELECT count(*) FROM customers WHERE {in_q3('first_ordered_at')})"
SPEND = (
    "(SELECT coalesce(sum(amount), 0) FROM ad_spend "
    "WHERE spend_date >= '2026-07-01' AND spend_date < '2026-10-01')"
)
BY_HAND = {
    "gross_revenue": GROSS,
    "discounts": DISCOUNTS,
    "refunds": f"(SELECT sum(amount) FROM refunds WHERE {in_q3('refunded_at')})",
    "revenue": REVENUE,
    "orders": ORDER_COUNT,
    "aov": f"{REVENUE} / {ORDER_COUNT}",
    "units_sold": f"(SELECT sum(i.quantity) {ITEMS})",
    "cogs": COGS,
    "gross_margin": f"({REVENUE} - {COGS}) / {REVENUE}",
    "discount_rate": f"{DISCOUNTS} / {GROSS}",
    "customers": f"(SELECT count(DISTINCT o.customer_id) {ORDERS})",
    "new_customers": NEW,
    "ad_spend": SPEND,
    "roas": f"{REVENUE} / {SPEND}",
    "cac": f"{SPEND} / {NEW}",
}


def test_every_metric_has_hand_written_sql() -> None:
    assert set(BY_HAND) == set(PROJECT.metrics)


@pytest.mark.parametrize("metric", sorted(BY_HAND))
def test_metric_matches_hand_written_sql(
    connection: psycopg.Connection, store: str, metric: str
) -> None:
    row = connection.execute(f"SELECT {BY_HAND[metric]}".encode()).fetchone()
    assert row is not None
    assert ask(connection, [metric]) == [(row[0],)]


def test_golden_answers_match_the_totals_worked_on_paper(
    connection: psycopg.Connection,
) -> None:
    load(connection, STORE / "golden")
    metrics = [
        "gross_revenue", "discounts", "refunds", "revenue", "orders",
        "units_sold", "cogs", "customers", "new_customers", "ad_spend",
    ]  # fmt: skip
    expected = (2870, 100, 525, 2770, 17, 31, 1100, 4, 3, 700)
    assert ask(connection, metrics) == [tuple(Decimal(v) for v in expected)]


def test_asking_for_metrics_together_does_not_double_count(
    connection: psycopg.Connection, store: str
) -> None:
    metrics = ["gross_revenue", "refunds", "orders", "ad_spend"]
    together = ask(connection, metrics)[0]
    assert together == tuple(ask(connection, [m])[0][0] for m in metrics)


def test_groups_on_only_one_side_are_kept_and_zero_division_is_null(
    connection: psycopg.Connection, store: str
) -> None:
    rows = {r[0]: r[1:] for r in ask(connection, ["revenue", "ad_spend", "roas"], ["channel"])}
    assert rows["organic"][0] > 0 and rows["organic"][1:] == (0, None)
    assert rows["podcast"][0] == 0 and rows["podcast"][1] > 0


def test_revenue_by_category_matches_hand_written_sql(
    connection: psycopg.Connection, store: str
) -> None:
    by_hand = connection.execute(
        "SELECT p.category, sum(i.unit_price * i.quantity - i.discount) "
        "FROM order_items i JOIN orders o USING (order_id) JOIN products p USING (product_id) "
        f"WHERE o.status = 'completed' AND {in_q3('o.ordered_at')} "
        "GROUP BY 1 ORDER BY 1".encode()
    ).fetchall()
    assert ask(connection, ["revenue"], ["category"]) == by_hand


def test_months_are_utc_whatever_the_session_time_zone(connection: psycopg.Connection) -> None:
    load(connection, STORE / "golden")
    connection.execute("SET TIME ZONE 'Pacific/Auckland'")
    rows = ask(connection, ["gross_revenue"], ["month"])
    assert rows == [
        (date(2026, 7, 1), Decimal("1160.00")),
        (date(2026, 8, 1), Decimal("550.00")),
        (date(2026, 9, 1), Decimal("1160.00")),
    ]


def test_having_filters_after_the_metric_is_calculated(connection: psycopg.Connection) -> None:
    load(connection, STORE / "golden")
    rows = ask(
        connection,
        ["revenue"],
        ["customer"],
        having=[{"metric": "revenue", "op": ">=", "value": Decimal(800)}],
    )
    everyone = ask(connection, ["revenue"], ["customer"])
    assert rows == [r for r in everyone if r[1] >= 800]
    assert 0 < len(rows) < len(everyone)


def test_filter_values_are_parameters_not_sql(connection: psycopg.Connection) -> None:
    load(connection, STORE / "golden")
    hostile = "email'; DROP TABLE orders; --"
    filters = [{"dimension": "channel", "op": "=", "value": hostile}]
    assert ask(connection, ["orders"], filters=filters) == [(0,)]
    email = [{"dimension": "channel", "op": "in", "value": ("email",)}]
    assert ask(connection, ["orders"], filters=email) == [(4,)]
    assert ask(connection, ["orders"]) == [(17,)]


def test_percent_signs_in_definitions_survive(connection: psycopg.Connection) -> None:
    load(connection, STORE / "golden")
    odd = PROJECT.metrics["orders"].model_copy(
        update={"filters": ("orders.status <> 'a%b'", "order_id % 2 = 0")}
    )
    project = Project(PROJECT.tables, {**PROJECT.metrics, "orders": odd}, {})
    # Replacing the filters lets cancelled orders 6 and 12 in: ten even ids in the quarter.
    assert ask(connection, ["orders"], project=project) == [(10,)]


def test_every_saved_question_runs(connection: psycopg.Connection, store: str) -> None:
    engine = NativeEngine(PROJECT)
    for question in PROJECT.questions.values():
        compiled = engine.compile(question)
        assert compiled == engine.compile(question)
        answer(connection, compiled)
