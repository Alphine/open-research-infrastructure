# Changelog

## Unreleased

## 0.2.0 - 2026-12-07

- Action: a sticky pull request comment with the summary (updated in place on each push), step outputs (`valid`, `errors`, `warnings`, `check-run-id`), and a "What to do next" list for invalid files.
- Repository: issue forms, a pull request template, Dependabot for Actions and pip, and CODEOWNERS.
- ori_ui: one form (all boxes are read together on Simulate), grouped inputs with help text, bordered result cards, and a "What to do next" panel with plain-language recommendations (pacing advice only, not a prediction of the private score).

- `ori kaggle rank`: estimate a rank from a leaderboard CSV you downloaded and a score you give or
  recorded in a run. An estimate against a public snapshot, not the private score.
- `ori kaggle quota set|record|status|check`: a local ledger of the submissions you say you made,
  with the daily limit (UTC), the total, the end date, a pacing suggestion, and duplicate detection
  by SHA-256.
- `ori kaggle simulate`: validate against the sample submission, then check quota, duplicates, and
  rank. Writes nothing.
- `python -m ori_ui`: a local Streamlit page over these commands. Optional extra `[ui]`.
- ORI still never contacts Kaggle.
- GitHub Action (`action.yml`): validates submission CSV files in a workflow and publishes a Check
  Run with annotations and a step summary. The code is in `scripts/ori_check_run.py` and is not part of the `ori`
  package; `ori` itself still makes no network requests. See `docs/github-action.md`.

## 0.1.0 - 2026-11-29

First release.

- `ori validate`, `ori dataset validate`, `ori submission validate`, with human and JSON reports.
- Strict, streaming CSV checks against a YAML manifest or a standalone submission contract.
- `ori runs register`, `annotate`, `list`, `show` for runs executed elsewhere and their scores.
- JSON Schemas for the manifest, validation report, run record, and annotation.
- A manifest may not name a network or device path for a dataset.

Known limits: see "Limits" and "What the records are not" in the README.
