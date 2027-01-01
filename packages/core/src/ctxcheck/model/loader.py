"""Load a project directory and report every problem with its file and line."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlglot import exp

from ctxcheck.model import yamlsource
from ctxcheck.model.errors import DefinitionError, Problem
from ctxcheck.model.project import Project, Unreachable
from ctxcheck.model.sqlcheck import UnsafeSql, column_refs, parse_derived, parse_fragment
from ctxcheck.model.types import (
    TIME_GRAINS,
    Metric,
    MetricFile,
    Question,
    QuestionFile,
    Table,
    TableFile,
)

DIRECTORIES: dict[str, type[BaseModel]] = {
    "tables": TableFile,
    "metrics": MetricFile,
    "questions": QuestionFile,
}
Location = tuple[yamlsource.Source, tuple[str | int, ...]]


def _read_all(root: Path) -> tuple[list[tuple[str, yamlsource.Source, Any]], list[Problem]]:
    problems: list[Problem] = []
    parsed: list[tuple[str, yamlsource.Source, Any]] = []
    files: list[tuple[str, Path]] = []
    for directory in DIRECTORIES:
        folder = root / directory
        if not folder.is_dir():
            problems.append(Problem(directory, 1, "directory is missing"))
        elif not folder.resolve().is_relative_to(root.resolve()):
            problems.append(Problem(directory, 1, "points outside the project"))
        else:
            files += [
                (directory, p) for p in sorted(folder.iterdir()) if p.suffix in (".yml", ".yaml")
            ]
    if len(files) > yamlsource.MAX_FILES:
        return [], [
            *problems,
            Problem(".", 1, f"more than {yamlsource.MAX_FILES} definition files"),
        ]
    for directory, path in files:
        try:
            source = yamlsource.read(path, root)
            parsed.append((directory, source, DIRECTORIES[directory].model_validate(source.data)))
        except DefinitionError as error:
            problems += error.problems
        except ValidationError as error:
            for item in error.errors():
                field = ".".join(str(part) for part in item["loc"])
                problems.append(source.problem(item["loc"], f"{field or 'file'}: {item['msg']}"))
    return parsed, problems


def load_project(root: Path, lenient: bool = False) -> Project:
    """With lenient, metrics and questions that cannot work are set aside instead of raising.

    That is for the version under review, where breakage is a finding. Unreadable files and
    bad tables still raise.
    """
    parsed, problems = _read_all(root)
    if problems:
        raise DefinitionError(problems)

    tables: dict[str, Table] = {}
    metrics: dict[str, Metric] = {}
    questions: dict[str, Question] = {}
    where: dict[tuple[str, str], Location] = {}

    for directory, source, document in parsed:
        stores: dict[str, dict[str, Any]] = {
            "tables": tables,
            "metrics": metrics,
            "questions": questions,
        }
        store, items = stores[directory], getattr(document, directory)
        for index, item in enumerate(items):
            key = item.id if isinstance(item, Question) else item.name
            path = (directory, index)
            if key in store:
                problems.append(source.problem(path, f"'{key}' is defined twice"))
                continue
            store[key] = item
            where[directory, key] = (source, path)

    project = Project(tables, metrics, questions)
    failed: dict[tuple[str, str], str] = {}

    def report(kind: str, key: str, suffix: Sequence[str | int], message: str) -> None:
        source, path = where[kind, key]
        failed.setdefault((kind, key), message)
        problems.append(source.problem((*path, *suffix), f"{key}: {message}"))

    _check_tables(project, report)
    if problems:
        raise DefinitionError(problems)

    # Removing a broken metric can break the ones built on it, so repeat until none are left.
    while True:
        failed.clear()
        _check_metrics(project, report)
        if not failed:
            break
        if not lenient:
            raise DefinitionError(problems)
        for (_, name), message in failed.items():
            project.broken_metrics[name] = (metrics.pop(name), message)

    failed.clear()
    _check_questions(project, report)
    if failed:
        if not lenient:
            raise DefinitionError(problems)
        for (_, key), message in failed.items():
            project.broken_questions[key] = (questions.pop(key), message)
    return project


def _check_tables(project: Project, report: Any) -> None:
    for name, table in project.tables.items():
        columns = set(table.columns)
        if table.primary_key not in columns:
            report("tables", name, ("primary_key",), "primary key is not a column")
        for i, dimension in enumerate(table.dimensions):
            if dimension.column not in columns:
                report("tables", name, ("dimensions", i), f"unknown column '{dimension.column}'")
            if dimension.name in TIME_GRAINS:
                report("tables", name, ("dimensions", i), f"'{dimension.name}' is reserved")
        for i, join in enumerate(table.joins):
            if join.to not in project.tables:
                report("tables", name, ("joins", i), f"unknown table '{join.to}'")
            if join.column not in columns:
                report("tables", name, ("joins", i), f"unknown column '{join.column}'")


def _check_columns(project: Project, table: str, refs: list[tuple[str, str]]) -> None:
    for qualifier, column in refs:
        target = qualifier or table
        if target not in project.tables:
            raise UnsafeSql(f"unknown table '{target}'")
        project.resolve_table(table, target)
        if column not in project.tables[target].columns:
            raise UnsafeSql(f"unknown column '{target}.{column}'")


def parse_fragment_or_none(text: str) -> exp.Expression | None:
    try:
        return parse_fragment(text)
    except UnsafeSql:
        return None


def _check_metrics(project: Project, report: Any) -> None:
    valid = True
    for name, metric in project.metrics.items():
        if metric.type == "derived":
            assert metric.expression is not None
            try:
                parse_derived(metric.expression)
                for used in project.inputs(name):
                    if used not in project.metrics:
                        raise UnsafeSql(f"unknown metric '{used}'")
            except UnsafeSql as error:
                report("metrics", name, ("expression",), str(error))
                valid = False
            continue
        assert metric.table and metric.sql and metric.time_dimension
        if metric.table not in project.tables:
            report("metrics", name, ("table",), f"unknown table '{metric.table}'")
            continue
        fragments: list[tuple[tuple[str | int, ...], str]] = [
            (("sql",), metric.sql),
            (("time_dimension",), metric.time_dimension),
        ]
        for i, condition in enumerate(metric.filters):
            fragments.append((("filters", i), condition))
        time = parse_fragment_or_none(metric.time_dimension)
        if not (isinstance(time, exp.Column) and time.table):
            report("metrics", name, ("time_dimension",), "must be written as table.column")
        for location, text in fragments:
            try:
                _check_columns(project, metric.table, column_refs(parse_fragment(text)))
            except (UnsafeSql, Unreachable) as error:
                report("metrics", name, location, str(error))
    if valid:
        _check_cycles(project, report)


def _check_cycles(project: Project, report: Any) -> None:
    done: set[str] = set()

    def visit(name: str, chain: list[str]) -> bool:
        if name in chain:
            cycle = " -> ".join([*chain[chain.index(name) :], name])
            report("metrics", name, ("expression",), f"circular definition: {cycle}")
            return False
        if name in done:
            return True
        if not all(visit(used, [*chain, name]) for used in project.inputs(name)):
            return False
        done.add(name)
        return True

    for name in sorted(project.metrics):
        if not visit(name, []):
            return


def _check_questions(project: Project, report: Any) -> None:
    for key, question in project.questions.items():
        unknown = [m for m in question.metrics if m not in project.metrics]
        for metric in unknown:
            report("questions", key, ("metrics",), f"unknown metric '{metric}'")
        if unknown:
            continue
        for i, having in enumerate(question.having):
            if having.metric not in question.metrics:
                report("questions", key, ("having", i), "having must use a metric in the question")
        dimensions: list[tuple[tuple[str, int], str]] = [
            (("dimensions", i), d) for i, d in enumerate(question.dimensions)
        ]
        for i, item in enumerate(question.filters):
            dimensions.append((("filters", i), item.dimension))
        for path, dimension in dimensions:
            if path[0] == "filters" and dimension in TIME_GRAINS:
                report("questions", key, path, "use time_range to filter by time")
                continue
            for metric in question.metrics:
                try:
                    project.check_dimension(metric, dimension)
                except Unreachable as error:
                    report("questions", key, path, str(error))
