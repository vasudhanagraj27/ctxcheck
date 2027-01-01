"""Run the selected questions on both versions and compare."""

from dataclasses import dataclass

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
    keys = set(diff.selected)
    if everything:
        keys |= set(base.questions) | set(head_questions)

    queries: list[CompiledQuery] = []
    planned: list[tuple[Question, CompiledQuery | None, CompiledQuery | str]] = []
    for key in sorted(keys):
        # The base wording is used on both sides, so an edited question cannot hide a change.
        question = base.questions.get(key) or head_questions[key]
        old = _compile(base, question) if key in base.questions else None
        assert not isinstance(old, str), old  # the base version was loaded strictly
        new = _compile(head, question)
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
                question.tolerance or default_tolerance or Tolerance(),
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
