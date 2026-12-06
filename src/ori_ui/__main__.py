"""Start the front end: ``python -m ori_ui``."""

import importlib.util
import subprocess
import sys
from pathlib import Path


def main() -> int:
    """Run Streamlit on this computer only, with usage statistics off."""
    if importlib.util.find_spec("streamlit") is None:
        print(
            "Error: Streamlit is not installed. "
            "Run: pip install 'open-research-infrastructure[ui]'",
            file=sys.stderr,
        )
        return 2
    page = Path(__file__).with_name("app.py")
    command = [
        sys.executable, "-m", "streamlit", "run", str(page),
        "--server.address", "127.0.0.1",
        "--browser.gatherUsageStats", "false",
    ]  # fmt: skip
    return subprocess.run(command, check=False).returncode  # noqa: S603 - fixed list, no shell


if __name__ == "__main__":
    sys.exit(main())
