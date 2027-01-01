from pathlib import Path
from typing import Annotated

import typer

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
