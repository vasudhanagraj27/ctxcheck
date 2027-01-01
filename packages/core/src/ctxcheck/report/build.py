"""One versioned JSON document is the source for every output."""

from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from ctxcheck.compare.questions import QuestionResult
from ctxcheck.model.config import ReportSettings
from ctxcheck.policy.verdict import Finding

FORMAT_VERSION = 1
HIDDEN = "(hidden)"


def _value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _rows(
    rows: Iterable[tuple[Any, ...]], dimensions: Sequence[str], settings: ReportSettings
) -> list[list[str | None]]:
    shown = []
    for row in list(rows)[: settings.max_rows]:
        cells = [_value(v) for v in row]
        for i, name in enumerate(dimensions):
            if name in settings.hide_dimensions:
                cells[i] = HIDDEN
        shown.append(cells)
    return shown


def finding_entry(finding: Finding) -> dict[str, Any]:
    return {
        "verdict": finding.verdict.name,
        "kind": finding.kind,
        "message": finding.message,
        "tier": finding.tier,
        "question": finding.question,
        "metric": finding.metric,
        "path": list(finding.path),
        "owner": finding.owner,
    }


def question_entry(result: QuestionResult, settings: ReportSettings) -> dict[str, Any] | None:
    """Detail for a question whose answer differs, or None."""
    answers = result.answers
    if answers is None or not (answers.changed or answers.added or answers.removed):
        return None
    question = result.question
    dimensions = question.dimensions
    changed = [(*c.group, c.metric, c.old, c.new, c.difference) for c in answers.changed]
    return {
        "id": question.id,
        "text": question.text,
        "owner": question.owner,
        "dimensions": list(dimensions),
        "metrics": list(question.metrics),
        "changed_total": len(answers.changed),
        "changed": _rows(changed, dimensions, settings),
        "added_total": len(answers.added),
        "added": _rows(answers.added, dimensions, settings),
        "removed_total": len(answers.removed),
        "removed": _rows(answers.removed, dimensions, settings),
        "base_sql": result.base_sql,
        "head_sql": result.head_sql,
    }
