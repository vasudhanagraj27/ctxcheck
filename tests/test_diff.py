"""Which metrics and questions a change reaches."""

import shutil
import subprocess
from pathlib import Path

import pytest
from ctxcheck.cli import app
from ctxcheck.graph.diff import Change, Diff, compare
from ctxcheck.model.loader import load_project
from typer.testing import CliRunner

DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy
BASE = load_project(DEFINITIONS)
DEMO = ("metrics/revenue.yml", "gross_revenue - discounts", "gross_revenue - discounts - refunds")


def changed(tmp_path: Path, *edits: tuple[str, str, str]) -> Diff:
    root = tmp_path / "head"
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, root / folder)
    for file, old, new in edits:
        text = (root / file).read_text()
        assert old in text, old
        (root / file).write_text(text.replace(old, new, 1))
    return compare(BASE, load_project(root, lenient=True))


def test_a_version_compared_with_itself_has_no_differences(tmp_path: Path) -> None:
    result = changed(tmp_path)
    assert (result.metrics, result.affected, result.selected, result.gaps) == ((), {}, (), ())


def test_revenue_change_reaches_everything_built_on_it(tmp_path: Path) -> None:
    result = changed(tmp_path, DEMO)
    assert result.metrics == (Change("logic", "revenue", ("expression",)),)
    assert result.affected == {
        "revenue": ("revenue",),
        "aov": ("revenue", "aov"),
        "gross_margin": ("revenue", "gross_margin"),
        "roas": ("revenue", "roas"),
    }
    assert {"vip-customers-ytd", "roas-by-channel-last-quarter"} <= set(result.selected)
    expected = {k for k, q in BASE.questions.items() if set(q.metrics) & set(result.affected)}
    assert set(result.selected) == expected


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('sql: "unit_price * quantity"', 'sql: "unit_price   *   quantity"'),
        ('expression: "gross_revenue - discounts"', 'expression: "gross_revenue-discounts"'),
    ],
)
def test_formatting_is_not_a_change(tmp_path: Path, old: str, new: str) -> None:
    assert changed(tmp_path, ("metrics/revenue.yml", old, new)).metrics == ()


def test_description_change_is_metadata_and_reaches_nothing(tmp_path: Path) -> None:
    edit = ("metrics/revenue.yml", "Sales after discounts.", "Net sales.")
    result = changed(tmp_path, edit)
    assert result.metrics == (Change("metadata", "revenue", ("description",)),)
    assert (result.affected, result.selected) == ({}, ())


def test_unit_change_counts_as_a_real_change(tmp_path: Path) -> None:
    result = changed(tmp_path, ("metrics/revenue.yml", "unit: usd", "unit: cents"))
    assert result.metrics[0] == Change("logic", "gross_revenue", ("unit",))
    assert "roas" in result.affected


def test_filter_removed_from_a_base_metric(tmp_path: Path) -> None:
    edit = ("metrics/orders.yml", "    filters:\n      - \"orders.status = 'completed'\"\n", "")
    result = changed(tmp_path, edit)
    assert result.affected == {"orders": ("orders",), "aov": ("orders", "aov")}


def test_dimension_change_selects_only_the_questions_that_use_it(tmp_path: Path) -> None:
    edit = (
        "tables/store.yml",
        "{name: category, column: category}",
        "{name: category, column: name}",
    )
    result = changed(tmp_path, edit)
    assert result.affected == {}
    uses_category = {
        k
        for k, q in BASE.questions.items()
        if "category" in q.dimensions or any(f.dimension == "category" for f in q.filters)
    }
    assert set(result.selected) == uses_category


def test_removing_a_used_metric_reports_what_breaks(tmp_path: Path) -> None:
    text = (DEFINITIONS / "metrics" / "revenue.yml").read_text()
    start = text.index("  - name: revenue\n")
    block = text[start : text.index("  - name: cogs")]
    result = changed(tmp_path, ("metrics/revenue.yml", block, ""))
    assert Change("removed", "revenue") in result.metrics
    assert set(result.broken_metrics) == {"aov", "gross_margin", "roas"}
    assert "vip-customers-ytd" in result.broken_questions
    assert "vip-customers-ytd" in result.selected
    assert result.removed_questions == ()


def test_removed_question_is_reported_and_can_leave_a_gap(tmp_path: Path) -> None:
    text = (DEFINITIONS / "questions" / "marketing.yml").read_text()
    start = text.index("  - id: cac-by-channel")
    block = text[start : text.index("  - id: new-customers-by-channel")]
    result = changed(tmp_path, ("questions/marketing.yml", block, ""))
    assert result.removed_questions == ("cac-by-channel", "cac-by-quarter")
    assert result.gaps == ()  # nothing about cac itself changed


def test_new_metric_without_a_question_is_not_a_gap_unless_affected(tmp_path: Path) -> None:
    added = (
        "metrics:\n",
        "metrics:\n  - {name: net, label: Net, description: n, type: derived, "
        "expression: revenue, owner: finance, tier: 1, unit: usd}\n",
    )
    result = changed(tmp_path, ("metrics/revenue.yml", *added), DEMO)
    assert Change("added", "net") in result.metrics
    assert result.affected["net"] == ("revenue", "net")
    assert result.gaps == ("net",)


def test_declared_rename(tmp_path: Path) -> None:
    result = changed(
        tmp_path,
        ("metrics/orders.yml", "name: units_sold", "name: units\n    renamed_from: units_sold"),
    )
    assert result.metrics == (Change("renamed", "units", ("units_sold",)),)
    assert "holiday-units" in result.broken_questions


def git(repository: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repository), *identity, *args], check=True, capture_output=True
    )


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, tmp_path / "store" / folder)
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "checkout", "-qb", "change")
    return tmp_path


def run_diff(repository: Path, head: str = "change") -> tuple[int, str]:
    args = ["diff", "--repo", str(repository), "--path", "store", "--base", "main", "--head", head]
    done = CliRunner().invoke(app, args)
    return done.exit_code, done.output


def test_diff_command_reads_commits_not_the_working_copy(repository: Path) -> None:
    target = repository / "store" / DEMO[0]
    target.write_text(target.read_text().replace(DEMO[1], DEMO[2]))
    git(repository, "commit", "-qam", "change")
    target.write_text("uncommitted rubbish")
    code, output = run_diff(repository)
    assert code == 0 and "revenue -> roas" in output
    assert target.read_text() == "uncommitted rubbish"


def test_diff_refuses_links_and_unknown_commits(repository: Path) -> None:
    (repository / "store" / "metrics" / "link.yml").symlink_to("/etc/hosts")
    git(repository, "add", "-A")
    git(repository, "commit", "-qm", "link")
    code, output = run_diff(repository)
    assert code == 3 and "not a link" in output
    assert run_diff(repository, head="--output=/tmp/x")[0] == 3
