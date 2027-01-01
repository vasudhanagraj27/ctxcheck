"""Match rows by their dimension values and report what differs. Numbers are Decimal."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ctxcheck.model.types import Tolerance

Row = tuple[Any, ...]


@dataclass(frozen=True)
class ValueChange:
    group: Row
    metric: str
    old: Any
    new: Any
    difference: Decimal | None  # None when either side has no number
    relative: Decimal | None  # None when the old value is zero


@dataclass(frozen=True)
class AnswerDiff:
    changed: tuple[ValueChange, ...]
    added: tuple[Row, ...]  # whole rows only in the new answer
    removed: tuple[Row, ...]


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    return Decimal(str(value))


def _within(old: Decimal, new: Decimal, tolerance: Tolerance) -> bool:
    difference = abs(new - old)
    if difference == 0:
        return True
    if tolerance.absolute is not None and difference <= tolerance.absolute:
        return True
    # A share of zero is meaningless, so only the absolute limit applies there.
    return (
        tolerance.relative is not None and old != 0 and difference <= tolerance.relative * abs(old)
    )


def compare_answers(
    old: Sequence[Row],
    new: Sequence[Row],
    dimension_count: int,
    metrics: Sequence[str],
    tolerance: Tolerance,
    new_unit: frozenset[str] = frozenset(),
) -> AnswerDiff:
    """`new_unit` names metrics whose unit changed, so equal numbers are not equal values."""
    before = {row[:dimension_count]: row[dimension_count:] for row in old}
    after = {row[:dimension_count]: row[dimension_count:] for row in new}
    changed = []
    for group in sorted(set(before) & set(after), key=repr):
        for metric, a, b in zip(metrics, before[group], after[group], strict=True):
            if a is None and b is None:
                continue
            x, y = _number(a), _number(b)
            if metric not in new_unit:
                if x is not None and y is not None:
                    if _within(x, y, tolerance):
                        continue
                elif a == b:
                    continue
            difference = y - x if x is not None and y is not None else None
            relative = difference / abs(x) if difference is not None and x else None
            changed.append(ValueChange(group, metric, a, b, difference, relative))
    return AnswerDiff(
        tuple(changed),
        tuple(group + after[group] for group in sorted(set(after) - set(before), key=repr)),
        tuple(group + before[group] for group in sorted(set(before) - set(after), key=repr)),
    )
