"""Snapshots, limits, failures, and both versions end to end on real PostgreSQL."""

import os
import shutil
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from ctxcheck.compare.questions import Results, check_answers
from ctxcheck.engine.base import CompiledQuery
from ctxcheck.graph.diff import compare
from ctxcheck.model.loader import load_project
from ctxcheck.runner.run import Limits, connect_to, execute, run, session
from load import load

STORE = Path(__file__).parents[1] / "examples" / "store"
DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy
BASE = load_project(DEFINITIONS)


@pytest.fixture
def url(connection: psycopg.Connection) -> str:
    load(connection, STORE / "golden")
    return os.environ["CTXCHECK_DATABASE_URL"]


def query(sql: str) -> CompiledQuery:
    return CompiledQuery(sql, {}, (), ("m",))


def statuses(url: str, *sql: str, limits: Limits | None = None) -> list[str]:
    return [o.status for o in run(url, [query(s) for s in sql], limits or Limits()).outcomes]


def test_both_sides_see_the_same_data(url: str, connection: psycopg.Connection) -> None:
    count = query("SELECT count(*) FROM ad_spend")
    with session(url) as snapshot:
        first = execute(snapshot, count, 5, 10)
        connection.execute("INSERT INTO ad_spend VALUES (99, '2026-08-01', 'email', 1)")
        assert execute(snapshot, count, 5, 10) == first


def test_a_failed_query_does_not_stop_the_others(url: str) -> None:
    result = statuses(url, "SELECT nope", "SELECT 1", "DELETE FROM refunds", "SELECT 2")
    assert result == ["error", "ok", "error", "ok"]


def test_timeout_row_limit_and_time_budget(url: str) -> None:
    quick = Limits(statement_seconds=0.2, row_limit=5)
    assert statuses(url, "SELECT pg_sleep(2)", "SELECT 1", limits=quick) == ["timeout", "ok"]
    series = "SELECT generate_series(1, {})"
    assert statuses(url, series.format(5), series.format(6), limits=quick) == ["ok", "truncated"]
    assert statuses(url, "SELECT 1", limits=Limits(total_seconds=0)) == ["budget"]


def test_identical_queries_run_once(url: str) -> None:
    same = query("SELECT count(*) FROM orders")
    result = run(url, [same, same], Limits())
    assert (result.query_count, result.outcomes[0]) == (1, result.outcomes[1])


def test_unreachable_database_is_reported_without_its_address() -> None:
    url = "postgresql://user:hunter2@127.0.0.1:1/x"
    (outcome,) = run(url, [query("SELECT 1")], Limits(connection_attempts=2)).outcomes
    assert outcome.status == "connection"
    assert "hunter2" not in outcome.message and "127.0.0.1" not in outcome.message


def test_lost_connection_is_retried_on_a_new_snapshot(url: str) -> None:
    attempts = []

    def flaky(address: str) -> psycopg.Connection:
        attempts.append(address)
        if len(attempts) == 1:
            raise psycopg.OperationalError("dropped")
        return connect_to(address)

    result = run(url, [query("SELECT 1")], Limits(), flaky)
    assert (len(attempts), result.outcomes[0].status) == (2, "ok")


def test_connection_killed_mid_run_never_looks_successful(url: str) -> None:
    result = statuses(
        url,
        "SELECT 1",
        "SELECT pg_terminate_backend(pg_backend_pid())",
        limits=Limits(connection_attempts=2),
    )
    assert result == ["connection", "connection"]


def check(url: str, tmp_path: Path, file: str, old: str, new: str, **options: object) -> Results:
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, tmp_path / folder)
    path = tmp_path / file
    assert old in path.read_text()
    path.write_text(path.read_text().replace(old, new, 1))
    head = load_project(tmp_path, lenient=True)
    return check_answers(BASE, head, compare(BASE, head), url, Limits(), **options)  # type: ignore[arg-type]


def test_revenue_without_refunds_changes_the_answers(url: str, tmp_path: Path) -> None:
    results = check(
        url,
        tmp_path,
        "metrics/revenue.yml",
        "gross_revenue - discounts",
        "gross_revenue - discounts - refunds",
    )
    by_id = {r.question.id: r for r in results.questions}
    answers = by_id["revenue-last-quarter"].answers
    assert answers is not None
    (change,) = answers.changed
    assert (change.old, change.new) == (Decimal("2770.00"), Decimal("2245.00"))
    roas = by_id["roas-last-quarter"].answers
    assert roas is not None and roas.changed[0].old > roas.changed[0].new
    assert "cac-by-quarter" not in by_id
    assert results.snapshot_time and results.query_count > 0


def test_unchanged_project_has_no_differences(url: str, tmp_path: Path) -> None:
    results = check(
        url, tmp_path, "metrics/revenue.yml", "Sales after", "Sales after", everything=True
    )
    assert len(results.questions) == 40
    for result in results.questions:
        assert result.answers is not None
        assert not (result.answers.changed or result.answers.added or result.answers.removed)
    assert results.query_count <= 40


def test_question_broken_by_a_removed_metric_is_an_error(url: str, tmp_path: Path) -> None:
    results = check(url, tmp_path, "metrics/orders.yml", "name: units_sold", "name: units")
    broken = [r for r in results.questions if r.head.status == "error"]
    assert broken and all(r.base is not None and r.base.status == "ok" for r in broken)
    assert all("units_sold" in r.head.message and r.answers is None for r in broken)
