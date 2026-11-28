"""Hostile and malformed YAML must always end as InputError (spec sections 2 and 4)."""

from pathlib import Path

import pytest

from ori.domain.errors import InputError
from ori.infrastructure.yaml_loader import (
    MAX_NUMBER_LENGTH,
    MAX_YAML_BYTES,
    MAX_YAML_DEPTH,
    load_yaml,
    resolve_path,
)


def write(tmp_path: Path, content: str | bytes, name: str = "ori.yaml") -> Path:
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


def test_load_yaml_returns_plain_data(tmp_path: Path) -> None:
    path = write(tmp_path, "a: 1\nb: [x, 'y', 0.5, -2, true, False, null]\nc: {d: é}\n")

    assert load_yaml(path) == {
        "a": 1,
        "b": ["x", "y", 0.5, -2, True, False, None],
        "c": {"d": "é"},
    }


@pytest.mark.parametrize(
    "content",
    [b"\xef\xbb\xbfa: 1\n", b"a: 1\r\n", b"---\na: 1\n...\n"],
    ids=["bom", "crlf", "explicit-single-document"],
)
def test_load_yaml_accepts_encoding_variants(tmp_path: Path, content: bytes) -> None:
    assert load_yaml(write(tmp_path, content)) == {"a": 1}


@pytest.mark.parametrize(
    ("content", "line"),
    [
        ("a: 1\nb: 2\na: 3\n", 3),
        ("a:\n  x: 1\n  x: 1\n", 3),
        ("a: &x 1\n", 1),
        ("a: &x [1]\nb: *x\n", 1),
        ("a: 1\nb: *nowhere\n", 2),
        ("&root\na: 1\n", 1),
        ("a: !custom 1\n", 1),
        ("a: !!str 1\n", 1),
        ("a: !!python/object/apply:os.system ['x']\n", 1),
        ("a: !!timestamp nonsense\n", 1),
        ("a: !!binary aGk=\n", 1),
        ("a: ! 1\n", 1),
        ("!!map {a: 1}\n", 1),
        ("a: {<<: {b: 1}}\n", 1),
        ("<<: {b: 1}\n", 1),
        ("a: <<\n", 1),
        ("1: x\n", 1),
        ("true: x\n", 1),
        ("null: x\n", 1),
        ("~: x\n", 1),
        ("on: x\n", 1),
        ("2020-01-01: x\n", 1),
        ("? [a, b]\n: x\n", 1),
        ("? {a: 1}\n: x\n", 1),
        ("a: 1\n---\nb: 2\n", 2),
        ("a: [1,\n", 2),
        ("a:\n\tb: 1\n", 2),
        ("a: yes\n", 1),
        ("a: off\n", 1),
        ("a: 010\n", 1),
        ("a: 0x1F\n", 1),
        ("a: 0b1\n", 1),
        ("a: 1_000\n", 1),
        ("a: 1:30\n", 1),
        ("a: 1_0.5\n", 1),
        ("a: 1:30.5\n", 1),
        ("a: 0b_\n", 1),
        ("a: -0x_\n", 1),
        ("a: 2020-01-01\n", 1),
        ("a: 2020-13-45\n", 1),
        ("a: =\n", 1),
        ('a: "\\uD800"\n', 1),
        ('"\\uDFFF": 1\n', 1),
    ],
)
def test_load_yaml_rejects_construct_with_location(tmp_path: Path, content: str, line: int) -> None:
    with pytest.raises(InputError) as caught:
        load_yaml(write(tmp_path, content))

    assert f"ori.yaml:{line}:" in str(caught.value)


@pytest.mark.parametrize(
    "content",
    [
        b"a: \xff\n",
        "a: 1\n".encode("utf-16"),
        b"a: \x00\n",
        b'a: "\\U00110000"\n',
        b'a: "\\UFFFFFFFF"\n',
        b"%YAML " + b"1" * 5000 + b".1\n---\na: 1\n",
        b"a: " + b"1" * (MAX_NUMBER_LENGTH + 1) + b"\n",
        b"a: " + b"1" * 100_000 + b"\n",
        b"a: 1" + b":00" * 100_000 + b"\n",
    ],
    ids=[
        "latin1",
        "utf16",
        "nul",
        "escape-out-of-range",
        "escape-overflow",
        "huge-directive",
        "number-over-limit",
        "huge-int",
        "huge-sexagesimal",
    ],
)
def test_load_yaml_rejects_hostile_bytes(tmp_path: Path, content: bytes) -> None:
    with pytest.raises(InputError):
        load_yaml(write(tmp_path, content))


def test_load_yaml_accepts_number_at_length_limit(tmp_path: Path) -> None:
    digits = "1" * MAX_NUMBER_LENGTH

    assert load_yaml(write(tmp_path, f"a: {digits}\n")) == {"a": int(digits)}


def test_load_yaml_accepts_size_limit(tmp_path: Path) -> None:
    content = b"a: 1\n#".ljust(MAX_YAML_BYTES, b"x")

    assert load_yaml(write(tmp_path, content)) == {"a": 1}


def test_load_yaml_rejects_oversize_before_parsing(tmp_path: Path) -> None:
    # Not parseable: a size message shows that the parser never saw it.
    content = b"[" * (MAX_YAML_BYTES + 1)

    with pytest.raises(InputError, match="larger than"):
        load_yaml(write(tmp_path, content))


def nested(depth: int) -> str:
    return "[" * depth + "]" * depth


def test_load_yaml_accepts_depth_limit(tmp_path: Path) -> None:
    value = load_yaml(write(tmp_path, nested(MAX_YAML_DEPTH)))

    assert isinstance(value, list)


@pytest.mark.parametrize(
    "content",
    [
        nested(MAX_YAML_DEPTH + 1),
        nested(100_000),
        "[" * 500_000,
        "{a: " * 100_000,
        "- " * 100_000 + "x",
        "".join(" " * level + "a:\n" for level in range(1000)),
    ],
    ids=["one-over", "deep", "unclosed", "flow-maps", "block-sequences", "block-maps"],
)
def test_load_yaml_rejects_deep_nesting(tmp_path: Path, content: str) -> None:
    with pytest.raises(InputError):
        load_yaml(write(tmp_path, content))


@pytest.mark.parametrize("name", ["absent.yaml", "bad\x00name.yaml", "x" * 5000])
def test_load_yaml_rejects_unreadable_path(tmp_path: Path, name: str) -> None:
    with pytest.raises(InputError):
        load_yaml(tmp_path / name)


def test_load_yaml_rejects_directory(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="not a regular file"):
        load_yaml(tmp_path)


def test_load_yaml_reports_read_failure_as_input_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write(tmp_path, "a: 1\n")

    def deny(*args: object, **kwargs: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "open", deny)

    with pytest.raises(InputError):
        load_yaml(path)


def test_resolve_path_is_relative_to_yaml_directory(tmp_path: Path) -> None:
    config = tmp_path / "project" / "ori.yaml"

    assert resolve_path(config, "data/train.csv") == tmp_path / "project" / "data" / "train.csv"


def test_resolve_path_keeps_absolute_path(tmp_path: Path) -> None:
    absolute = tmp_path / "elsewhere.csv"

    assert resolve_path(tmp_path / "p" / "ori.yaml", str(absolute)) == absolute
