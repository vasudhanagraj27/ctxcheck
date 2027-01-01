"""Matching and tolerance rules."""

from decimal import Decimal

from ctxcheck.compare.answers import compare_answers
from ctxcheck.model.types import Tolerance
from hypothesis import given
from hypothesis import strategies as st

EXACT = Tolerance()
numbers = st.none() | st.decimals(min_value=-(10**9), max_value=10**9, places=4)
tables = st.dictionaries(st.text(max_size=5), numbers, max_size=20).map(lambda d: list(d.items()))


@given(rows=tables)
def test_an_answer_compared_with_itself_has_no_differences(rows: list[tuple[str, Decimal]]) -> None:
    result = compare_answers(rows, rows, 1, ["m"], EXACT)
    assert (result.changed, result.added, result.removed) == ((), (), ())


@given(old=tables, new=tables, data=st.data())
def test_row_order_never_matters(
    old: list[tuple[str, Decimal]], new: list[tuple[str, Decimal]], data: st.DataObject
) -> None:
    expected = compare_answers(old, new, 1, ["m"], EXACT)
    shuffled = data.draw(st.permutations(old)), data.draw(st.permutations(new))
    assert compare_answers(*shuffled, 1, ["m"], EXACT) == expected


def changes(old: object, new: object, tolerance: Tolerance = EXACT) -> int:
    return len(compare_answers([(old,)], [(new,)], 0, ["m"], tolerance).changed)


def test_exactly_at_the_limit_is_within_tolerance() -> None:
    relative = Tolerance(relative=Decimal("0.001"))
    assert changes(Decimal(1000), Decimal(1001), relative) == 0
    assert changes(Decimal(1000), Decimal("1001.01"), relative) == 1
    absolute = Tolerance(absolute=Decimal(5))
    assert changes(Decimal(10), Decimal(15), absolute) == 0
    assert changes(Decimal(10), Decimal("15.01"), absolute) == 1


def test_null_and_zero_are_different() -> None:
    assert changes(None, 0) == 1
    assert changes(0, None, Tolerance(absolute=Decimal(100))) == 1
    assert changes(None, None) == 0


def test_change_from_zero_has_no_percentage() -> None:
    result = compare_answers([(0,)], [(5,)], 0, ["m"], Tolerance(relative=Decimal(10)))
    (change,) = result.changed
    assert (change.difference, change.relative) == (Decimal(5), None)


def test_same_number_in_a_new_unit_is_a_change() -> None:
    result = compare_answers([(5,)], [(5,)], 0, ["m"], EXACT, frozenset(["m"]))
    assert len(result.changed) == 1


def test_rows_added_and_removed() -> None:
    result = compare_answers([("a", 1), ("b", 2)], [("b", 2), ("c", 3)], 1, ["m"], EXACT)
    assert (result.removed, result.added) == ((("a", 1),), (("c", 3),))
