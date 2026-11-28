"""Load untrusted YAML strictly (spec section 4). Every failure is an ``InputError``."""

import re
import stat
from collections.abc import Hashable
from pathlib import Path
from typing import Any, TypeVar

import yaml
from pydantic import BaseModel, ValidationError

from ori.domain.contracts import ContractFile, SubmissionSpec
from ori.domain.errors import InputError
from ori.domain.manifest import Manifest
from ori.domain.values import parse_float, parse_int

MAX_YAML_BYTES = 1024 * 1024
# The manifest needs about six levels; the limit keeps PyYAML's recursion far from Python's.
MAX_YAML_DEPTH = 32
# Bounds the cost of PyYAML's number conversion and keeps every integer printable.
MAX_NUMBER_LENGTH = 1000

_MAX_ERRORS = 10
_MAX_TEXT = 200
_TAG = "tag:yaml.org,2002:"
_SPECIAL_FLOAT = re.compile(r"[+-]?\.(inf|nan)", re.ASCII | re.IGNORECASE)

_Model = TypeVar("_Model", bound=BaseModel)


def _refuse(problem: str, mark: Any) -> yaml.MarkedYAMLError:  # Any: stubs' C-loader mark union
    return yaml.MarkedYAMLError(problem=problem, problem_mark=mark)


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader without anchors, aliases, tags, merge keys, or YAML 1.1 value surprises."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._depth = 0

    def compose_node(
        self,
        parent: yaml.Node | None,
        index: Any,  # Any: PyYAML passes an int, a Node, or None
    ) -> yaml.Node | None:
        event: Any = self.peek_event()  # type: ignore[no-untyped-call]  # Any: stubs lack types
        if isinstance(event, yaml.AliasEvent):
            raise _refuse("aliases are not allowed", event.start_mark)
        if event.anchor is not None:
            raise _refuse("anchors are not allowed", event.start_mark)
        if event.tag is not None:
            raise _refuse("explicit tags are not allowed", event.start_mark)
        if self._depth >= MAX_YAML_DEPTH:
            raise _refuse(f"nested deeper than {MAX_YAML_DEPTH} levels", event.start_mark)
        self._depth += 1
        node = super().compose_node(parent, index)
        self._depth -= 1
        if node is not None and node.tag == _TAG + "merge":
            raise _refuse("merge keys are not allowed", node.start_mark)
        return node

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Hashable, Any]:  # Any: values are whatever the document holds
        seen: set[str] = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != _TAG + "str":
                raise _refuse("keys must be text; quote the key", key.start_mark)
            if key.value in seen:
                raise _refuse(f"duplicate key {key.value[:80]!r}", key.start_mark)
            seen.add(key.value)
        return super().construct_mapping(node, deep=deep)


def _text(loader: _StrictLoader, node: yaml.ScalarNode) -> str:
    value = str(loader.construct_scalar(node))
    if any("\ud800" <= char <= "\udfff" for char in value):
        raise _refuse("text contains a surrogate code point", node.start_mark)
    return value


def _bool(loader: _StrictLoader, node: yaml.ScalarNode) -> bool:
    value = str(loader.construct_scalar(node)).lower()
    if value not in ("true", "false"):
        raise _refuse("write true or false, or quote the text", node.start_mark)
    return value == "true"


def _number_text(loader: _StrictLoader, node: yaml.ScalarNode) -> str:
    value = str(loader.construct_scalar(node))
    if len(value) > MAX_NUMBER_LENGTH:
        raise _refuse(f"number longer than {MAX_NUMBER_LENGTH} characters", node.start_mark)
    return value


def _int(loader: _StrictLoader, node: yaml.ScalarNode) -> int:
    value = _number_text(loader, node)
    digits = value.lstrip("+-")
    number = parse_int(value)
    # YAML 1.1 would read 010 as eight.
    if number is None or (len(digits) > 1 and digits.startswith("0")):
        raise _refuse("write a plain decimal integer, or quote the text", node.start_mark)
    return number


def _float(loader: _StrictLoader, node: yaml.ScalarNode) -> float:
    value = _number_text(loader, node)
    if _SPECIAL_FLOAT.fullmatch(value):
        return float(value.replace(".", ""))
    number = parse_float(value)
    if number is None:
        raise _refuse("write a plain decimal number, or quote the text", node.start_mark)
    return number


def _timestamp(loader: _StrictLoader, node: yaml.ScalarNode) -> None:
    raise _refuse("dates are not used here; quote the text", node.start_mark)


for _name, _constructor in (
    ("str", _text),
    ("bool", _bool),
    ("int", _int),
    ("float", _float),
    ("timestamp", _timestamp),
):
    _StrictLoader.add_constructor(_TAG + _name, _constructor)


def _read(path: Path) -> str:
    try:
        # Checked before opening: opening a pipe would block.
        if not stat.S_ISREG(path.stat().st_mode):
            raise InputError(f"{path}: not a regular file")
        with path.open("rb") as handle:
            data = handle.read(MAX_YAML_BYTES + 1)
    except FileNotFoundError as error:
        raise InputError(f"{path}: file not found") from error
    except (OSError, ValueError) as error:
        raise InputError(f"{path}: cannot be read") from error
    if len(data) > MAX_YAML_BYTES:
        raise InputError(f"{path}: larger than {MAX_YAML_BYTES} bytes")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InputError(f"{path}: not valid UTF-8 at byte {error.start}") from error


def load_yaml(path: Path) -> object:
    """Return the single document in ``path`` as plain dicts, lists, and scalars."""
    text = _read(path)
    try:
        loader = _StrictLoader(text)
        try:
            return loader.get_single_data()
        finally:
            loader.dispose()
    except yaml.MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        where = f"{path}:{mark.line + 1}:{mark.column + 1}" if mark else f"{path}"
        problem = " ".join(part for part in (error.context, error.problem) if part)
        raise InputError(f"{where}: {problem[:_MAX_TEXT]}") from error
    except yaml.YAMLError as error:
        raise InputError(f"{path}: invalid YAML (unacceptable character)") from error
    except (ValueError, OverflowError) as error:
        # PyYAML lets these out for impossible escapes and directive numbers.
        raise InputError(f"{path}: invalid YAML (value out of range)") from error


def _load(path: Path, model: type[_Model]) -> _Model:
    data = load_yaml(path)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        details = error.errors(include_url=False, include_input=False, include_context=False)
        lines = [
            f"{'.'.join(str(part)[:80] for part in item['loc']) or '<document>'}: "
            f"{item['msg'][:_MAX_TEXT]}"
            for item in details[:_MAX_ERRORS]
        ]
        if len(details) > _MAX_ERRORS:
            lines.append(f"and {len(details) - _MAX_ERRORS} more")
        raise InputError(f"{path}: invalid", lines) from error


def load_manifest(path: Path) -> Manifest:
    """Load and validate a project manifest."""
    return _load(path, Manifest)


def load_contract(path: Path) -> SubmissionSpec:
    """Load a standalone contract file and return its submission block."""
    return _load(path, ContractFile).submission


def resolve_path(yaml_path: Path, value: str) -> Path:
    """Resolve a path written in a YAML file against that file's directory."""
    return yaml_path.parent / value
