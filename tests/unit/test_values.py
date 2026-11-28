import math
import subprocess
import sys
from collections.abc import Iterator

import pytest

from ori.domain.values import ColumnType, is_null, parse_bool, parse_float, parse_int, parse_value

# Rejected by every numeric and bool parser: spec section 3 forbids surrounding whitespace,
# underscores, and non-ASCII digits anywhere.
NEVER_A_NUMBER = [
    "",
    " ",
    " 1",
    "1 ",
    "\t1",
    "1\n",
    "1\r\n",
    "\u00a01",
    "1\x00",
    "\ufeff1",
    "1_000",
    "\u0661",  # Arabic-Indic digit one
    "\uff11",  # fullwidth digit one
    "1\u0661",
    "\u00b2",  # superscript two
    "\u22121",  # Unicode minus sign
    "+",
    "-",
    "++1",
    "+-1",
    "1,000",
    "0x10",
    "abc",
]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0),
        ("1", 1),
        ("01", 1),
        ("+7", 7),
        ("-7", -7),
        ("-0", 0),
        ("007", 7),
        ("123456789012345678901234567890", 123456789012345678901234567890),
    ],
)
def test_parse_int_accepts_spec_form(text: str, expected: int) -> None:
    assert parse_int(text) == expected


@pytest.mark.parametrize(
    "text", [*NEVER_A_NUMBER, "1.0", "1.", ".5", "+.5", "1e3", "1e999", "NaN", "inf", "true"]
)
def test_parse_int_rejects_other_forms(text: str) -> None:
    assert parse_int(text) is None


@pytest.mark.parametrize("sign", ["", "+", "-"])
def test_parse_int_accepts_4300_digits_not_counting_the_sign(sign: str) -> None:
    digits = "9" * 4300

    expected = 10**4300 - 1
    assert parse_int(sign + digits) == (-expected if sign == "-" else expected)


@pytest.mark.parametrize("text", ["9" * 4301, "-" + "9" * 4301, "0" * 4301, "1" * 1_000_000])
def test_parse_int_rejects_more_than_4300_digits(text: str) -> None:
    assert parse_int(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", 0.0),
        ("1", 1.0),
        ("01", 1.0),
        ("1.", 1.0),
        ("1.5", 1.5),
        (".5", 0.5),
        ("+.5", 0.5),
        ("-.5", -0.5),
        ("1e3", 1000.0),
        ("1E3", 1000.0),
        ("1.e+3", 1000.0),
        (".5e-1", 0.05),
        ("-2.5E+2", -250.0),
        ("1e-999", 0.0),
    ],
)
def test_parse_float_accepts_decimal_form(text: str, expected: float) -> None:
    assert parse_float(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("inf", math.inf),
        ("INF", math.inf),
        ("+Inf", math.inf),
        ("-inf", -math.inf),
        ("infinity", math.inf),
        ("-InFiNiTy", -math.inf),
        ("1e999", math.inf),
        ("-1e999", -math.inf),
        ("9" * 400, math.inf),
    ],
)
def test_parse_float_returns_infinity_for_infinite_or_overflowing_text(
    text: str, expected: float
) -> None:
    assert parse_float(text) == expected


@pytest.mark.parametrize("text", ["nan", "NaN", "NAN", "+nan", "-nan"])
def test_parse_float_accepts_nan_in_any_case(text: str) -> None:
    value = parse_float(text)

    assert value is not None
    assert math.isnan(value)


@pytest.mark.parametrize(
    "text",
    [
        *NEVER_A_NUMBER,
        ".",
        "+.",
        "e3",
        ".e3",
        "1e",
        "1e+",
        "1e1.5",
        "1.2.3",
        "1d3",
        "infinit",
        "infinityy",
        "in",
        "nan(1)",
        " nan",
        "inf ",
        "nan\n",
        # Case-insensitive matching must stay ASCII: these fold to "i" under Unicode rules.
        "\u0131nf",
        "\u0130NF",
        "inf\u0131nity",
        "1e\u0663",
        "1.\u0665",
        "true",
    ],
)
def test_parse_float_rejects_other_forms(text: str) -> None:
    assert parse_float(text) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        ("True", True),
        ("1", True),
        ("false", False),
        ("FALSE", False),
        ("fAlSe", False),
        ("0", False),
    ],
)
def test_parse_bool_accepts_spec_values(text: str, expected: bool) -> None:
    assert parse_bool(text) is expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        " true",
        "true ",
        "true\n",
        "yes",
        "no",
        "t",
        "f",
        "01",
        "+1",
        "1.0",
        "2",
        "\u0661",
        "fal\u017fe",  # long s folds to "s" under Unicode case-insensitive matching
    ],
)
def test_parse_bool_rejects_other_values(text: str) -> None:
    assert parse_bool(text) is None


@pytest.mark.parametrize("text", ["", " ", " 1", "1_000", "\u0661", "NaN", "line\nbreak"])
def test_parse_value_accepts_any_string(text: str) -> None:
    assert parse_value(text, "string") == text


@pytest.mark.parametrize(
    ("text", "column_type", "expected"),
    [
        ("01", "int", 1),
        ("+.5", "float", 0.5),
        ("TRUE", "bool", True),
        ("0", "bool", False),
        ("1.5", "int", None),
        ("x", "float", None),
        ("yes", "bool", None),
    ],
)
def test_parse_value_uses_the_parser_of_the_column_type(
    text: str, column_type: ColumnType, expected: object
) -> None:
    value = parse_value(text, column_type)

    assert value == expected
    assert type(value) is type(expected)


@pytest.mark.parametrize(
    ("text", "tokens", "expected"),
    [
        ("", [""], True),
        (" ", [""], False),
        ("NA", [""], False),
        ("NA", ["NA", "null"], True),
        ("na", ["NA"], False),
        (" NA", ["NA"], False),
        ("", ["NA"], False),
        ("", [], False),
    ],
)
def test_is_null_matches_a_configured_token_exactly(
    text: str, tokens: list[str], expected: bool
) -> None:
    assert is_null(text, tokens) is expected


@pytest.fixture
def lowest_int_limit() -> Iterator[None]:
    """The strictest limit Python allows, as PYTHONINTMAXSTRDIGITS=640 would set."""
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(640)
    yield
    sys.set_int_max_str_digits(previous)


@pytest.mark.parametrize("digits", [640, 641, 4300])
@pytest.mark.parametrize("sign", ["", "+", "-"])
def test_parse_int_ignores_the_interpreter_digit_limit(
    lowest_int_limit: None, sign: str, digits: int
) -> None:
    expected = 10**digits - 1

    assert parse_int(sign + "9" * digits) == (-expected if sign == "-" else expected)


def test_parse_int_ignores_the_digit_limit_without_the_c_decimal_module() -> None:
    # Some builds ship only the pure-Python decimal module, which obeys the digit limit.
    script = (
        "import sys\n"
        "sys.modules['_decimal'] = None\n"
        "sys.set_int_max_str_digits(640)\n"
        "from ori.domain.values import parse_int\n"
        "assert parse_int('-' + '9' * 4300) == 1 - 10**4300\n"
    )

    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)

    assert done.returncode == 0, done.stderr


def test_parse_int_counts_leading_zeros_under_a_low_limit(lowest_int_limit: None) -> None:
    assert parse_int("0" * 4299 + "7") == 7
    assert parse_int("0" * 4300 + "7") is None
