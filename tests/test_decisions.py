"""The ad budget rule, on the demo data."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import psycopg
import pytest
from ctxcheck.check import check
from ctxcheck.model.errors import DefinitionError
from ctxcheck.report.markdown import render
from generate import SIZES, generate, write_csv
from load import load

DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy


def git(repository: Path, *args: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", "-C", str(repository), *identity, *args], check=True, capture_output=True
    )


def changed_store(root: Path, url: str, intent: str, policy: tuple[str, str] | None = None) -> Any:
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, root / folder)
    text = (DEFINITIONS / "ctxcheck.yml").read_text()
    if policy:
        text = text.replace(*policy)
    (root / "ctxcheck.yml").write_text(text)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    metrics = root / "metrics" / "revenue.yml"
    metrics.write_text(
        metrics.read_text().replace(
            "gross_revenue - discounts", "gross_revenue - discounts - refunds"
        )
    )
    (root / "ctxcheck-intent.yml").write_text(intent)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "change")
    return check(root, ".", "HEAD~1", "HEAD", url)


@pytest.fixture
def url(connection: psycopg.Connection, tmp_path: Path) -> str:
    write_csv(generate(SIZES["demo"]), tmp_path / "data")
    load(connection, tmp_path / "data")
    return os.environ["CTXCHECK_DATABASE_URL"]


INTENT = "version: 1\nreason: r\nexpected_changes: [{metric: revenue}, {metric: aov}]\n"


def test_demo_change_flips_the_ad_budget_decision(url: str, tmp_path: Path) -> None:
    report = changed_store(tmp_path / "repo", url, INTENT)
    (decision,) = report["decisions"]
    assert (decision["before"], decision["after"]) == ("Increase ad spend", "Hold ad spend")
    assert float(decision["before_value"]) >= 3 > float(decision["after_value"])
    (flip,) = [f for f in report["findings"] if f["kind"] == "decision_changed"]
    assert (flip["verdict"], flip["path"]) == ("BLOCK", ["revenue", "roas"])
    assert "Decision changed" in render(report)


def test_declaring_the_metric_turns_the_flip_into_a_warning(url: str, tmp_path: Path) -> None:
    intent = INTENT.replace("{metric: aov}", "{metric: aov}, {metric: roas}")
    report = changed_store(tmp_path / "repo", url, intent)
    (flip,) = [f for f in report["findings"] if f["kind"] == "decision_changed"]
    assert flip["verdict"] == "WARN"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("question: roas-last-quarter", "question: nope", "unknown question"),
        ("metric: roas", "metric: aov", "does not ask for"),
        ("question: roas-last-quarter", "question: roas-by-month-ytd", "must not have"),
    ],
)
def test_a_rule_that_cannot_be_applied_is_invalid(
    url: str, tmp_path: Path, old: str, new: str, message: str
) -> None:
    with pytest.raises(DefinitionError, match=message):
        changed_store(tmp_path / "repo", url, INTENT, (old, new))
