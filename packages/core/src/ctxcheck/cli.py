import tempfile
from pathlib import Path
from typing import Annotated

import typer

from ctxcheck.graph.diff import Diff, compare
from ctxcheck.model import gitsource
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.loader import load_project

EXIT_INVALID = 3

app = typer.Typer(no_args_is_help=True, add_completion=False)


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
