import json
import os
import tempfile
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from ctxcheck.check import check as run_check
from ctxcheck.graph.diff import Diff, compare
from ctxcheck.model import gitsource
from ctxcheck.model.config import load_intent, load_policy
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.loader import load_project
from ctxcheck.policy.decisions import validate_decisions
from ctxcheck.report.markdown import render as to_markdown

EXIT_INVALID = 3
EXIT_CODES = {"PASS": 0, "WARN": 0, "BLOCK": 1, "NOT_VERIFIED": 2}


class Format(StrEnum):
    markdown = "markdown"
    json = "json"


# Crash reports must not print local variables: one of them holds the database address.
app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)


@app.callback()
def main() -> None:
    """Show which business answers change before a definition change goes live."""


@app.command()
def validate(
    path: Annotated[Path, typer.Option(help="Project directory.")] = Path("."),
) -> None:
    """Check definitions and saved questions."""
    try:
        project = load_project(path)
        validate_decisions(load_policy(path), project)
        load_intent(path)
    except DefinitionError as error:
        for problem in error.problems:
            typer.echo(str(problem), err=True)
        raise typer.Exit(EXIT_INVALID) from error
    typer.echo(
        f"OK: {len(project.tables)} tables, {len(project.metrics)} metrics, "
        f"{len(project.questions)} questions"
    )


def _diff_commits(repository: Path, path: str, base: str, head: str) -> Diff:
    commits = [gitsource.resolve(repository, ref) for ref in (base, head)]
    with tempfile.TemporaryDirectory() as scratch:
        roots = [Path(scratch) / side for side in ("base", "head")]
        for commit, root in zip(commits, roots, strict=True):
            gitsource.export(repository, commit, path, root)
        return compare(load_project(roots[0]), load_project(roots[1], lenient=True))


def _describe(result: Diff) -> list[str]:
    lines = ["Changed metrics:"]
    for change in result.metrics:
        detail = f" ({', '.join(change.fields)})" if change.fields else ""
        lines.append(f"  {change.name}: {change.kind}{detail}")
    lines.append("Could be affected:")
    lines += [f"  {' -> '.join(path)}" for _, path in sorted(result.affected.items())]
    lines.append(f"Saved questions to run: {len(result.selected)}")
    lines += [f"  {key}" for key in result.selected]
    for title, items in (
        ("Added questions", result.added_questions),
        ("Removed questions", result.removed_questions),
        ("Edited questions", result.edited_questions),
        ("Affected metrics with no saved question", result.gaps),
    ):
        if items:
            lines.append(f"{title}: {', '.join(items)}")
    for broken_title, broken in (
        ("Broken metrics", result.broken_metrics),
        ("Broken questions", result.broken_questions),
    ):
        if broken:
            lines.append(f"{broken_title}:")
            lines += [f"  {name}: {why}" for name, why in broken.items()]
    return lines


@app.command()
def diff(
    base: Annotated[str, typer.Option(help="Commit or branch before the change.")],
    head: Annotated[str, typer.Option(help="Commit or branch with the change.")] = "HEAD",
    path: Annotated[str, typer.Option(help="Project folder inside the repository.")] = ".",
    repo: Annotated[Path, typer.Option(help="Git repository.")] = Path("."),
) -> None:
    """List what a definition change touches, without running any query."""
    try:
        result = _diff_commits(repo, path, base, head)
    except DefinitionError as error:
        for problem in error.problems:
            typer.echo(str(problem), err=True)
        raise typer.Exit(EXIT_INVALID) from error
    typer.echo("\n".join(_describe(result)))


@app.command()
def check(
    base: Annotated[str, typer.Option(help="Commit or branch before the change.")],
    head: Annotated[str, typer.Option(help="Commit or branch with the change.")] = "HEAD",
    path: Annotated[str, typer.Option(help="Project folder inside the repository.")] = ".",
    repo: Annotated[Path, typer.Option(help="Git repository.")] = Path("."),
    output: Annotated[Format, typer.Option("--format")] = Format.markdown,
    out: Annotated[Path | None, typer.Option(help="Write here instead of the screen.")] = None,
    everything: Annotated[bool, typer.Option("--all", help="Run every saved question.")] = False,
    fail_on_warn: Annotated[bool, typer.Option(help="Exit 1 on WARN.")] = False,
) -> None:
    """Run saved questions on both versions and give a verdict."""
    url = os.environ.get("CTXCHECK_DATABASE_URL")
    if not url:
        typer.echo("CTXCHECK_DATABASE_URL is not set", err=True)
        raise typer.Exit(EXIT_INVALID)
    try:
        report = run_check(repo, path, base, head, url, everything)
    except DefinitionError as error:
        for problem in error.problems:
            typer.echo(str(problem), err=True)
        raise typer.Exit(EXIT_INVALID) from error
    except Exception as error:
        # Only the type: a driver's message can quote the address. The check did not finish.
        typer.echo(f"the check could not finish ({type(error).__name__})", err=True)
        raise typer.Exit(EXIT_CODES["NOT_VERIFIED"]) from None
    text = _write(report, output)
    if out:
        out.write_text(text, encoding="utf-8")
        typer.echo(f"{report['verdict']}: report written to {out}")
    else:
        typer.echo(text)
    code = EXIT_CODES[report["verdict"]]
    if fail_on_warn and report["verdict"] == "WARN":
        code = 1
    raise typer.Exit(code)


def _write(report: dict[str, Any], output: Format) -> str:
    if output is Format.json:
        return json.dumps(report, indent=2) + "\n"
    return to_markdown(report)


@app.command()
def render(
    report: Path,
    output: Annotated[Format, typer.Option("--format")] = Format.markdown,
) -> None:
    """Turn a saved JSON report into another format."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        if data["format_version"] != 1:
            raise ValueError("unsupported report format")
        text = _write(data, output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        typer.echo(f"{report}: not a ctxcheck report", err=True)
        raise typer.Exit(EXIT_INVALID) from error
    typer.echo(text)
