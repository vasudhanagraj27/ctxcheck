from dataclasses import dataclass
from typing import Protocol

from ctxcheck.model.types import Question


@dataclass(frozen=True)
class CompiledQuery:
    """SQL with named parameters. Rows hold the dimension values, then the metric values."""

    sql: str
    params: dict[str, object]
    dimensions: tuple[str, ...]
    metrics: tuple[str, ...]


class SemanticEngine(Protocol):
    def compile(self, question: Question) -> CompiledQuery: ...
