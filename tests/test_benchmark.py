"""The published benchmark numbers must come out of a fresh run."""

import json
import os

import psycopg
from run import HERE, run_all, stable


def test_published_results_are_reproduced(connection: psycopg.Connection) -> None:
    results = run_all(os.environ["CTXCHECK_DATABASE_URL"])
    assert stable(results) == json.loads((HERE / "results.json").read_text())
