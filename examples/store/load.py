"""Create the example tables in PostgreSQL and load a directory of CSV files.

Reads the address from CTXCHECK_DATABASE_URL. Drops and recreates the six tables.
"""

import argparse
import os
from collections.abc import Sequence
from pathlib import Path

import psycopg
from psycopg import sql

SCHEMA = Path(__file__).with_name("schema.sql")
# Parents before children, so foreign keys hold.
TABLES = ("customers", "products", "orders", "order_items", "refunds", "ad_spend")


def load(connection: psycopg.Connection, directory: Path) -> None:
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(SCHEMA.read_bytes())
        for table in TABLES:
            path = directory / f"{table}.csv"
            with path.open("rb") as handle:
                columns = handle.readline().decode("utf-8").strip().split(",")
                statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv)").format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(sql.Identifier(c) for c in columns),
                )
                with cursor.copy(statement) as copy:
                    while chunk := handle.read(65536):
                        copy.write(chunk)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    with psycopg.connect(os.environ["CTXCHECK_DATABASE_URL"]) as connection:
        load(connection, args.directory)


if __name__ == "__main__":
    main()
