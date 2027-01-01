"""Run every benchmark case and write results.json and results.md.

Needs CTXCHECK_DATABASE_URL pointing at a throwaway database: it loads the demo store.
"""

import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import psycopg
import yaml
from ctxcheck.check import check
from ctxcheck.engine.native import NativeEngine
from ctxcheck.graph.diff import compare
from ctxcheck.model import gitsource
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.loader import load_project
from ctxcheck.model.types import Question, TimeRange
from ctxcheck.runner.run import Limits, run

sys.path.insert(0, str(Path(__file__).parents[1] / "examples" / "store"))
from generate import SIZES, generate, write_csv
from load import load

HERE = Path(__file__).parent
DEFINITIONS = HERE.parent / "tests" / "fixtures" / "store"  # frozen copy
CAUGHT = ("BLOCK", "NOT_VERIFIED", "INVALID")


def apply(root: Path, step: dict[str, str]) -> None:
    """Make one edit. Fails loudly if the case no longer matches the example store."""
    path = root / step["file"]
    if "write" in step:
        path.write_text(step["write"])
        return
    if "move_to" in step:
        path.rename(root / step["move_to"])
        return
    text = path.read_text()
    if "cut_from" in step:
        start = text.index(step["cut_from"])
        path.write_text(text[:start] + text[text.index(step["cut_to"], start) :])
        return
    start = text.index(step["after"]) if "after" in step else 0
    position = text.index(step["find"], start)
    path.write_text(text[:position] + step["replace"] + text[position + len(step["find"]) :])


def git(root: Path, *args: str) -> None:
    identity = ["-c", "user.name=bench", "-c", "user.email=bench@example.com"]
    subprocess.run(["git", "-C", str(root), *identity, *args], check=True, capture_output=True)


def build(root: Path, case: dict[str, Any]) -> None:
    for name in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / name, root / name)
    shutil.copy(DEFINITIONS / "ctxcheck.yml", root)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    for step in case["steps"]:
        apply(root, step)
    git(root, "add", "-A")
    git(root, "commit", "-qm", "change")


def baseline(root: Path, url: str) -> str:
    """Validate the files, then run one query on each directly edited metric."""
    with tempfile.TemporaryDirectory() as scratch:
        roots = [Path(scratch) / side for side in ("base", "head")]
        for ref, target in zip(("HEAD~1", "HEAD"), roots, strict=True):
            gitsource.export(root, gitsource.resolve(root, ref), ".", target)
        try:
            base, head = load_project(roots[0]), load_project(roots[1])
        except DefinitionError:
            return "BLOCK"
    edited = [c.name for c in compare(base, head).metrics if c.name in head.metrics]
    period = TimeRange.model_validate({"start": "2026-07-01", "end": "2026-10-01"})
    engine = NativeEngine(head)
    queries = [
        engine.compile(
            Question(id="b", text="b", owner="b", tier=1, metrics=(name,), time_range=period)
        )
        for name in edited
    ]
    outcomes = run(url, queries, Limits()).outcomes
    return "PASS" if all(o.status == "ok" for o in outcomes) else "BLOCK"


def score(group: str, url: str) -> list[dict[str, Any]]:
    rows = []
    for path in sorted((HERE / "cases" / group).glob("*.yml")):
        case = yaml.safe_load(path.read_text())
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            build(root, case)
            try:
                report = check(root, ".", "HEAD~1", "HEAD", url)
                verdict = report["verdict"]
                queries, seconds = report["query_count"], report["duration_seconds"]
            except DefinitionError:
                verdict, queries, seconds = "INVALID", 0, 0.0
            rows.append(
                {
                    "case": path.stem,
                    "kind": case["kind"],
                    "description": case["description"],
                    "expected": case["expected"],
                    "verdict": verdict,
                    "baseline": baseline(root, url),
                    "queries": queries,
                    "seconds": seconds,
                }
            )
    return rows


def summary(rows: list[dict[str, Any]], tool: str) -> dict[str, str]:
    bad = [r for r in rows if r["kind"] == "bad"]
    safe = [r for r in rows if r["kind"] == "safe"]
    return {
        "bad changes caught": f"{sum(r[tool] in CAUGHT for r in bad)} of {len(bad)}",
        "  of which NOT_VERIFIED": str(sum(r[tool] == "NOT_VERIFIED" for r in bad)),
        "safe changes wrongly blocked": f"{sum(r[tool] in CAUGHT for r in safe)} of {len(safe)}",
    }


def markdown(results: dict[str, list[dict[str, Any]]]) -> str:
    lines = [
        "# Benchmark results",
        "",
        "Reproduce with `uv run python benchmarks/run.py`.",
        "",
        "The cases are synthetic, few, and written by the author of the tool. They do not show",
        "accuracy on real projects. Expected verdicts were committed before the first run.",
        "The baseline validates the files and runs one query on each directly edited metric.",
    ]
    titles = {"main": "Main cases", "holdout": "Holdout (rules not tuned on these)"}
    for group, rows in results.items():
        lines += [
            "",
            f"## {titles[group]}",
            "",
            "| Measure | ctxcheck | Baseline |",
            "|---|---|---|",
        ]
        ours, theirs = summary(rows, "verdict"), summary(rows, "baseline")
        lines += [f"| {k.strip()} | {ours[k]} | {theirs[k]} |" for k in ours]
        queries = [r["queries"] for r in rows]
        lines.append(f"| median queries per check | {statistics.median(queries):g} | |")
        lines += ["", "| Case | Kind | Expected | ctxcheck | Baseline |", "|---|---|---|---|---|"]
        lines += [
            f"| {r['case']} | {r['kind']} | {r['expected']} | {r['verdict']} | {r['baseline']} |"
            for r in rows
        ]
        misses = [r for r in rows if r["kind"] == "bad" and r["verdict"] not in CAUGHT]
        wrong = [r for r in rows if r["kind"] == "safe" and r["verdict"] in CAUGHT]
        for title, items in (("Missed", misses), ("Wrongly blocked", wrong)):
            if items:
                lines += ["", f"**{title}:**", ""]
                lines += [f"- `{r['case']}`: {r['description']}" for r in items]
    seconds = [r["seconds"] for rows in results.values() for r in rows]
    lines += [
        "",
        f"Seconds per check where this file was made: median {statistics.median(seconds):.1f}, "
        f"longest {max(seconds):.1f}. Times vary by machine.",
    ]
    return "\n".join(lines) + "\n"


def run_all(url: str) -> dict[str, list[dict[str, Any]]]:
    with tempfile.TemporaryDirectory() as scratch, psycopg.connect(url) as connection:
        write_csv(generate(SIZES["demo"]), Path(scratch))
        load(connection, Path(scratch))
    return {group: score(group, url) for group in ("main", "holdout")}


def stable(results: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """Everything that must be the same on every machine."""
    return {
        g: [{k: v for k, v in r.items() if k != "seconds"} for r in rows]
        for g, rows in results.items()
    }


def main() -> None:
    results = run_all(os.environ["CTXCHECK_DATABASE_URL"])
    (HERE / "results.json").write_text(json.dumps(stable(results), indent=2) + "\n")
    (HERE / "results.md").write_text(markdown(results))
    print(markdown(results))
    unexpected = [
        r["case"] for rows in results.values() for r in rows if r["verdict"] != r["expected"]
    ]
    print("Verdicts that differ from what was expected:", unexpected or "none")


if __name__ == "__main__":
    main()
