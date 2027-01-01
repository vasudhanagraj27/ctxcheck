"""A validated project, and how its metrics depend on each other and reach dimensions."""

from dataclasses import dataclass, field

from ctxcheck.model.sqlcheck import column_refs, parse_derived
from ctxcheck.model.types import TIME_GRAINS, Join, Metric, Question, Table


class Unreachable(ValueError):
    pass


@dataclass(frozen=True)
class Project:
    tables: dict[str, Table]
    metrics: dict[str, Metric]
    questions: dict[str, Question]
    # Filled only by lenient loading: what cannot work in this version, and why.
    broken_metrics: dict[str, tuple[Metric, str]] = field(default_factory=dict)
    broken_questions: dict[str, tuple[Question, str]] = field(default_factory=dict)

    def inputs(self, metric: str) -> list[str]:
        """Metrics a derived metric reads directly."""
        expression = self.metrics[metric].expression
        if expression is None:
            return []
        return sorted({name for _, name in column_refs(parse_derived(expression))})

    def base_metrics(self, metric: str) -> list[str]:
        """The aggregate metrics underneath a metric. Assumes there are no cycles."""
        if self.metrics[metric].type == "aggregate":
            return [metric]
        return sorted({b for i in self.inputs(metric) for b in self.base_metrics(i)})

    def join_paths(self, start: str) -> dict[str, list[list[tuple[str, Join]]]]:
        """Shortest to-one paths from a table. To-many joins would double count, so are skipped."""
        paths: dict[str, list[list[tuple[str, Join]]]] = {start: [[]]}
        frontier = [start]
        while frontier:
            found: dict[str, list[list[tuple[str, Join]]]] = {}
            for source in frontier:
                for join in self.tables[source].joins:
                    if join.relationship == "one_to_many" or join.to in paths:
                        continue
                    found.setdefault(join.to, []).extend(
                        [*p, (source, join)] for p in paths[source]
                    )
            paths.update(found)
            frontier = sorted(found)
        return paths

    def resolve_table(self, start: str, target: str) -> list[tuple[str, Join]]:
        paths = self.join_paths(start).get(target)
        if not paths:
            raise Unreachable(f"table '{target}' cannot be reached from '{start}'")
        if len(paths) > 1:
            raise Unreachable(f"join from '{start}' to '{target}' is ambiguous")
        return paths[0]

    def resolve_dimension(self, start: str, name: str) -> tuple[str, str]:
        """(table, column) for a dimension, taking the fewest joins from the metric's table."""
        candidates = [
            (len(paths[0]), table, dimension.column, len(paths))
            for table, paths in self.join_paths(start).items()
            for dimension in self.tables[table].dimensions
            if dimension.name == name
        ]
        if not candidates:
            raise Unreachable(f"dimension '{name}' cannot be reached from '{start}'")
        nearest = min(c[0] for c in candidates)
        best = [c for c in candidates if c[0] == nearest]
        if len(best) > 1 or best[0][3] > 1:
            raise Unreachable(f"dimension '{name}' is ambiguous from '{start}'")
        return best[0][1], best[0][2]

    def check_dimension(self, metric: str, name: str) -> None:
        if name in TIME_GRAINS:
            return  # every aggregate metric has its own time dimension
        for base in self.base_metrics(metric):
            table = self.metrics[base].table
            assert table is not None
            try:
                self.resolve_dimension(table, name)
            except Unreachable as error:
                raise Unreachable(f"metric '{metric}' (via '{base}'): {error}") from error
