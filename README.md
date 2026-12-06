# Open Research Infrastructure

Check your submission files, record what produced each score, and compare runs
without fooling yourself. Local, file-based, no account.

**Live demo: [basyid.dev/ori](https://basyid.dev/ori/)**: check a submission and dry-run a Kaggle
submission in your browser with the real CLI. Nothing is stored.

**Status:** 0.2.0. It validates CSV files and records runs and external scores.
See CHANGELOG.md for what each release adds. CI tests Python 3.11 and the newest 3.x on Linux, macOS,
and Windows.

ORI needs Python 3.11 or newer. It makes no network requests of its own and never imports your project
code. A manifest may not name a network or device path: a dataset `path` starting with two slashes or
backslashes is refused. A network path you give as an argument is opened like any other file. This check
reads only the text of the path; it does not follow links or mapped drives, so be careful with a project
you did not make.

## Install from a checkout

```bash
python -m pip install .
```

`ori` and `python -m ori` run the same program.

## Check a submission

Save this as `contract.yaml`:

```yaml
schema_version: "1.0"
submission:
  id_column: id
  columns:
    id: {type: int}
    prediction: {type: float, min: 0, max: 1}
  rows: {exact: 3}
```

and this as `submission.csv`:

```csv
id,prediction
1,0.2
2,0.4
3,1
```

```bash
ori submission validate --file submission.csv --contract contract.yaml
```

## Record a run and its score

```bash
ori runs register --name "notebook v3" --note "new features"
ori runs annotate latest --source kaggle --metric public_score=0.81
ori runs show latest
```

Records are kept in `./ori-runs`. A correction is a new annotation: the last value of each
(source, metric) is the current one, and `ori runs show latest --history` shows them all.

## Kaggle: dry run, rank estimate, quota

ORI never contacts Kaggle. It works on files you give it and on what you tell it.

```bash
ori kaggle quota set --competition titanic --daily 5 --total 100 --ends-at 2027-01-31T00:00:00+00:00
ori kaggle simulate --file sub.csv --sample sample_submission.csv --contract contract.yaml --competition titanic --board leaderboard.csv --score 0.81
ori kaggle quota record --competition titanic --file sub.csv --score 0.81   # after you submit
ori kaggle quota status --competition titanic
```

- `simulate` validates the file against your contract and the sample's IDs, then shows quota,
  a warning if the same file content was already recorded, and an estimated rank. It writes nothing.
- The rank is an **estimate against a public snapshot** (the CSV you downloaded). It is not the
  private score, and ORI does not check that your score used the competition metric. A local CV
  score is not comparable with a leaderboard score.
- The quota ledger holds only what you record. It counts per UTC day (resets at 00:00 UTC). Check
  the competition page for its real limit. `--failed` records a submission that did not use quota.
- `python -m ori_ui` opens a local page with the same cards (needs `pip install ".[ui]"`). It runs
  only `python -m ori ... --json` and listens on 127.0.0.1.

## Commands

| Command | Arguments |
| --- | --- |
| `ori version` | |
| `ori validate` | `[--config ori.yaml]`: checks the manifest, reads no data |
| `ori dataset validate` | `--dataset NAME [--config ori.yaml]` |
| `ori submission validate` | `--file PATH (--contract PATH \| --config PATH) [--reference PATH]` |
| `ori runs register` | `--name TEXT [--note TEXT]` |
| `ori runs annotate` | `RUN --source TEXT [--metric NAME=VALUE]... [--observed-at ISO8601] [--note TEXT]` |
| `ori runs list` | |
| `ori runs show` | `RUN [--history]` |
| `ori kaggle rank` | `--board PATH (--score VALUE \| --run RUN --metric [SOURCE:]NAME) [--direction higher\|lower] [--score-column NAME]` |
| `ori kaggle simulate` | `--file PATH --sample PATH (--contract PATH \| --config PATH) [--board PATH ...] [--competition SLUG]` |
| `ori kaggle quota set\|record\|status\|check` | `--competition SLUG ...`; see the spec |

All except `version` accept `--json`. `runs` commands accept `--runs-dir PATH`. `RUN` is a run ID
or `latest`. Giving an option twice is an error, except `--metric`.

With `--json`, standard output holds one JSON document. On an error it is empty and the message is
on standard error.

| Exit code | Meaning |
| ---: | --- |
| 0 | Success, warnings allowed |
| 1 | Unexpected error; set `ORI_DEBUG=1` for the traceback |
| 2 | Bad arguments, missing or invalid manifest or contract, unknown dataset or run |
| 3 | The validated data has errors, or the data file is missing |
| 5 | The run store cannot be read or written, or a record is corrupt |
| 130 | Interrupted with Ctrl+C |

## Files and values

- A manifest or contract is YAML with `schema_version: "1.0"`. Duplicate keys, anchors, aliases,
  tags, and unknown fields are errors. Write exponents as `1.0e-5`: YAML reads `1e-5` as text.
  The schema is in [`schemas/`](schemas/).
- CSV is UTF-8, with or without a byte order mark, and needs a header. Quoting is strict: a `"`
  inside an unquoted field is an error.
- Numbers take no surrounding spaces, underscores, or non-ASCII digits. Booleans are `true`,
  `false`, `1`, `0`.
- Extra columns are a warning in a dataset and an error in a submission.
- With `--reference`, rows with an empty ID in a `nullable` ID column are not compared with it.
- `require_order` needs `--reference`, and order is not checked when IDs repeat, even where the
  contract only warns about or allows duplicates.

## Limits

| What | Limit |
| --- | --- |
| Manifest or contract | 1 MiB |
| CSV file | 1 GiB |
| CSV field | 1 MiB |
| CSV row | 8 Mi characters |
| Digits in an integer | 4300 |
| `name`, `source` | 200 characters |
| `note` | 2000 characters |
| `run.json` | 64 KiB |
| One annotation | 1 MiB |
| `external.jsonl` | 16 MiB |

- A report lists at most 20 row numbers per issue; `count` is the total.
- **Memory grows with the number of rows** when a `unique_key` or ID column is checked, roughly
  110 bytes per row. A very large file can need several gigabytes.
- Speed: a generated 100 MB file with 10 columns took about 14 s, or 16 s with a unique key, on an
  AMD Ryzen 5 PRO 5650U laptop. Measure yours with `python scripts/benchmark_csv.py`.

## What the records are not

- **One writer at a time.** Do not run two `ori runs` commands that write to the same directory at
  once.
- **Not tamper-proof.** Records are plain files that anyone with access can edit or delete.
- Everything in an annotation is **self-reported**. ORI does not check it.
- A registered run captures no parameters, seed, code, datasets, environment, or artifacts.
- Do not put secrets in names or notes. ORI warns about a few common prefixes and saves anyway.

## Web demo

[basyid.dev/ori](https://basyid.dev/ori/) is a light front end (plain HTML, CSS and JavaScript, no build)
for two commands: `ori submission validate` and `ori kaggle simulate`. The page sends what you paste to a
small PHP endpoint that runs `python -m ori ... --json` in a temporary folder, returns the JSON, and deletes
the folder. Quota and run history are not in the demo because they keep state. Source, limits and install
steps: [`web/`](web/README.md). The Streamlit page (`python -m ori_ui`) remains the local front end; it reads
paths on its own machine, so do not expose it on a public server.

## GitHub Action

Check submission files in a pull request and see failing rows as annotations in a Check Run. Setup,
inputs, and permissions are in [`docs/github-action.md`](docs/github-action.md).

## Development

```bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"   # Windows: .venv\Scripts\python
.venv/bin/python scripts/check.py
```

Schemas are regenerated with `scripts/generate_schemas.py`. The test that starts the installed
`ori` launcher runs only when `CI` is set.

License: Apache-2.0.
