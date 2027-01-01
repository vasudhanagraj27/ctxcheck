"""The live example may change through pull requests; it only has to stay valid."""

from pathlib import Path

from ctxcheck.model.config import load_policy
from ctxcheck.model.loader import load_project
from ctxcheck.policy.decisions import validate_decisions

LIVE = Path(__file__).parents[1] / "examples" / "store"


def test_live_example_store_is_valid() -> None:
    validate_decisions(load_policy(LIVE), load_project(LIVE))
