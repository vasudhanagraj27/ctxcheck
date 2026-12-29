import hashlib
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from generate import DEFAULT_SEED, END, START, Table, generate, write_csv
from hypothesis import given, settings
from hypothesis import strategies as st

ORDERS = 2_000


@pytest.fixture(scope="module")
def store() -> dict[str, Table]:
    return generate(ORDERS)


def records(table: Table) -> list[dict[str, str]]:
    return [dict(zip(table.columns, row, strict=True)) for row in table.rows]


def digests(directory: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.glob("*.csv")}


def test_same_seed_gives_identical_files(tmp_path: Path) -> None:
    write_csv(generate(ORDERS), tmp_path / "a")
    write_csv(generate(ORDERS), tmp_path / "b")
    assert len(digests(tmp_path / "a")) == 6
    assert digests(tmp_path / "a") == digests(tmp_path / "b")


def test_different_seed_gives_different_data() -> None:
    assert generate(100, DEFAULT_SEED) != generate(100, DEFAULT_SEED + 1)


def test_refunds_are_partial_full_and_sometimes_in_a_later_month(
    store: dict[str, Table],
) -> None:
    items = {r["order_item_id"]: r for r in records(store["order_items"])}
    orders = {r["order_id"]: r for r in records(store["orders"])}
    partial = full = later_month = 0
    for refund in records(store["refunds"]):
        item = items[refund["order_item_id"]]
        order = orders[item["order_id"]]
        net = Decimal(item["unit_price"]) * int(item["quantity"]) - Decimal(item["discount"])
        amount = Decimal(refund["amount"])
        assert 0 < amount <= net
        assert order["status"] == "completed"
        partial += amount < net
        full += amount == net
        later_month += refund["refunded_at"][:7] > order["ordered_at"][:7]
    assert partial and full and later_month


def test_awkward_cases_are_present(store: dict[str, Table]) -> None:
    orders = records(store["orders"])
    assert any(o["status"] == "cancelled" for o in orders)
    items_per_order: dict[str, int] = {}
    for item in records(store["order_items"]):
        items_per_order[item["order_id"]] = items_per_order.get(item["order_id"], 0) + 1
    assert max(items_per_order.values()) > 1

    selling = {o["channel"] for o in orders}
    spending = {s["channel"] for s in records(store["ad_spend"])}
    assert "podcast" in spending - selling
    assert "organic" in selling - spending

    stamps = {o["ordered_at"] for o in orders}
    assert {"2026-06-30T23:59:59Z", "2026-07-01T00:00:00Z"} <= stamps
    assert all(START <= datetime.fromisoformat(s) < END for s in stamps)


@settings(max_examples=20, deadline=None)
@given(seed=st.integers(min_value=0, max_value=2**32), count=st.integers(20, 200))
def test_first_order_matches_earliest_completed_order(seed: int, count: int) -> None:
    store = generate(count, seed)
    earliest: dict[str, str] = {}
    for order in records(store["orders"]):
        if order["status"] == "completed":
            key = order["customer_id"]
            earliest[key] = min(order["ordered_at"], earliest.get(key, order["ordered_at"]))
    for customer in records(store["customers"]):
        assert customer["first_ordered_at"] == earliest.get(customer["customer_id"], "")
