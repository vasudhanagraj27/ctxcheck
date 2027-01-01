"""Generate the synthetic example store. Same seed and size give identical files.

Only Random.random() is used, because Python guarantees its sequence across versions.
Money is held in integer cents so no rounding depends on floating point.
"""

import argparse
import csv
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from random import Random

DEFAULT_SEED = 20260101
START = datetime(2025, 1, 1, tzinfo=UTC)
END = datetime(2026, 10, 1, tzinfo=UTC)  # exclusive
SIZES = {"demo": 10_000, "large": 100_000}

# "organic" sells without any ad spend; "podcast" spends without any sales.
# The spend levels are chosen for the demo: last quarter's blended return on ad spend sits just
# above 3.0, so a change that lowers revenue by a few percent takes it below.
SALES_CHANNELS = ("paid_search", "paid_social", "email", "affiliate", "organic")
SPEND_CENTS_PER_ORDER = {
    "paid_search": 12000,
    "paid_social": 10100,
    "email": 1400,
    "affiliate": 4100,
    "podcast": 2300,
}
CATEGORIES = ("apparel", "footwear", "accessories", "home")

Row = tuple[str, ...]


@dataclass(frozen=True)
class Table:
    columns: Row
    rows: list[Row]


def _below(rng: Random, n: int) -> int:
    return int(rng.random() * n)


def _money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _boundary_moments() -> list[datetime]:
    """One second before and exactly at midnight UTC on each quarter start."""
    starts = [datetime(y, m, 1, tzinfo=UTC) for y in (2025, 2026) for m in (1, 4, 7, 10)]
    moments = [s + offset for s in starts for offset in (timedelta(seconds=-1), timedelta())]
    return [m for m in moments if START <= m < END]


def generate(order_count: int, seed: int = DEFAULT_SEED) -> dict[str, Table]:
    boundaries = _boundary_moments()
    if order_count < len(boundaries):
        raise ValueError(f"order_count must be at least {len(boundaries)}")
    rng = Random(seed)
    customer_count = max(order_count * 3 // 10, 1)

    products: list[tuple[int, int, int]] = []  # id, price cents, cost cents
    product_rows: list[Row] = []
    for product_id in range(1, 101):
        price = 800 + _below(rng, 14_000)
        cost = price * (30 + _below(rng, 30)) // 100
        products.append((product_id, price, cost))
        category = CATEGORIES[_below(rng, len(CATEGORIES))]
        product_rows.append(
            (str(product_id), f"Product {product_id:03d}", category, _money(price), _money(cost))
        )

    span = int((END - START).total_seconds())
    moments = boundaries + [
        START + timedelta(seconds=_below(rng, span)) for _ in range(order_count - len(boundaries))
    ]
    moments.sort()

    order_rows: list[Row] = []
    item_rows: list[Row] = []
    refund_rows: list[Row] = []
    first_order: dict[int, tuple[datetime, str]] = {}
    for order_id, ordered_at in enumerate(moments, start=1):
        # Squaring skews toward low ids, giving a group of repeat buyers.
        customer_id = 1 + int(rng.random() ** 2 * customer_count)
        channel = SALES_CHANNELS[_below(rng, len(SALES_CHANNELS))]
        status = "cancelled" if rng.random() < 0.05 else "completed"
        order_rows.append((str(order_id), str(customer_id), _stamp(ordered_at), status, channel))
        if status == "completed":
            first_order.setdefault(customer_id, (ordered_at, channel))

        for _ in range(1 + int(rng.random() ** 2 * 4)):
            item_id = len(item_rows) + 1
            product_id, price, cost = products[_below(rng, len(products))]
            quantity = 1 + int(rng.random() ** 3 * 3)
            gross = price * quantity
            discount = gross * (5 + _below(rng, 21)) // 100 if rng.random() < 0.25 else 0
            item_rows.append(
                (
                    str(item_id),
                    str(order_id),
                    str(product_id),
                    str(quantity),
                    _money(price),
                    _money(cost),
                    _money(discount),
                )
            )
            if status == "completed" and rng.random() < 0.06:
                net = gross - discount
                partial = rng.random() < 0.5
                amount = net * (20 + _below(rng, 60)) // 100 if partial else net
                refunded_at = ordered_at + timedelta(days=1 + _below(rng, 60))
                refund_rows.append(
                    (str(len(refund_rows) + 1), str(item_id), _stamp(refunded_at), _money(amount))
                )

    customer_rows: list[Row] = []
    for customer_id in range(1, customer_count + 1):
        first = first_order.get(customer_id)
        stamp, channel = (_stamp(first[0]), first[1]) if first else ("", "")
        customer_rows.append((str(customer_id), stamp, channel))

    days = (END - START).days
    spend_rows: list[Row] = []
    for offset in range(days):
        spend_date: date = (START + timedelta(days=offset)).date()
        for channel, per_order in SPEND_CENTS_PER_ORDER.items():
            typical = per_order * order_count // (days * len(SALES_CHANNELS))
            amount = typical * (50 + _below(rng, 101)) // 100
            spend_rows.append(
                (str(len(spend_rows) + 1), spend_date.isoformat(), channel, _money(amount))
            )

    return {
        "customers": Table(
            ("customer_id", "first_ordered_at", "acquisition_channel"), customer_rows
        ),
        "products": Table(
            ("product_id", "name", "category", "unit_price", "unit_cost"), product_rows
        ),
        "orders": Table(("order_id", "customer_id", "ordered_at", "status", "channel"), order_rows),
        "order_items": Table(
            (
                "order_item_id",
                "order_id",
                "product_id",
                "quantity",
                "unit_price",
                "unit_cost",
                "discount",
            ),
            item_rows,
        ),
        "refunds": Table(("refund_id", "order_item_id", "refunded_at", "amount"), refund_rows),
        "ad_spend": Table(("ad_spend_id", "spend_date", "channel", "amount"), spend_rows),
    }


def write_csv(tables: dict[str, Table], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        with (directory / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(table.columns)
            writer.writerows(table.rows)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", choices=SIZES, default="demo")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    write_csv(generate(SIZES[args.size], args.seed), args.out)


if __name__ == "__main__":
    main()
