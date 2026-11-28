"""Time dataset validation on a generated CSV. A manual measurement, never a CI assertion."""

import argparse
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ori.application.validate_table import validate_dataset
from ori.domain.contracts import ColumnSpec, DatasetSpec

COLUMNS = 10
_BATCH = 1000


@dataclass(frozen=True)
class Measurement:
    size_bytes: int
    rows: int
    seconds: float
    valid: bool


def _write(path: Path, size_bytes: int) -> int:
    """Write whole rows until the file reaches ``size_bytes``; return the number of rows."""
    header = ",".join(["id", *(f"x{index}" for index in range(1, COLUMNS))]) + "\n"
    values = ",".join(f"{index}.12345" for index in range(1, COLUMNS))
    written = len(header)
    rows = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(header)
        while written < size_bytes:
            batch: list[str] = []
            while written < size_bytes and len(batch) < _BATCH:
                line = f"{rows},{values}\n"
                batch.append(line)
                written += len(line)
                rows += 1
            handle.writelines(batch)
    return rows


def measure(directory: Path, *, size_bytes: int, unique_key: bool) -> Measurement:
    """Generate a file in ``directory``, validate it once, and remove it."""
    columns = {"id": ColumnSpec(type="int")}
    columns.update({f"x{index}": ColumnSpec(type="float") for index in range(1, COLUMNS)})
    # An explicit null is refused by the model, so the key is set only when wanted.
    spec = DatasetSpec(path="benchmark.csv", columns=columns)
    if unique_key:
        spec = DatasetSpec(path="benchmark.csv", columns=columns, unique_key=("id",))
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        path = Path(folder) / "benchmark.csv"
        rows = _write(path, size_bytes)
        size = path.stat().st_size
        start = time.perf_counter()
        report = validate_dataset(path, spec)
        seconds = time.perf_counter() - start
    return Measurement(size, rows, seconds, report.valid)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mb", type=int, default=100)
    parser.add_argument("--directory", type=Path, default=Path(tempfile.gettempdir()))
    options = parser.parse_args(argv)
    for label, unique_key in (("no key", False), ("unique key", True)):
        result = measure(
            options.directory, size_bytes=options.size_mb * 1_000_000, unique_key=unique_key
        )
        print(
            f"{label}: {result.size_bytes / 1e6:.1f} MB, {result.rows} rows, "
            f"{COLUMNS} columns, {result.seconds:.1f} s, valid={result.valid}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
