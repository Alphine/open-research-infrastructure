# ORI 0.2 design: three features for Kaggle research

Date: 2026-11-29. Status: **draft, waiting for approval**. Nothing here is built.

## Why

A solo competitor keeps many submissions and cannot easily answer: which of my scores held up, which
file produced a score, and how different are two submissions. 0.1 records scores but shows them one
run at a time and keeps no link to any file.

## Goals and limits

Goals: (1) see all scores side by side, (2) tie a run to the exact files, (3) measure how two
prediction files differ. Useful for Kaggle competitions in general, not one competition.

Non-goals: `ori run`, statistical tests, charts, Kaggle API, copying or storing files.

Anti-goals: a table that looks like a verified comparison; any change to a 0.1 record; a new
dependency; network access; running project code.

Constraints: Python 3.11+, only `typer`, `pydantic`, `pyyaml`; Linux, macOS, Windows; exit codes as in
0.1; `--json` prints one document; one writer at a time; `domain/` imports no outer layer.

## Approaches

| Approach | Trade-off |
| --- | --- |
| **Three small commands on the 0.1 store (chosen)** | Usable at once, no provenance beyond file hashes |
| SDD order: `ori run` first, then `compare` | Better provenance, but useless for runs executed on Kaggle, and much more work |
| An example script outside ORI that builds the table | Cheapest, but ORI gains nothing and every user rewrites it |

Chosen by the user on 2026-11-29. It reorders SDD §13: these become 0.2 "Compare notes"; "Record"
moves to 0.3 and the full "Compare" (comparability checks, reports) to 0.4.

## Build order

One release, 0.2.0. Each feature is complete on its own: compare, then files, then diff.

## 1. `ori runs compare`

```text
ori runs compare [--metric [SOURCE:]NAME]... [--sort [SOURCE:]NAME [--ascending]]
                 [--gap [SOURCE:]NAME [SOURCE:]NAME] [--runs-dir PATH] [--json]
```

```text
run                      name           kaggle:public_score  kaggle:private_score  gap
20260101T000000Z-aaaaaa  baseline       0.81                 0.79                  0.02
20260102T000000Z-bbbbbb  more features  0.84                 -                     -
Self-reported values. ORI does not check that runs used the same data or metric.
```

- One row per run, every run. A column is one (source, name), holding its current value.
- Without `--metric`, all (source, name) pairs are columns, sorted by that pair. With it, only those,
  in the order given.
- `SOURCE:` is split at the last `:` (metric names have none). A bare name is accepted when exactly one
  source has it. Unknown or ambiguous is exit 2.
- Order is newest first. `--sort` orders by that value, highest first; `--ascending` reverses. ORI does
  not know whether higher is better. Runs without the value come last, newest first. Ties: newest first.
- `--gap A B` adds a column `A − B`, empty when either is missing or the result is not finite. It may
  cross sources (for example a local CV score against a leaderboard score), and A and B need not be
  among the shown columns.
- `--metric` may be repeated; naming one column twice is exit 2. Other options are given once.
- Text values use up to 10 significant digits; JSON holds the stored numbers.
- No runs: nothing is printed (`--json`: empty list), exit 0, even with `--metric`.
- Skipped runs warn on stderr as in `list`. An unreadable annotation line: print the table from the
  readable lines, report the line on stderr, exit 5.
- `--ascending` without `--sort` is exit 2.
- JSON: `schema_version`, `provenance: "self-reported"`, `columns` (source, name), `runs` (run_id, name,
  registered_at, values in column order with null for missing, gap).

## 2. `ori runs register --file PATH`

```text
ori runs register --name TEXT [--note TEXT] [--file PATH]...
```

- Up to 20 files (`--file` may be repeated). Each must be a readable regular file with a base name of
  1–255 characters and no control characters, else exit 2 and no run is created.
- For each, record base name (not the full path), size in bytes, and SHA-256, read in chunks. No size
  limit. Contents are never copied.
- Stored in a new `<run-id>/files.json` (`schema_version "1.0"`, `files: [{name, size, sha256}]`, in the
  order given), written atomically **before** `run.json`. A failure leaves no run. `run.json` is
  unchanged, so ORI 0.1 still reads these runs and ignores the file list.
- If a recorded SHA-256 already appears in another run, warn on stderr with up to 5 run IDs, and save.
- `runs show` lists the files under "Files (hashed by ORI; contents not copied)" and then drops
  `artifacts` from its "Not captured" line. `--json` adds `files`; `run` stays as stored.
- A corrupt or oversized (over 64 KiB) `files.json`: `show` prints the rest, exit 5.
- Publish a JSON Schema for `files.json`.

## 3. `ori submission diff A B --id-column NAME`

```text
rows: 1000 in both, 0 only in A, 0 only in B
column      changed  mean |diff|  max |diff|  correlation
prediction  212      0.0134       0.31        0.987
```

- No contract needed. Comma-delimited CSV with a header, read with the 0.1 CSV rules and limits.
- IDs compare as exact text. An empty or repeated ID in either file is an error (exit 3), as are a
  missing file, a missing ID column, CSV format errors, a row with the wrong field count, and no
  shared value column. Reuse the 0.1 issue codes.
- Rows are matched by ID, so order does not matter. Columns present in only one file are named, not
  compared.
- A column is numeric when every non-empty value in both files is a finite float (0.1 float rules).
  Then `0.5` equals `0.50`, and mean and max absolute difference (A against B) and Pearson correlation
  cover the rows where both values are non-empty. Otherwise values compare as text and only `changed`
  is shown.
- `changed` counts shared rows whose values differ; empty against non-empty differs.
- Correlation is empty with fewer than two rows or a constant column. Statistics that overflow are
  empty.
- Differences are not errors: exit 0. On a data error, standard output is empty (also with `--json`);
  standard error names the file, issue code, column, and row numbers.
- Memory grows with rows times columns; say so in the README.
- JSON: `schema_version`, `kind: "submission_diff"`, `rows` (both, only_a, only_b), `columns` (name,
  numeric, changed, mean_abs_diff, max_abs_diff, correlation), `only_in_a`, `only_in_b` (column names).

## Left to the builder

Module layout, text table spacing, message wording. Control characters in names, sources, file names,
and headers are stripped before printing.

## Before building

Write `docs/specs/0.2.md` and `docs/tasks/0.2.md` from this design, and update SDD §13 and the release
line in `CLAUDE.md`. Tests come first, from the spec; no 0.1 test changes.
