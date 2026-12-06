"""No command opens a socket or imports a project module (spec section 7, SDD invariants)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

# Runs in its own interpreter: an audit hook cannot be removed again.
HARNESS = """\
import json, sys
from pathlib import Path

project = Path.cwd().resolve()
network = []

def watch(event, args):
    if event in {"socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo",
                 "socket.gethostbyname", "socket.sendto"}:
        network.append(event)

sys.addaudithook(watch)
from ori.cli.app import app

commands = json.loads(sys.argv[1])
sabotage = sys.argv[2]
codes = []
for command in commands:
    try:
        app(command, prog_name="ori")
    except SystemExit as stop:
        codes.append(stop.code)
if sabotage == "socket":
    import socket
    socket.socket().close()
if sabotage == "import":
    import train

imported = sorted(
    name for name, module in list(sys.modules.items())
    if getattr(module, "__file__", None) and Path(module.__file__).resolve().is_relative_to(project)
)
Path("result.json").write_text(
    json.dumps({"codes": codes, "network": network, "imported": imported}), encoding="utf-8"
)
"""

MANIFEST = """\
schema_version: "1.0"
project: {name: demo}
experiment: {name: baseline, entrypoint: "train:main"}
datasets:
  train:
    path: data.csv
    columns:
      id: {type: int}
submission:
  id_column: id
  columns:
    id: {type: int}
"""

COMMANDS = [
    ["version"],
    ["validate"],
    ["dataset", "validate", "--dataset", "train"],
    ["submission", "validate", "--file", "data.csv", "--config", "ori.yaml", "--json"],
    [
        "submission",
        "validate",
        "--file",
        "data.csv",
        "--config",
        "ori.yaml",
        "--reference",
        "data.csv",
    ],
    ["runs", "register", "--name", "first"],
    ["runs", "annotate", "latest", "--source", "board", "--metric", "score=0.5"],
    ["runs", "list"],
    ["runs", "show", "latest", "--history", "--json"],
    ["kaggle", "rank", "--board", "data.csv", "--score-column", "id", "--score", "1.5"],
    ["kaggle", "quota", "set", "--competition", "demo", "--daily", "3"],
    ["kaggle", "quota", "record", "--competition", "demo", "--file", "data.csv"],
    ["kaggle", "quota", "status", "--competition", "demo"],
    ["kaggle", "quota", "check", "--competition", "demo", "--file", "other.csv"],
    [
        "kaggle",
        "simulate",
        "--file",
        "data.csv",
        "--sample",
        "data.csv",
        "--config",
        "ori.yaml",
        "--competition",
        "demo",
    ],
]


def observe(folder: Path, sabotage: str = "none") -> dict[str, list[object]]:
    (folder / "ori.yaml").write_text(MANIFEST, encoding="utf-8")
    (folder / "data.csv").write_text("id\n1\n2\n", encoding="utf-8")
    (folder / "other.csv").write_text("id\n3\n", encoding="utf-8")
    (folder / "train.py").write_text("def main():\n    pass\n", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", HARNESS, json.dumps(COMMANDS), sabotage],
        cwd=folder,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    seen: dict[str, list[object]] = json.loads((folder / "result.json").read_text("utf-8"))
    return seen


def test_no_command_opens_a_socket_or_imports_a_project_module(tmp_path: Path) -> None:
    seen = observe(tmp_path)

    assert seen == {"codes": [0] * len(COMMANDS), "network": [], "imported": []}


@pytest.mark.parametrize(("sabotage", "key"), [("socket", "network"), ("import", "imported")])
def test_the_watch_notices_a_violation(tmp_path: Path, sabotage: str, key: str) -> None:
    assert observe(tmp_path, sabotage)[key]
