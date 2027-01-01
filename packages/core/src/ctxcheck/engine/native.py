"""SQL for the project's own YAML definitions.

Each aggregate metric is totalled on its own, at the requested grain, before the results are
joined. Joining rows first would count an order once per item or refund.
"""

from sqlglot import exp

from ctxcheck.engine.base import CompiledQuery
from ctxcheck.model.project import Project
from ctxcheck.model.sqlcheck import column_refs, parse_derived, parse_fragment
from ctxcheck.model.types import TIME_GRAINS, Join, Question

# With no rows, a total or a count is zero. A minimum, maximum or average stays unknown.
ZERO_WHEN_EMPTY = ("sum", "count", "count_distinct")


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _column(table: str, column: str) -> str:
    return f"{_quote(table)}.{_quote(column)}"


def _safe_division(tree: exp.Expression) -> exp.Expression:
    """Divide as numbers, not integers, and give NULL rather than an error for zero."""
    for node in reversed(list(tree.find_all(exp.Div))):
        numerator = exp.cast(exp.paren(node.this.copy()), "decimal")
        denominator = exp.func("NULLIF", node.expression.copy(), exp.Literal.number(0))
        replacement = exp.Div(this=numerator, expression=denominator)
        if node is tree:
            return replacement
        node.replace(replacement)
    return tree


def _render(tree: exp.Expression) -> str:
    # "%" starts a parameter for the database driver, so literal ones are doubled.
    return tree.sql(dialect="postgres").replace("%", "%%")


class NativeEngine:
    def __init__(self, project: Project) -> None:
        self.project = project

    def compile(self, question: Question) -> CompiledQuery:
        params: dict[str, object] = {
            "start": question.time_range.start,
            "end": question.time_range.end,
        }
        bases = sorted({b for m in question.metrics for b in self.project.base_metrics(m)})
        width = len(question.dimensions)
        keys = [f"d{i}" for i in range(width)]

        ctes = [
            f"b{i} AS (\n{self._base(question, name, params)}\n)" for i, name in enumerate(bases)
        ]
        if keys:
            # Every group that any metric has, so one-sided groups are kept.
            union = "\n  UNION\n  ".join(
                f"SELECT {', '.join(keys)} FROM b{i}" for i in range(len(bases))
            )
            ctes.append(f"k AS (\n  {union}\n)")
            source = "k" + "".join(
                f"\n  LEFT JOIN b{i} ON "
                + " AND ".join(f"b{i}.{key} IS NOT DISTINCT FROM k.{key}" for key in keys)
                for i in range(len(bases))
            )
        else:
            source = " CROSS JOIN ".join(f"b{i}" for i in range(len(bases)))

        values: dict[str, exp.Expression] = {}
        for i, name in enumerate(bases):
            column = exp.column("v", table=f"b{i}")
            value: exp.Expression = column
            if self.project.metrics[name].aggregation in ZERO_WHEN_EMPTY:
                value = exp.Coalesce(this=column, expressions=[exp.Literal.number(0)])
            values[name] = value

        selected = [f"k.{key} AS {key}" for key in keys]
        selected += [
            f"{_render(self._metric(m, values))} AS m{i}" for i, m in enumerate(question.metrics)
        ]
        inner = f"SELECT {', '.join(selected)}\nFROM {source}"

        conditions = []
        for i, having in enumerate(question.having):
            params[f"having{i}"] = having.value
            position = question.metrics.index(having.metric)
            conditions.append(f"m{position} {having.op} %(having{i})s")

        sql = "WITH " + ",\n".join(ctes) + f"\nSELECT * FROM (\n{inner}\n) AS result"
        if conditions:
            sql += "\nWHERE " + " AND ".join(conditions)
        if keys:
            sql += "\nORDER BY " + ", ".join(keys)
        return CompiledQuery(sql, params, question.dimensions, question.metrics)

    def _metric(self, name: str, values: dict[str, exp.Expression]) -> exp.Expression:
        """A metric as arithmetic over the totals of the base metrics."""
        if name in values:
            return values[name].copy()
        expression = self.project.metrics[name].expression
        assert expression is not None
        tree = parse_derived(expression)
        if isinstance(tree, exp.Column):
            return self._metric(tree.name, values)
        for column in list(tree.find_all(exp.Column)):
            column.replace(exp.paren(self._metric(column.name, values)))
        return _safe_division(tree)

    def _base(self, question: Question, name: str, params: dict[str, object]) -> str:
        metric = self.project.metrics[name]
        table = metric.table
        assert table and metric.sql and metric.time_dimension and metric.aggregation
        joins: dict[str, tuple[str, Join]] = {}  # target table -> (source table, join)

        def need(target: str) -> None:
            for source, join in self.project.resolve_table(table, target):
                joins[join.to] = (source, join)

        def fragment(text: str) -> str:
            tree = parse_fragment(text)
            for qualifier, _ in column_refs(tree):
                need(qualifier or table)
            for column in list(tree.find_all(exp.Column)):
                qualified = exp.column(column.name, table=column.table or table, quoted=True)
                if column is tree:
                    tree = qualified
                else:
                    column.replace(qualified)
            return _render(_safe_division(tree))

        value = fragment(metric.sql)
        time = fragment(metric.time_dimension)

        def dimension(dimension_name: str) -> str:
            if dimension_name in TIME_GRAINS:
                return f"CAST(date_trunc('{dimension_name}', {time}) AS date)"
            target, column = self.project.resolve_dimension(table, dimension_name)
            need(target)
            return _column(target, column)

        groups = [dimension(d) for d in question.dimensions]
        where = [f"{time} >= %(start)s", f"{time} < %(end)s"]
        where += [f"({fragment(f)})" for f in metric.filters]
        for i, item in enumerate(question.filters):
            column = f"CAST({dimension(item.dimension)} AS text)"
            key = f"filter{i}"
            params[key] = list(item.value) if isinstance(item.value, tuple) else item.value
            where.append(
                {
                    "=": f"{column} = %({key})s",
                    "!=": f"{column} IS DISTINCT FROM %({key})s",
                    "in": f"{column} = ANY(%({key})s)",
                    "not_in": f"({column} IS NULL OR NOT {column} = ANY(%({key})s))",
                }[item.op]
            )

        aggregate = {"count_distinct": "count(DISTINCT {})"}.get(
            metric.aggregation, metric.aggregation + "({})"
        )
        selected = [f"{g} AS d{i}" for i, g in enumerate(groups)]
        selected.append(f"{aggregate.format(value)} AS v")
        sql = f"  SELECT {', '.join(selected)}\n  FROM {_quote(table)}"
        # Parents of a join are added before the join itself, following each path outward.
        for target, (source, join) in joins.items():
            key = self.project.tables[target].primary_key
            sql += (
                f"\n  LEFT JOIN {_quote(target)} ON "
                f"{_column(source, join.column)} = {_column(target, key)}"
            )
        sql += "\n  WHERE " + "\n    AND ".join(where)
        if groups:
            sql += "\n  GROUP BY " + ", ".join(str(i + 1) for i in range(len(groups)))
        return sql
