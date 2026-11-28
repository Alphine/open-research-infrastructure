import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def load_benchmark() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "scripts" / "benchmark_csv.py"
    spec = importlib.util.spec_from_file_location("benchmark_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_benchmark_writes_the_requested_size_and_validates_it(tmp_path: Path) -> None:
    result = load_benchmark().measure(tmp_path, size_bytes=50_000, unique_key=True)

    assert 50_000 <= result.size_bytes < 51_000
    assert result.rows > 0
    assert result.valid
    assert result.seconds >= 0


def test_benchmark_leaves_no_file_behind(tmp_path: Path) -> None:
    load_benchmark().measure(tmp_path, size_bytes=1_000, unique_key=False)

    assert list(tmp_path.iterdir()) == []


def test_benchmark_prints_one_line_per_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_benchmark().main(["--size-mb", "1", "--directory", str(tmp_path)]) == 0

    assert [line.split(":")[0] for line in capsys.readouterr().out.splitlines()] == [
        "no key",
        "unique key",
    ]
