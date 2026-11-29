# ORI — Open Research Infrastructure

Local-first Python library and CLI: validate CSV files, record runs and externally observed scores, compare safely.
Released: **0.1.0**. In progress: **0.2**. Python 3.11+. Package `src/ori`.

## Sources of truth (highest first)

1. `docs/specs/0.2.md`, then `docs/specs/0.1.md` — exact behavior; 0.2 adds to 0.1
2. `docs/tasks/0.2.md` — order of work and done criteria
3. `docs/SDD.md` — product design. Long: search headings, read only the section you need. Never read it whole.

If they conflict or are silent on observable behavior, stop and ask. Do not invent behavior.

## Commands

- Setup: `python -m venv .venv`, then `.venv/Scripts/python -m pip install -e ".[dev]"` (POSIX: `.venv/bin/python`)
- All gates: `python scripts/check.py` (exists after task T1; run it with the venv Python)
- One test: `python -m pytest tests/unit/test_x.py::test_name -q`

## Workflow

Start each session by reading `docs/STATUS.md`. One task per session.

1. Read the task and only the spec sections it lists.
2. Write failing tests from the spec, including the error cases. Run them and see them fail for the expected reason.
3. Write the smallest code that passes.
4. Run `python scripts/check.py`. Fix causes, not symptoms.
5. Ask the `reviewer` subagent to review the diff. Fix confirmed findings.
6. Update `docs/STATUS.md`. Commit only if the user asked.

A bug: reproduce it with a failing test first, find the root cause, then fix.

## Invariants (a violation is a bug even if tests pass)

- Only `ori run` (0.3) may import or execute project code. Nothing in 0.1 or 0.2 does.
- No network access and no telemetry in `src/ori`.
- No `eval`, `exec`, `pickle`, `yaml.load`, or `shell=True`.
- `domain/` imports neither `cli/`, `application/`, nor `infrastructure/`.
- Persisted JSON carries `schema_version` and is written atomically. `external.jsonl` is append-only.
- Same input gives the same issue codes, order, and exit code.
- Every user-supplied identifier used in a path is validated first.
- All file I/O states its encoding.

## Never

- Weaken, skip, or delete a test or a lint/type rule to get green. If a test is wrong, say why and ask.
- Add a runtime dependency (allowed: `typer`, `pydantic`, `pyyaml`) without asking.
- Add features, flags, or abstractions the spec does not require.
- Push, publish, tag, or create a release.
- Claim something works without having run it. Report failures with their output.

## Saving context

- Search before reading; read line ranges, not whole large files.
- Do not reread a file you just edited.
- Do not paste long command output; quote the failing lines.
- Work inline. Use a subagent only for the review step.
- Keep `docs/STATUS.md` under 30 lines.
