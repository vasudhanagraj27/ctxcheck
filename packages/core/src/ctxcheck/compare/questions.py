"""Run the selected questions on both versions and compare."""

from dataclasses import dataclass
from decimal import Decimal

from ctxcheck.compare.answers import AnswerDiff, compare_answers
from ctxcheck.engine.base import CompiledQuery
from ctxcheck.engine.native import NativeEngine
from ctxcheck.graph.diff import Diff
from ctxcheck.model.project import Project
from ctxcheck.model.types import Question, Tolerance
from ctxcheck.runner.run import Connect, Limits, Outcome, connect_to, run


@dataclass(frozen=True)
class QuestionResult:
    question: Question
    base_sql: str | None
    head_sql: str | None  # None when the question cannot be built on the new version
    base: Outcome | None  # None for a question that only exists in the new version
    head: Outcome
    answers: AnswerDiff | None  # None unless both sides completed


@dataclass(frozen=True)
class Results:
    questions: tuple[QuestionResult, ...]
    snapshot_time: str | None
    query_count: int


def _compile(project: Project, question: Question) -> CompiledQuery | str:
    for metric in question.metrics:
        if metric not in project.metrics:
            why = project.broken_metrics.get(metric)
            return f"metric '{metric}': {why[1] if why else 'no longer exists'}"
    try:
        for metric in question.metrics:
            for name in (*question.dimensions, *(f.dimension for f in question.filters)):
                project.check_dimension(metric, name)
        return NativeEngine(project).compile(question)
    except ValueError as error:
        return str(error)


def _renamed(question: Question, renames: dict[str, str]) -> Question:
    """The same question in the new version's metric names."""
    return question.model_copy(
        update={
            "metrics": tuple(renames.get(m, m) for m in question.metrics),
            "having": tuple(
                h.model_copy(update={"metric": renames.get(h.metric, h.metric)})
                for h in question.having
            ),
        }
    )


def _tolerance(base: Question, head: Question | None, default: Tolerance | None) -> Tolerance:
    """The stricter of the two versions, so a change cannot loosen its own check."""
    sides = [q.tolerance or default or Tolerance() for q in (base, head) if q is not None]
    return Tolerance(
        relative=min(t.relative or Decimal(0) for t in sides),
        absolute=min(t.absolute or Decimal(0) for t in sides),
    )


def check_answers(
    base: Project,
    head: Project,
    diff: Diff,
    url: str,
    limits: Limits,
    everything: bool = False,
    default_tolerance: Tolerance | None = None,
    connect: Connect = connect_to,
) -> Results:
    head_questions = {**head.questions, **{k: q for k, (q, _) in head.broken_questions.items()}}
    renames = {c.fields[0]: c.name for c in diff.metrics if c.kind == "renamed"}
    keys = set(diff.selected)
    if everything:
        keys |= set(base.questions) | set(head_questions)

    queries: list[CompiledQuery] = []
    planned: list[tuple[Question, CompiledQuery | None, CompiledQuery | str]] = []
    for key in sorted(keys):
        # The base wording is used on both sides, so an edited question cannot hide a change.
        question = base.questions.get(key) or head_questions[key]
        old: CompiledQuery | str | None = _compile(base, question)
        if isinstance(old, str):
            assert key not in base.questions, old  # the base version was loaded strictly
            old = None  # a new question about something the base version does not have
        new = _compile(head, _renamed(question, renames))
        planned.append((question, old, new))
        queries += [q for q in (old, new) if isinstance(q, CompiledQuery)]

    done = run(url, queries, limits, connect)
    outcomes = iter(done.outcomes)
    new_unit = frozenset(
        name
        for name, metric in head.metrics.items()
        if name in base.metrics and base.metrics[name].unit != metric.unit
    )

    results = []
    for question, old, new in planned:
        before = next(outcomes) if old else None
        after = next(outcomes) if isinstance(new, CompiledQuery) else Outcome("error", message=new)
        answers = None
        if before and before.status == "ok" and after.status == "ok":
            answers = compare_answers(
                before.rows,
                after.rows,
                len(question.dimensions),
                question.metrics,
                _tolerance(question, head_questions.get(question.id), default_tolerance),
                new_unit,
            )
        results.append(
            QuestionResult(
                question,
                old.sql if old else None,
                new.sql if isinstance(new, CompiledQuery) else None,
                before,
                after,
                answers,
            )
        )
    stamp = done.snapshot_time.isoformat() if done.snapshot_time else None
    return Results(tuple(results), stamp, done.query_count)
