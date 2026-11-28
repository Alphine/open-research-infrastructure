import platform
import subprocess
import sys

from typer.testing import CliRunner

import ori
from ori.cli.app import app


def test_version_reports_package_python_and_platform() -> None:
    result = CliRunner().invoke(app, ["version"])

    assert result.exit_code == 0
    assert result.stdout.splitlines() == [
        f"ori {ori.__version__}",
        f"Python {platform.python_version()}",
        f"Platform {platform.platform()}",
    ]


def test_module_invocation_runs_the_cli() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "ori", "version"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.startswith(f"ori {ori.__version__}")


def test_unknown_command_exits_with_usage_code() -> None:
    result = CliRunner().invoke(app, ["no-such-command"])

    assert result.exit_code == 2
