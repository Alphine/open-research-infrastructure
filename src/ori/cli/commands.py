"""The command class every ORI command uses."""

from typing import Annotated, Any

import typer
from typer.core import TyperCommand

JsonOption = Annotated[bool, typer.Option("--json", help="Print one JSON document.")]


class OriCommand(TyperCommand):
    """A command that refuses an option given twice, instead of keeping only the last value.

    An option declared as a list (``list[str]``) is meant to repeat and is accepted.
    """

    def parse_args(
        self,
        ctx: Any,  # Any: the context class of whichever click Typer bundles
        args: list[str],
    ) -> list[str]:
        """Check how often each option occurs, then parse as usual."""
        # The parser keeps one entry per occurrence; the parsed values keep only the last.
        _, _, order = self.make_parser(ctx).parse_args(args=list(args))
        seen: set[str | None] = set()
        for parameter in order:
            if parameter.param_type_name != "option" or parameter.multiple:
                continue
            if parameter.name in seen:
                ctx.fail(f"Option '{parameter.opts[0]}' was given more than once.")
            seen.add(parameter.name)
        return super().parse_args(ctx, args)
