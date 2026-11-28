# Status

Next: decide the open nullable-ID finding. T1-T9 built, final review done. 0.1 is NOT done: see §7 below.

## Spec §7 evidence (2026-11-28)
- Journeys A and C e2e pass in CI: Linux, macOS, Windows, Python 3.11 and 3.x (run 46153096820, `e376722`).
- Every issue code and exit code has a test: each of 17 codes appears in `tests/`; exits 0,1,2,3,5 asserted.
- Socket / project-import test: `tests/e2e/test_isolation.py`, with two controls that prove it notices.
- README: commands, limits, single writer, not tamper-proof. Its examples were run via `python -m ori`.
- `check.py` 4 gates PASS; locally pytest 1257 passed, 7 skipped.
- 100 MB, 10 columns: 13.7 s, 15.9 s with unique key (Ryzen 5 PRO 5650U). SDD target < 10 s is missed.
- Wheel builds in CI. Not verified: installing that wheel or `pip install .`.

## Open
- Fixed: network and device dataset paths in a manifest are refused (spec §4). Links and mapped drives are not
  followed or checked.
- Minor: with `--reference`, extra rows with an allowed null ID are VALID. Fixing it contradicts
  `test_null_submission_ids_are_left_out_of_the_set`; needs the user's decision.
- Fixed: slow corrupt `external.jsonl`; `latest` when all runs are corrupt; sdist excludes agent folders (not built).
- ID/key memory grows about 110 B per row.
- User to confirm the build agents' "Rulings" (`.superpowers/sdd/task-*-report.md`, local only).
- Public: github.com/Alphine/open-research-infrastructure. GitHub private vulnerability reporting still to be
  enabled.
- Ruff excludes `*.md`, and scans the snapshot copies under `.superpowers/`.

## Machine constraints
- Venv: `~/.venvs/ori` (the repo is inside OneDrive).
- Do not launch `ori.exe` (Avast sandbox hang; `../AUDIT_ORI_FREEZE.md`). Use `python -m ori`.
- Set `PYTEST_DEBUG_TEMPROOT` to a fresh folder (stale pytest temp link). Ask before using subagents.
