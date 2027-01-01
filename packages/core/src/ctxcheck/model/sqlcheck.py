"""Parse SQL fragments from definitions. Only listed kinds of expression are accepted."""

from sqlglot import exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.tokenizer_core import TokenType
from sqlglot.tokens import Tokenizer

MAX_LENGTH = 1000

_ARITHMETIC = (exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Neg, exp.Paren, exp.Literal)
_DERIVED = (*_ARITHMETIC, exp.Column, exp.Identifier)
_FRAGMENT = (
    *_DERIVED,
    exp.Mod,
    exp.EQ,
    exp.NEQ,
    exp.GT,
    exp.GTE,
    exp.LT,
    exp.LTE,
    exp.And,
    exp.Or,
    exp.Not,
    exp.In,
    exp.Is,
    exp.Null,
    exp.Boolean,
    exp.Between,
    exp.Case,
    exp.If,
    exp.Coalesce,
    exp.Nullif,
    exp.Round,
    exp.Abs,
)


class UnsafeSql(ValueError):
    pass


def _parse(text: str, allowed: tuple[type[exp.Expression], ...]) -> exp.Expression:
    if len(text) > MAX_LENGTH:
        raise UnsafeSql("expression is too long")
    try:
        tokens = Tokenizer(dialect="postgres").tokenize(text)
        if any(t.comments for t in tokens) or any(
            t.token_type == TokenType.SEMICOLON for t in tokens
        ):
            raise UnsafeSql("comments and semicolons are not allowed")
        statements = parse(text, dialect="postgres")
    except (SqlglotError, RecursionError) as error:
        raise UnsafeSql("cannot be parsed as an expression") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Expression):
        raise UnsafeSql("must be exactly one expression")
    tree = statements[0]
    for node in tree.walk():
        if type(node) not in allowed:
            is_function = isinstance(node, exp.Anonymous)
            what = f"function '{node.name}'" if is_function else type(node).__name__
            raise UnsafeSql(f"{what} is not allowed")
        if isinstance(node, exp.Column) and (node.args.get("db") or node.args.get("catalog")):
            raise UnsafeSql("schema-qualified names are not allowed")
    return tree


def parse_fragment(text: str) -> exp.Expression:
    """A row-level expression or filter."""
    return _parse(text, _FRAGMENT)


def parse_derived(text: str) -> exp.Expression:
    """Arithmetic over metric names."""
    tree = _parse(text, _DERIVED)
    for node in tree.walk():
        if isinstance(node, exp.Literal) and node.is_string:
            raise UnsafeSql("text values are not allowed here")
        if isinstance(node, exp.Column) and node.table:
            raise UnsafeSql("metric names cannot be qualified")
    return tree


def column_refs(tree: exp.Expression) -> list[tuple[str, str]]:
    """(table or '', column) for every column mentioned."""
    return [(column.table, column.name) for column in tree.find_all(exp.Column)]
