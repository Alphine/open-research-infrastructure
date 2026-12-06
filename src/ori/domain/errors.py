"""Errors that ORI raises on purpose. ``cli/`` maps them to exit codes (spec section 2).

Problems in validated data are not errors here; they are issues in a report.
"""

from collections.abc import Sequence


class OriError(Exception):
    """Base class of every expected ORI failure."""


class InputError(OriError):
    """Bad arguments, a missing or invalid manifest or contract, or an unknown dataset or run.

    ``details`` are further lines of the message. They are kept apart so that text from a file
    cannot pass itself off as a line of its own when printed.
    """

    def __init__(self, message: str, details: Sequence[str] = ()) -> None:
        super().__init__("\n  ".join([message, *details]))
        self.lines = (message, *(f"  {detail}" for detail in details))


class UnknownColumnError(InputError):
    """A named column that no run has."""


class RunStoreError(OriError):
    """The run store cannot be read or written, or a record is corrupt."""


class DataError(OriError):
    """A file the user supplied has errors that stop the command (exit code 3).

    ``code`` is a stable issue code; the message never holds file content.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
