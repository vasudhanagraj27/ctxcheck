"""Verdicts, end to end from two Git commits to a report."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import psycopg
import pytest
from ctxcheck.check import check
from ctxcheck.cli import app
from ctxcheck.compare.questions import QuestionResult, Results
from ctxcheck.graph.diff import compare
from ctxcheck.model.loader import load_project
from ctxcheck.policy.verdict import Verdict, evaluate
from ctxcheck.report.markdown import escape
from ctxcheck.runner.run import Outcome, Status
from generate import generate, write_csv
from hypothesis import given
from hypothesis import strategies as st
from load import load
from typer.testing import CliRunner

STORE = Path(__file__).parents[1] / "examples" / "store"
DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy
BASE = load_project(DEFINITIONS)
REFUNDS = (
    "metrics/revenue.yml",
    "gross_revenue - discounts",
    "gross_revenue - discounts - refunds",
)
INTENT = """version: 1
reason: Finance reports revenue after refunds.
expected_changes:
  - metric: revenue
  - metric: aov
"""


def git(repository: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repository), *identity, *args], check=True, capture_output=True
    )


@pytest.fixture
def url(connection: psycopg.Connection, tmp_path: Path) -> str:
    write_csv(generate(3000), tmp_path / "data")
    load(connection, tmp_path / "data")
    return os.environ["CTXCHECK_DATABASE_URL"]


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, root / folder)
    shutil.copy(DEFINITIONS / "ctxcheck.yml", root)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "change")
    return root


def commit(root: Path, *edits: tuple[str, str, str], **files: str) -> None:
    for file, old, new in edits:
        text = (root / file).read_text()
        assert old in text, old
        (root / file).write_text(text.replace(old, new, 1))
    for name, content in files.items():
        (root / {"intent": "ctxcheck-intent.yml", "policy": "ctxcheck.yml"}[name]).write_text(
            content
        )
    git(root, "add", "-A")
    git(root, "commit", "-qm", "change", "--allow-empty")


def run(root: Path, url: str, **options: Any) -> dict[str, Any]:
    return check(root, ".", "main", "change", url, **options)


def found(report: dict[str, Any], verdict: str) -> set[tuple[str, str | None]]:
    return {(f["question"], f["metric"]) for f in report["findings"] if f["verdict"] == verdict}


def test_demo_change_blocks_and_names_the_undeclared_effects(repository: Path, url: str) -> None:
    commit(repository, REFUNDS, intent=INTENT)
    report = run(repository, url)
    assert report["verdict"] == "BLOCK"
    blocked = found(report, "BLOCK")
    assert {("roas-last-quarter", "roas"), ("margin-last-quarter", "gross_margin")} <= blocked
    assert ("vip-customers-ytd", "revenue") in blocked  # who is in the list
    assert {m for _, m in blocked} <= {"roas", "gross_margin", "revenue"}
    assert ("revenue-last-quarter", "revenue") in found(report, "WARN")
    assert ("aov-last-quarter", "aov") in found(report, "WARN")
    assert report["could_affect"]["roas"] == ["revenue", "roas"]


def test_declaring_everything_gives_warn(repository: Path, url: str) -> None:
    intent = INTENT + (
        "  - metric: roas\n  - metric: gross_margin\n"
        "expected_question_changes: [vip-customers-ytd, top-products-last-quarter]\n"
    )
    commit(repository, REFUNDS, intent=intent)
    assert run(repository, url)["verdict"] == "WARN"


def test_a_version_compared_with_itself_passes(repository: Path, url: str) -> None:
    commit(repository)
    report = run(repository, url, everything=True)
    assert (report["verdict"], report["findings"], report["questions_run"]) == ("PASS", [], 40)


def test_an_intent_file_from_an_earlier_change_does_not_count(repository: Path, url: str) -> None:
    git(repository, "checkout", "-q", "main")
    commit(repository, intent=INTENT)
    git(repository, "checkout", "-qB", "change")
    commit(repository, REFUNDS)
    report = run(repository, url)
    assert report["intent_reason"] is None
    assert ("revenue-last-quarter", "revenue") in found(report, "BLOCK")


def test_lowering_tiers_or_loosening_tolerance_does_not_help(repository: Path, url: str) -> None:
    metrics = (repository / "metrics/marketing.yml").read_text()
    (repository / "metrics/marketing.yml").write_text(metrics.replace("tier: 1", "tier: 3"))
    questions = (repository / "questions/marketing.yml").read_text()
    loose = questions.replace("tier: 1", "tier: 3").replace("relative: 0.001", "relative: 5")
    (repository / "questions/marketing.yml").write_text(loose)
    commit(repository, REFUNDS)
    assert ("roas-last-quarter", "roas") in found(run(repository, url), "BLOCK")


def test_the_policy_comes_from_the_base_version(repository: Path, url: str) -> None:
    commit(
        repository,
        REFUNDS,
        policy="version: 1\ndefault_tolerance: {relative: 100}\nlimits: {row_limit: 1}\n",
    )
    report = run(repository, url)
    assert report["verdict"] == "BLOCK" and not report["unverified"]


def test_removed_and_edited_questions_must_be_declared(repository: Path, url: str) -> None:
    text = (repository / "questions/marketing.yml").read_text()
    start = text.index("  - id: cac-by-channel")
    block = text[start : text.index("  - id: cac-by-quarter")]
    edit = ("questions/marketing.yml", block, "")
    commit(repository, edit)
    assert ("cac-by-channel", None) in found(run(repository, url), "BLOCK")
    intent = "version: 1\nreason: retired\nexpected_question_removals: [cac-by-channel]\n"
    commit(repository, intent=intent)
    assert run(repository, url)["verdict"] == "WARN"


@pytest.mark.parametrize(("tier", "verdict"), [(1, "NOT_VERIFIED"), (2, "WARN")])
def test_affected_metric_without_a_question(
    repository: Path, url: str, tier: int, verdict: str
) -> None:
    git(repository, "checkout", "-q", "main")
    metric = (
        "metrics:\n  - {name: unasked, label: U, description: d, type: derived, "
        f"expression: units_sold, owner: x, tier: {tier}, unit: count}}\n"
    )
    commit(repository, ("metrics/orders.yml", "metrics:\n", metric))
    git(repository, "checkout", "-qB", "change")
    commit(
        repository,
        ("metrics/orders.yml", 'sql: "quantity"', 'sql: "quantity * 1"'),
        intent="version: 1\nreason: r\nexpected_changes: [{metric: units_sold}]\n",
    )
    report = run(repository, url)
    assert (report["verdict"], report["coverage_gaps"]) == (verdict, ["unasked"])


def test_base_query_failure_is_not_verified(
    repository: Path, url: str, connection: psycopg.Connection
) -> None:
    commit(repository, REFUNDS, intent=INTENT)
    connection.execute("DROP TABLE ad_spend")
    report = run(repository, url)
    assert "roas-last-quarter" in report["unverified"]


@pytest.mark.parametrize(
    "limits",
    ["statement_seconds: 0.001", "total_seconds: 0.000001", "row_limit: 1"],
)
def test_limits_from_the_base_policy_give_not_verified(
    repository: Path, url: str, limits: str
) -> None:
    git(repository, "checkout", "-q", "main")
    commit(repository, policy=f"version: 1\nlimits: {{{limits}}}\n")
    git(repository, "checkout", "-qB", "change")
    commit(repository, ("metrics/orders.yml", 'sql: "quantity"', 'sql: "quantity * 1"'))
    report = run(repository, url, everything=True)
    assert report["verdict"] in ("NOT_VERIFIED", "BLOCK") and report["unverified"]


def test_unreachable_database_is_not_verified_and_hidden(repository: Path) -> None:
    commit(repository, REFUNDS, intent=INTENT)
    report = run(repository, "postgresql://u:hunter2@127.0.0.1:1/x")
    assert report["verdict"] == "NOT_VERIFIED"
    assert "hunter2" not in json.dumps(report)


def test_broken_definition_blocks(repository: Path, url: str) -> None:
    commit(repository, ("metrics/orders.yml", "name: units_sold", "name: units"))
    report = run(repository, url)
    assert report["verdict"] == "BLOCK"
    assert any(f["kind"] == "question_failed" for f in report["findings"])


def test_declared_rename_compares_the_same_question(repository: Path, url: str) -> None:
    rename = ("metrics/orders.yml", "name: units_sold", "name: units\n    renamed_from: units_sold")
    text = (repository / "questions/merchandising.yml").read_text()
    (repository / "questions/merchandising.yml").write_text(text.replace("[units_sold]", "[units]"))
    commit(
        repository,
        rename,
        intent="version: 1\nreason: rename\nexpected_changes: [{metric: units}]\n"
        "expected_question_changes: "
        "[units-by-category, units-by-product-september, holiday-units]\n",
    )
    report = run(repository, url)
    assert report["verdict"] == "WARN" and not report["questions"]


def test_report_is_repeatable_and_hides_named_dimensions(repository: Path, url: str) -> None:
    git(repository, "checkout", "-q", "main")
    commit(repository, policy="version: 1\nreport: {max_rows: 3, hide_dimensions: [customer]}\n")
    git(repository, "checkout", "-qB", "change")
    commit(repository, REFUNDS, intent=INTENT)
    first, second = run(repository, url), run(repository, url)
    for report in (first, second):
        del report["snapshot_time"], report["duration_seconds"]
    assert first == second
    vip = next(q for q in first["questions"] if q["id"] == "vip-customers-ytd")
    assert {r[0] for r in vip["removed"] + vip["changed"]} == {"(hidden)"}
    assert len(vip["changed"]) == 3 < vip["changed_total"]


def test_check_and_render_commands(repository: Path, url: str, tmp_path: Path) -> None:
    commit(repository, REFUNDS, intent=INTENT)
    args = ["check", "--repo", str(repository), "--base", "main", "--head", "change"]
    out = tmp_path / "report.json"
    done = CliRunner().invoke(app, [*args, "--format", "json", "--out", str(out)])
    assert done.exit_code == 1, done.output
    rendered = CliRunner().invoke(app, ["render", str(out)])
    assert "## ctxcheck: BLOCK" in rendered.output and "revenue -> roas" in rendered.output
    assert CliRunner().invoke(app, args, env={"CTXCHECK_DATABASE_URL": ""}).exit_code == 3


def test_read_only_role_can_run_the_check(
    repository: Path, url: str, connection: psycopg.Connection
) -> None:
    connection.execute((STORE / "readonly_role.sql").read_bytes())
    connection.execute("ALTER ROLE ctxcheck_reader PASSWORD 'local-only'")
    reader = psycopg.conninfo.make_conninfo(url, user="ctxcheck_reader", password="local-only")
    commit(repository, REFUNDS, intent=INTENT)
    assert run(repository, reader)["verdict"] == "BLOCK"
    with psycopg.connect(reader) as limited, pytest.raises(psycopg.errors.InsufficientPrivilege):
        limited.execute("DELETE FROM refunds")


statuses = st.sampled_from(["ok", "error", "timeout", "truncated", "budget", "connection"])


@given(st.lists(st.tuples(statuses, statuses), min_size=1, max_size=8))
def test_an_incomplete_run_never_passes(pairs: list[tuple[Status, Status]]) -> None:
    question = BASE.questions["revenue-last-quarter"]
    results = Results(
        tuple(QuestionResult(question, "", "", Outcome(a), Outcome(b), None) for a, b in pairs),
        None,
        0,
    )
    verdict, _ = evaluate(BASE, BASE, compare(BASE, BASE), results, None)
    if any((a, b) != ("ok", "ok") for a, b in pairs):
        assert verdict in (Verdict.NOT_VERIFIED, Verdict.BLOCK)


def test_report_text_is_escaped() -> None:
    hostile = escape("<img src=x> | [link](y) @team\n# title")
    assert "<img" not in hostile.replace("\\<", "") and "\n" not in hostile
    assert "@team" not in hostile


def test_bad_arguments_exit_as_invalid_configuration(
    repository: Path, url: str, tmp_path: Path
) -> None:
    unknown = ["check", "--repo", str(repository), "--base", "nope"]
    assert CliRunner().invoke(app, unknown).exit_code == 3
    outside = ["check", "--repo", str(repository), "--base", "main", "--path", "../elsewhere"]
    assert CliRunner().invoke(app, outside).exit_code == 3
    (tmp_path / "other.json").write_text("{}")
    assert CliRunner().invoke(app, ["render", str(tmp_path / "other.json")]).exit_code == 3


def test_fail_on_warn_and_printed_output(repository: Path, url: str) -> None:
    commit(
        repository,
        ("metrics/orders.yml", 'sql: "quantity"', 'sql: "quantity * 2"'),
        intent="version: 1\nreason: r\nexpected_changes: [{metric: units_sold}]\n",
    )
    args = ["check", "--repo", str(repository), "--base", "main", "--head", "change"]
    warned = CliRunner().invoke(app, args)
    assert warned.exit_code == 0 and "## ctxcheck: WARN" in warned.output
    assert CliRunner().invoke(app, [*args, "--fail-on-warn"]).exit_code == 1


def test_a_crash_never_prints_the_database_address(repository: Path) -> None:
    commit(repository, REFUNDS, intent=INTENT)
    args = ["check", "--repo", str(repository), "--base", "main", "--head", "change"]
    url = "postgresql://user:hunter2@[broken"
    done = CliRunner().invoke(app, args, env={"CTXCHECK_DATABASE_URL": url})
    assert done.exit_code == 2, done.output
    assert "hunter2" not in done.output and "could not finish" in done.output
