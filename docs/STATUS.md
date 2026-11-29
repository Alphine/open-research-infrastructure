# Status

0.1.0 is released as tag `v0.1.0` (not on PyPI). Next: settle the open items below. The spec §7 criteria are
met; SDD §13 pilot: past submissions registered with `ori runs`, records kept outside the repo.

## Spec §7 evidence (2026-11-28)
- Journeys A and C e2e pass in CI: Linux, macOS, Windows, Python 3.11 and 3.x (run 46162045845, `84bd0d8`).
- Every issue code and exit code has a test: each of 17 codes appears in `tests/`; exits 0,1,2,3,5 asserted.
- Socket / project-import test: `tests/e2e/test_isolation.py`, with two controls that prove it notices.
- README: commands, limits, single writer, not tamper-proof. Its examples were run via `python -m ori`.
- `check.py` 4 gates PASS; locally pytest 1257 passed, 7 skipped.
- 100 MB, 10 columns: 13.7 s, 15.9 s with unique key (Ryzen 5 PRO 5650U). SDD target < 10 s is missed. ID/key memory: ~110 B/row.
- Local wheel (0.1.0.dev0) installed in a clean venv (Windows, 3.13); README examples ran via `python -m ori`.
  `pip install .` from tag `v0.1.0` worked (Windows, 3.13). Not verified: the installed `ori` launcher.

## Open
- Fixed: manifest network/device dataset paths are refused (spec §4); links and mapped drives are not checked.
- Minor: with `--reference`, extra rows with an allowed null ID are VALID. Fixing it contradicts
  `test_null_submission_ids_are_left_out_of_the_set`; needs the user's decision.
- Fixed: slow corrupt `external.jsonl`; `latest` when all runs are corrupt; built sdist has no `.claude` or
  `.superpowers` (it does include `CLAUDE.md`, `AGENT_KIT.md`, `docs/`).
- User to confirm the build agents' "Rulings" (`.superpowers/sdd/task-*-report.md`, local only).
- Public: github.com/Alphine/open-research-infrastructure; private vulnerability reporting is enabled.
  Ruff excludes `*.md`, and scans the snapshot copies under `.superpowers/`.

## Machine constraints
- Venv: `~/.venvs/ori` (the repo is inside OneDrive).
- Do not launch `ori.exe` (Avast sandbox hang; `../AUDIT_ORI_FREEZE.md`). Use `python -m ori`.
- Set `PYTEST_DEBUG_TEMPROOT` to a fresh folder (stale pytest temp link). Ask before using subagents.
