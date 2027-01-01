"""The policy and the author's declared intent."""

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ctxcheck.model import yamlsource
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.types import Name, Strict, Tolerance

POLICY_FILE = "ctxcheck.yml"
INTENT_FILE = "ctxcheck-intent.yml"


class LimitSettings(Strict):
    statement_seconds: float = Field(default=30, gt=0, le=600)
    total_seconds: float = Field(default=300, gt=0, le=3600)
    row_limit: int = Field(default=10_000, ge=1, le=1_000_000)


class ReportSettings(Strict):
    max_rows: int = Field(default=20, ge=0, le=1000)
    hide_dimensions: tuple[Name, ...] = ()


class Decision(Strict):
    """A fixed business rule over one number from a saved question."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")
    text: str
    question: str
    metric: Name
    op: Literal[">", ">=", "<", "<="]
    threshold: Decimal
    then: str
    otherwise: str


class Policy(Strict):
    version: Literal[1] = 1
    limits: LimitSettings = LimitSettings()
    default_tolerance: Tolerance = Tolerance()
    report: ReportSettings = ReportSettings()
    decisions: tuple[Decision, ...] = ()


class ExpectedChange(Strict):
    metric: Name


class Intent(Strict):
    version: Literal[1] = 1
    reason: str = Field(min_length=1)
    expected_changes: tuple[ExpectedChange, ...] = ()
    expected_question_removals: tuple[str, ...] = ()
    expected_question_changes: tuple[str, ...] = ()


def _load[Document: BaseModel](root: Path, name: str, kind: type[Document]) -> Document | None:
    path = root / name
    if not path.exists() and not path.is_symlink():
        return None
    source = yamlsource.read(path, root)
    try:
        return kind.model_validate(source.data)
    except ValidationError as error:
        problems = [
            source.problem(e["loc"], f"{'.'.join(map(str, e['loc'])) or 'file'}: {e['msg']}")
            for e in error.errors()
        ]
        raise DefinitionError(problems) from error


def load_policy(root: Path) -> Policy:
    return _load(root, POLICY_FILE, Policy) or Policy()


def load_intent(root: Path) -> Intent | None:
    return _load(root, INTENT_FILE, Intent)
