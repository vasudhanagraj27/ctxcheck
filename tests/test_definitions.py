"""Loading and validating definitions, including hostile ones."""

import shutil
from pathlib import Path

import pytest
from ctxcheck.cli import app
from ctxcheck.model.errors import DefinitionError
from ctxcheck.model.loader import load_project
from ctxcheck.model.sqlcheck import UnsafeSql, parse_derived, parse_fragment
from typer.testing import CliRunner

DEFINITIONS = Path(__file__).parent / "fixtures" / "store"  # frozen copy


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for folder in ("tables", "metrics", "questions"):
        shutil.copytree(DEFINITIONS / folder, tmp_path / folder)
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
    loaded = load_project(DEFINITIONS)
    assert len(loaded.metrics) == 15
    assert len(loaded.questions) == 40
    assert {m for q in loaded.questions.values() for m in q.metrics} == set(loaded.metrics)


def test_shared_channel_dimension_takes_the_nearest_table() -> None:
    loaded = load_project(DEFINITIONS)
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


@pytest.mark.parametrize(
    ("file", "old", "new", "message"),
    [
        ("tables/store.yml", "primary_key: order_item_id", "primary_key: nope", "primary key"),
        ("tables/store.yml", "name: category, column: category", "name: category, column: x",
         "unknown column 'x'"),
        ("tables/store.yml", "name: category,", "name: month,", "'month' is reserved"),
        ("tables/store.yml", "to: products,", "to: nowhere,", "unknown table 'nowhere'"),
        ("tables/store.yml", "column: product_id, rel", "column: nope, rel", "unknown column"),
        ("metrics/revenue.yml", 'sql: "discount"', 'sql: "shops.discount"', "unknown table"),
        ("metrics/revenue.yml", 'sql: "discount"', 'sql: "ad_spend.amount"', "cannot be reached"),
        ("metrics/revenue.yml", "name: refunds", "name: discounts", "defined twice"),
        ("metrics/revenue.yml", "    aggregation: sum\n", "", "missing: aggregation"),
        ("metrics/revenue.yml", "type: derived", "type: derived\n    table: orders",
         "cannot have: table"),
        ("metrics/revenue.yml", "    type: aggregate\n",
         "    type: aggregate\n    expression: orders\n", "cannot have an expression"),
        ("metrics/revenue.yml", '    expression: "gross_revenue - discounts"\n', "",
         "missing: expression"),
        ("metrics/revenue.yml", '"gross_revenue - discounts"', "\"'x'\"", "text values"),
        ("metrics/revenue.yml", '"gross_revenue - discounts"', '"orders.discounts"', "qualified"),
        ("questions/finance.yml", 'end: "2026-10-01"', 'end: "2026-01-01"', "before end"),
        ("questions/finance.yml", "filters: []",
         "filters: [{dimension: channel, op: in, value: email}]", "take a list"),
        ("questions/finance.yml", "filters: []",
         "filters: [{dimension: month, op: '=', value: x}]", "use time_range"),
        ("questions/finance.yml", "having: []",
         "having: [{metric: aov, op: '>', value: 1}]", "having must use"),
    ],
)  # fmt: skip
def test_each_validation_rule(project: Path, file: str, old: str, new: str, message: str) -> None:
    edit(project, file, old, new)
    assert message in problems(project)


def test_missing_folder_and_too_many_files(project: Path) -> None:
    for index in range(201):
        (project / "metrics" / f"extra{index}.yml").write_text("version: 1\nmetrics: []\n")
    assert "more than 200" in problems(project)
    shutil.rmtree(project / "questions")
    assert "questions:1: directory is missing" in problems(project)


def test_folder_that_links_outside_is_rejected(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("elsewhere")
    shutil.rmtree(project / "questions")
    (project / "questions").symlink_to(outside)
    assert "points outside the project" in problems(project)


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("ctxcheck.yml", "version: 1\nlimits: {row_limit: 0}\n"),
        ("ctxcheck-intent.yml", "version: 1\nexpected_changes: []\n"),
    ],
)
def test_bad_policy_or_intent_is_invalid_configuration(
    project: Path, name: str, content: str
) -> None:
    (project / name).write_text(content)
    done = CliRunner().invoke(app, ["validate", "--path", str(project)])
    assert done.exit_code == 3 and name in done.output
