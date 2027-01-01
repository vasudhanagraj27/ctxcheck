"""Read untrusted YAML, keeping line numbers. Definitions may come from a pull request."""

from collections.abc import Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from ctxcheck.model.errors import DefinitionError, Problem

MAX_FILE_BYTES = 256 * 1024
MAX_FILES = 200
MAX_DEPTH = 20


class _Loader(yaml.SafeLoader):
    pass


def _decimal(loader: _Loader, node: yaml.ScalarNode) -> Decimal | str:
    text = loader.construct_scalar(node)
    try:
        return Decimal(text.replace("_", ""))
    except InvalidOperation:
        return text  # .inf and .nan stay text and then fail type validation


def _mapping(loader: _Loader, node: yaml.MappingNode) -> dict[Any, Any]:
    seen: set[str] = set()
    for key, _ in node.value:
        if not isinstance(key, yaml.ScalarNode) or key.value in seen:
            raise yaml.constructor.ConstructorError(
                None, None, "duplicate or non-text key", key.start_mark
            )
        seen.add(key.value)
    return loader.construct_mapping(node, deep=True)


_Loader.add_constructor("tag:yaml.org,2002:float", _decimal)
_Loader.add_constructor("tag:yaml.org,2002:map", _mapping)


class Source:
    """One parsed file, able to say which line a value came from."""

    def __init__(self, name: str, data: Any, node: yaml.Node | None) -> None:
        self.name = name
        self.data = data
        self._node = node

    def line(self, path: Sequence[str | int]) -> int:
        node = self._node
        line = 1
        for step in path:
            child: yaml.Node | None = None
            if isinstance(node, yaml.MappingNode):
                for key, value in node.value:
                    if key.value == step:
                        child, line = value, key.start_mark.line + 1
            elif (
                isinstance(node, yaml.SequenceNode)
                and isinstance(step, int)
                and 0 <= step < len(node.value)
            ):
                child = node.value[step]
                line = child.start_mark.line + 1
            if child is None:
                break
            node = child
        return line

    def problem(self, path: Sequence[str | int], message: str) -> Problem:
        return Problem(self.name, self.line(path), message)


class _Rejected(yaml.YAMLError):
    def __init__(self, message: str, line: int) -> None:
        super().__init__(message)
        self.message = message
        self.line = line


def _reject_aliases_and_depth(text: str) -> None:
    depth = 0
    for event in yaml.parse(text, Loader=yaml.SafeLoader):
        line = event.start_mark.line + 1 if event.start_mark else 1
        if isinstance(event, yaml.AliasEvent) or getattr(event, "anchor", None):
            raise _Rejected("anchors and aliases are not allowed", line)
        if isinstance(event, yaml.CollectionStartEvent):
            depth += 1
            if depth > MAX_DEPTH:
                raise _Rejected("nesting is too deep", line)
        elif isinstance(event, yaml.CollectionEndEvent):
            depth -= 1


def read(path: Path, root: Path) -> Source:
    name = path.relative_to(root).as_posix()

    def fail(message: str, line: int = 1) -> DefinitionError:
        return DefinitionError([Problem(name, line, message)])

    if not path.resolve().is_relative_to(root.resolve()):
        raise fail("points outside the project")
    if not path.is_file():
        raise fail("is not a regular file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise fail(f"is larger than {MAX_FILE_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
        _reject_aliases_and_depth(text)
        loader = _Loader(text)
        try:
            node = loader.get_single_node()
            data = loader.construct_document(node) if node is not None else None
        finally:
            loader.dispose()
    except UnicodeDecodeError as error:
        raise fail("is not UTF-8") from error
    except _Rejected as error:
        raise fail(f"invalid YAML: {error.message}", error.line) from error
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark
        raise fail(f"invalid YAML: {error.problem}", mark.line + 1 if mark else 1) from error
    except (yaml.YAMLError, ValueError) as error:
        raise fail("invalid YAML") from error
    return Source(name, data, node)
