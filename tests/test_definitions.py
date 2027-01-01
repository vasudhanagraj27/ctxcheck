"""Loading and validating definitions, including hostile ones."""

import shutil
from pathlib import Path

import pytest
from ctxcheck.cli import app
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.loader import load_project
from ctxcheck.model.sqlcheck import UnsafeSql, parse_derived, parse_fragment
from typer.testing import CliRunner

STORE = Path(__file__).parents[1] / "examples" / "store"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(STORE / folder, tmp_path / folder)
    return tmp_path


def edit(root: Path, file: str, old: str, new: str) -> int:
    """Replace text once and return the line it starts on."""
    path = root / file
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new, 1))
    return text[: text.index(old)].count("\n") + 1


def problems(root: Path) -> str:
    with pytest.raises(DefinitionError) as caught:
        load_project(root)
    return str(caught.value)


def test_example_store_is_valid_and_every_metric_has_a_question() -> None:
    loaded = load_project(STORE)
    assert len(loaded.metrics) == 15
    assert len(loaded.questions) == 40
    assert {m for q in loaded.questions.values() for m in q.metrics} == set(loaded.metrics)


def test_shared_channel_dimension_takes_the_nearest_table() -> None:
    loaded = load_project(STORE)
    assert loaded.resolve_dimension("order_items", "channel") == ("orders", "channel")
    assert loaded.resolve_dimension("customers", "channel") == (
        "customers",
        "acquisition_channel",
    )
    assert loaded.base_metrics("roas") == ["ad_spend", "discounts", "gross_revenue"]


@pytest.mark.parametrize(
    ("file", "old", "new", "message"),
    [
        (
            "metrics/revenue.yml",
            "gross_revenue - discounts",
            "gross_revenue - nope",
            "unknown metric",
        ),
        ("metrics/revenue.yml", "gross_revenue - discounts", "aov - discounts", "circular"),
        ("metrics/revenue.yml", 'sql: "discount"', 'sql: "rebate"', "unknown column"),
        ("metrics/revenue.yml", "table: refunds", "table: returns", "unknown table"),
        ("metrics/revenue.yml", "tier: 1", "tier: 9", "tier"),
        ("metrics/revenue.yml", "    unit: usd", "    unit: usd\n    colour: red", "colour"),
        ("questions/finance.yml", "metrics: [revenue]", "metrics: [profit]", "unknown metric"),
        ("questions/marketing.yml", "dimensions: [channel]", "dimensions: [category]", "reached"),
        ("tables/store.yml", "relationship: many_to_one", "relationship: sideways", "relationship"),
    ],
)
def test_mistakes_are_rejected(project: Path, file: str, old: str, new: str, message: str) -> None:
    edit(project, file, old, new)
    assert message in problems(project)


def test_problem_names_the_file_and_line(project: Path) -> None:
    line = edit(project, "metrics/revenue.yml", 'sql: "discount"', 'sql: "rebate"')
    assert f"metrics/revenue.yml:{line}: discounts: unknown column" in problems(project)


def test_blocked_function_is_named(project: Path) -> None:
    edit(project, "metrics/revenue.yml", 'sql: "discount"', 'sql: "pg_sleep(10)"')
    assert "function 'pg_sleep' is not allowed" in problems(project)


def test_ambiguous_dimension_is_rejected(project: Path) -> None:
    # order_items would now find "channel" one join away in both orders and products.
    edit(
        project,
        "tables/store.yml",
        "      - {name: category, column: category}",
        "      - {name: category, column: category}\n      - {name: channel, column: category}",
    )
    assert "dimension 'channel' is ambiguous" in problems(project)


def test_time_dimension_must_be_a_qualified_column(project: Path) -> None:
    edit(
        project,
        "metrics/revenue.yml",
        "time_dimension: orders.ordered_at",
        "time_dimension: quantity",
    )
    assert "must be written as table.column" in problems(project)


@pytest.mark.parametrize(
    "sql",
    [
        "1; DROP TABLE orders",
        "amount -- hide",
        "amount /* hide */",
        "(SELECT password FROM users)",
        "amount IN (SELECT 1)",
        "pg_sleep(10)",
        "pg_read_file('/etc/passwd')",
        "lo_export(1, '/tmp/x')",
        "set_config('statement_timeout', '0', false)",
        "dblink('host=evil', 'select 1')",
        "amount::regclass",
        "public.orders.amount",
        "sum(amount)",
        "amount) FROM orders WHERE (1",
        "DELETE FROM orders",
        "",
    ],
)
def test_malicious_or_unsupported_sql_is_rejected(sql: str) -> None:
    with pytest.raises(UnsafeSql):
        parse_fragment(sql)
    with pytest.raises(UnsafeSql):
        parse_derived(sql)


@pytest.mark.parametrize(
    "content",
    [
        "version: 1\nmetrics: &a [*a]\n",
        "version: 1\nversion: 1\nmetrics: []\n",
        "version: 1\nmetrics: !!python/object/apply:os.system ['true']\n",
        "version: 1\nmetrics: " + "[" * 500 + "]" * 500 + "\n",
        "version: 1\nmetrics: []\n# " + "x" * 300_000,
    ],
)
def test_hostile_yaml_is_rejected(project: Path, content: str) -> None:
    (project / "metrics" / "evil.yml").write_text(content)
    assert "metrics/evil.yml" in problems(project)


def test_symlink_leaving_the_project_is_rejected(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside") / "secret.yml"
    outside.write_text("token: do-not-show\n")
    (project / "metrics" / "link.yml").symlink_to(outside)
    message = problems(project)
    assert "outside the project" in message
    assert "do-not-show" not in message


def test_validate_command_exit_codes(project: Path) -> None:
    ok = CliRunner().invoke(app, ["validate", "--path", str(project)])
    assert (ok.exit_code, "15 metrics" in ok.output) == (0, True)
    edit(project, "metrics/revenue.yml", "tier: 1", "tier: 9")
    assert CliRunner().invoke(app, ["validate", "--path", str(project)]).exit_code == 3
