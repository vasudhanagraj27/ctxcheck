"""What changed between two versions, and which metrics and questions it can reach.

"Affected" means the answer could change. Whether it does is decided by running both.
"""

from dataclasses import dataclass
from datetime import date

from sqlglot import exp

from ctxcheck.engine.native import NativeEngine
from ctxcheck.model.project import Project
from ctxcheck.model.sqlcheck import parse_derived
from ctxcheck.model.types import Metric, Question, TimeRange

METADATA = ("label", "description", "owner", "tier")


@dataclass(frozen=True)
class Change:
    kind: str  # added, removed, renamed, logic or metadata
    name: str
    fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class Diff:
    metrics: tuple[Change, ...]
    affected: dict[str, tuple[str, ...]]  # metric -> path from the change that reaches it
    selected: tuple[str, ...]  # saved questions to run
    added_questions: tuple[str, ...]
    removed_questions: tuple[str, ...]
    edited_questions: tuple[str, ...]
    broken_metrics: dict[str, str]
    broken_questions: dict[str, str]
    gaps: tuple[str, ...]  # affected metrics with no saved question


def _probe(metric: str, dimensions: tuple[str, ...] = ()) -> Question:
    return Question(
        id="probe",
        text="probe",
        owner="probe",
        tier=3,
        metrics=(metric,),
        dimensions=dimensions,
        time_range=TimeRange(start=date(2000, 1, 1), end=date(2001, 1, 1)),
    )


def _logic(project: Project, name: str, renames: dict[str, str]) -> tuple[str, ...]:
    """Everything about one metric's own definition that can change an answer.

    For an aggregate this is its compiled SQL, which also captures the tables and joins it uses
    and ignores formatting.
    """
    metric = project.metrics[name]
    if metric.expression is None:
        return (metric.unit, NativeEngine(project).compile(_probe(name)).sql)
    tree = parse_derived(metric.expression)
    for column in tree.find_all(exp.Column):
        column.this.set("this", renames.get(column.name, column.name))
    return (metric.unit, tree.sql())


def _changed_fields(old: Metric, new: Metric) -> tuple[str, ...]:
    return tuple(
        f
        for f in type(old).model_fields
        if f not in ("name", "renamed_from") and getattr(old, f) != getattr(new, f)
    )


def _metric_changes(base: Project, head: Project) -> list[Change]:
    old = base.metrics
    new = {**head.metrics, **{n: m for n, (m, _) in head.broken_metrics.items()}}
    # A rename only counts when the new metric says so.
    renames = {
        m.renamed_from: name
        for name, m in new.items()
        if m.renamed_from in old and m.renamed_from not in new and name not in old
    }
    changes = [Change("renamed", new_name, (old_name,)) for old_name, new_name in renames.items()]
    changes += [Change("added", n) for n in new if n not in old and n not in renames.values()]
    changes += [Change("removed", n) for n in old if n not in new and n not in renames]
    pairs = [(n, n) for n in old if n in new] + list(renames.items())
    for old_name, new_name in pairs:
        fields = _changed_fields(old[old_name], new[new_name])
        working = new_name in head.metrics
        logic = not working or _logic(base, old_name, renames) != _logic(head, new_name, {})
        if logic:
            changes.append(Change("logic", new_name, fields))
        elif set(fields) & set(METADATA):
            changes.append(Change("metadata", new_name, fields))
    return sorted(changes, key=lambda c: (c.name, c.kind))


def _paths(base: Project, head: Project, changed: list[str]) -> dict[str, tuple[str, ...]]:
    """Shortest path from a changed metric to everything built on it, in either version."""
    dependents: dict[str, set[str]] = {}
    for project in (base, head):
        for name in project.metrics:
            for used in project.inputs(name):
                dependents.setdefault(used, set()).add(name)
    paths: dict[str, tuple[str, ...]] = {name: (name,) for name in sorted(changed)}
    queue = sorted(changed)
    for name in queue:
        for dependent in sorted(dependents.get(name, ())):
            if dependent not in paths:
                paths[dependent] = (*paths[name], dependent)
                queue.append(dependent)
    return paths


def compare(base: Project, head: Project) -> Diff:
    """`base` must be loaded strictly and `head` leniently."""
    changes = _metric_changes(base, head)
    changed = [c.name for c in changes if c.kind in ("logic", "removed", "renamed")]
    changed += [c.fields[0] for c in changes if c.kind == "renamed"]
    affected = _paths(base, head, changed)

    head_questions = {**head.questions, **{k: q for k, (q, _) in head.broken_questions.items()}}
    before, after = NativeEngine(base), NativeEngine(head)
    selected: set[str] = set()
    for key, question in base.questions.items():
        # The base wording is run on both sides, so editing a question cannot hide a change.
        runnable = all(m in head.metrics for m in question.metrics)
        if runnable:
            try:
                for metric in question.metrics:
                    for dimension in question.dimensions:
                        head.check_dimension(metric, dimension)
                    for item in question.filters:
                        head.check_dimension(metric, item.dimension)
                # Also catches dimension and join changes that no metric total shows.
                if before.compile(question).sql != after.compile(question).sql:
                    selected.add(key)
            except ValueError:
                runnable = False
        if not runnable or set(question.metrics) & set(affected):
            selected.add(key)
    selected |= {
        k
        for k, q in head.questions.items()
        if k not in base.questions and set(q.metrics) & set(affected)
    }

    covered = {m for q in (*base.questions.values(), *head_questions.values()) for m in q.metrics}
    return Diff(
        metrics=tuple(changes),
        affected=affected,
        selected=tuple(sorted(selected)),
        added_questions=tuple(sorted(set(head_questions) - set(base.questions))),
        removed_questions=tuple(sorted(set(base.questions) - set(head_questions))),
        edited_questions=tuple(
            sorted(
                k
                for k in set(base.questions) & set(head_questions)
                if base.questions[k] != head_questions[k]
            )
        ),
        broken_metrics={n: why for n, (_, why) in sorted(head.broken_metrics.items())},
        broken_questions={k: why for k, (_, why) in sorted(head.broken_questions.items())},
        gaps=tuple(sorted(set(affected) - covered)),
    )
