import datetime as dt
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Names end up in SQL, so they are restricted as well as quoted.
Name = Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
Tier = Annotated[int, Field(ge=1, le=3)]

TIME_GRAINS = ("day", "week", "month", "quarter", "year")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Dimension(Strict):
    name: Name
    column: Name


class Join(Strict):
    to: Name
    column: Name
    relationship: Literal["many_to_one", "one_to_one", "one_to_many"]


class Table(Strict):
    name: Name
    primary_key: Name
    columns: tuple[Name, ...]
    dimensions: tuple[Dimension, ...] = ()
    joins: tuple[Join, ...] = ()


class Metric(Strict):
    name: Name
    label: str
    description: str
    owner: str
    tier: Tier
    unit: str
    type: Literal["aggregate", "derived"]
    table: Name | None = None
    aggregation: Literal["sum", "count", "count_distinct", "min", "max", "avg"] | None = None
    sql: str | None = None
    time_dimension: str | None = None
    filters: tuple[str, ...] = ()
    expression: str | None = None
    renamed_from: Name | None = None

    @model_validator(mode="after")
    def fields_match_type(self) -> "Metric":
        aggregate = ("table", "aggregation", "sql", "time_dimension")
        if self.type == "aggregate":
            missing = [f for f in aggregate if getattr(self, f) is None]
            if missing:
                raise ValueError(f"aggregate metric is missing: {', '.join(missing)}")
            if self.expression is not None:
                raise ValueError("aggregate metric cannot have an expression")
        else:
            if self.expression is None:
                raise ValueError("derived metric is missing: expression")
            extra = [f for f in (*aggregate, "filters") if getattr(self, f) not in (None, ())]
            if extra:
                raise ValueError(f"derived metric cannot have: {', '.join(extra)}")
        return self


class TimeRange(Strict):
    start: dt.date
    end: dt.date  # exclusive

    @model_validator(mode="after")
    def in_order(self) -> "TimeRange":
        if self.start >= self.end:
            raise ValueError("time_range start must be before end")
        return self


class Filter(Strict):
    dimension: Name
    op: Literal["=", "!=", "in", "not_in"]
    value: str | tuple[str, ...]

    @model_validator(mode="after")
    def value_matches_op(self) -> "Filter":
        if (self.op in ("in", "not_in")) != isinstance(self.value, tuple):
            raise ValueError("'in' and 'not_in' take a list; '=' and '!=' take one value")
        return self


class Having(Strict):
    metric: Name
    op: Literal["=", ">", ">=", "<", "<="]
    value: Decimal


class Tolerance(Strict):
    relative: Decimal | None = Field(default=None, ge=0)
    absolute: Decimal | None = Field(default=None, ge=0)


class Question(Strict):
    id: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")]
    text: str
    metrics: Annotated[tuple[Name, ...], Field(min_length=1)]
    dimensions: tuple[Name, ...] = ()
    time_range: TimeRange
    filters: tuple[Filter, ...] = ()
    having: tuple[Having, ...] = ()
    owner: str
    tier: Tier
    tolerance: Tolerance | None = None


class MetricFile(Strict):
    version: Literal[1]
    metrics: tuple[Metric, ...]


class TableFile(Strict):
    version: Literal[1]
    tables: tuple[Table, ...]


class QuestionFile(Strict):
    version: Literal[1]
    questions: tuple[Question, ...]
