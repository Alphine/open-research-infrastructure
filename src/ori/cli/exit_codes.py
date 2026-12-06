"""The one place where outcomes become exit codes (spec section 2)."""

import os
import sys
import traceback
from collections.abc import Sequence
from contextlib import suppress
from enum import IntEnum
from typing import Any, NoReturn

from typer.core import TyperGroup

from ori.cli.output import discard, emit, is_closed_pipe
from ori.domain.errors import DataError, InputError, RunStoreError


class ExitCode(IntEnum):
    """Exit codes of ORI."""

    OK = 0
    UNEXPECTED = 1
    INPUT = 2
    INVALID_DATA = 3
    RUN_STORE = 5


def _drop_unwritable_stdout() -> bool:
    """Discard stdout if what it holds cannot be written, and say whether it did.

    Left alone, Python would try again at exit, print about it, and replace the exit code.
    """
    if sys.stdout is None:
        return False
    try:
        sys.stdout.flush()
    except OSError:
        discard(sys.stdout)
        return True
    return False


def _report(error: Exception) -> ExitCode:
    """Print what the user needs to know about ``error`` and return its exit code."""
    if isinstance(error, InputError):
        first, *rest = error.lines
        emit([f"Error: {first}", *rest], err=True)
        return ExitCode.INPUT
    if isinstance(error, RunStoreError):
        emit([f"Error: {error}"], err=True)
        return ExitCode.RUN_STORE
    if isinstance(error, DataError):
        emit([f"Error: {error}"], err=True)
        return ExitCode.INVALID_DATA

    # Usage errors of the argument parser. Matched by shape: Typer may bundle its own click.
    format_message = getattr(error, "format_message", None)
    if callable(format_message):
        message = str(format_message())
        if type(error).__name__ == "NoArgsIsHelpError":
            emit(message.splitlines(), err=True)
            return ExitCode.INPUT
        # Some parser errors carry no context; the hint then names the root command.
        context = getattr(error, "ctx", None)
        lines = [] if context is None else str(context.get_usage()).splitlines()
        command = "ori" if context is None else context.command_path
        lines.append(f"Try '{command} --help' for help.")
        emit([*lines, f"Error: {message}"], err=True)
        return ExitCode.INPUT

    if isinstance(error, OSError):
        dropped = _drop_unwritable_stdout()
        # Help text written to a closed pipe: there is no one to tell.
        if dropped and is_closed_pipe(error):
            return ExitCode.UNEXPECTED
    if os.environ.get("ORI_DEBUG") == "1":
        emit("".join(traceback.format_exception(error)).splitlines(), err=True)
    else:
        # Only the type: the message of an unforeseen error may hold anything.
        name = type(error).__name__
        emit([f"Error: unexpected {name}. Set ORI_DEBUG=1 for the traceback."], err=True)
    return ExitCode.UNEXPECTED


class OriGroup(TyperGroup):
    """The root command: every way out of ORI passes through ``main``."""

    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        windows_expand_args: bool = True,
        **extra: Any,  # Any: passed through to the argument parser
    ) -> NoReturn:
        """Run the command line and exit. The last two flags of the base class are fixed."""
        try:
            # Not standalone, so that errors arrive here. No expansion of arguments on Windows:
            # it would read "a[1].csv" as a pattern and replace "$NAME" from the environment.
            result = super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=False,
                windows_expand_args=False,
                **extra,
            )
            code = result if isinstance(result, int) else ExitCode.OK
        except Exception as error:
            code = ExitCode.UNEXPECTED
            # If even the error cannot be written, the exit code is all that is left.
            with suppress(OSError):
                code = _report(error)
        sys.exit(code)
