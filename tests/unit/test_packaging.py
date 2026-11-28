import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_source_distribution_leaves_out_local_agent_folders() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    excluded = project["tool"]["hatch"]["build"]["targets"]["sdist"]["exclude"]

    assert {"/.claude", "/.superpowers"} <= set(excluded)
