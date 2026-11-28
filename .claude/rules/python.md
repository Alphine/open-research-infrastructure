---
paths:
  - "src/**/*.py"
  - "scripts/**/*.py"
---

# Python rules

- Type every function; `mypy --strict` must pass. No `Any` or `# type: ignore` without a reason on the same line.
- Domain types are frozen dataclasses or Pydantic models with `extra="forbid"`, `strict=True`.
- Raise specific `OriError` subclasses. Map them to exit codes in one place (`cli/`). No bare `except`; never swallow errors.
- `pathlib.Path` for paths. `encoding="utf-8"` (or `utf-8-sig` for CSV input) and `newline=""` for CSV.
- Stream large files; never `read()` a whole CSV.
- Timestamps are timezone-aware UTC.
- Do not parse numbers with bare `int()` or `float()`; use the strict parsers (spec §3).
- Iterate in a defined order; never let set order reach output.
- Docstrings on public API only. Comments explain why.
