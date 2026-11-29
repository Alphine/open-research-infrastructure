# Open Research Infrastructure (ORI) — Software Design Document

**Version:** 1.1 (revises 1.0)\
**Status:** Proposed MVP specification. Nothing described here is implemented.\
**Date:** 27 November 2026\
**License (proposed):** Apache-2.0\
**Repository name (proposed):** `open-research-infrastructure`\
**Language:** Python 3.11+

---

## 1. Summary

ORI is a small, local-first Python library and CLI that answers three questions about an ML experiment:

1. **Is the input and output valid?** Dataset and prediction files are checked against declared contracts.
2. **What exactly produced this number?** Each run records configuration, code, data, and environment.
3. **Can these two numbers be compared?** Comparison refuses mismatched definitions or data and shows run-to-run spread.

It also records **results produced elsewhere**, such as a competition leaderboard score, next to the run that produced the submission.

### 1.1 Motivating case

After a competition, an author often reconstructs a write-up from memory, notebook version names, and a submissions page. Typical failures: one score attributed to two techniques; several changes made in one run and later credited to one of them; differences smaller than rerun noise presented as findings; ranks that no longer match the final leaderboard. ORI aims to make these mistakes visible while the work is happening.

### 1.2 Principles

1. **Honest records.** Say what was captured and what was not. Never imply more reproducibility than the record supports.
2. **Local-first.** No account, service, or network needed. No telemetry.
3. **Explicit.** No automatic transformation, submission, or upload.
4. **Small core.** No ML framework dependency.
5. **Adoptable in parts.** Validators work without run tracking.

## 2. Positioning

| Need | Existing options | Where ORI differs |
| --- | --- | --- |
| Experiment tracking | MLflow (can run locally), Weights & Biases | Not a differentiator by itself. ORI is smaller, file-based, and has no server or UI. |
| Data and pipeline versioning | DVC | ORI only records checksums; it does not version data. |
| Data validation | pandera, Great Expectations, Frictionless | ORI covers a narrow CSV contract with submission-specific checks. |
| **Linking local runs to external scores, with comparability checks** | Usually done by hand | **Primary wedge** |

This table reflects general knowledge and must be checked against current releases before publication.

**Validate before building.** Describe the wedge to at least five potential users and ask how they solve it today. If most are satisfied with an existing tool, ship ORI as a plugin or helper for that tool instead of a standalone framework.

## 3. Scope

**Primary user for 0.x:** a solo competitor or researcher working in notebooks and local Python. Teams, educators, and maintainers are secondary.

**Goals**

- Validate CSV datasets and prediction files against declared contracts.
- Record runs with enough provenance to explain them later.
- Record external results against runs.
- Compare runs safely and produce Markdown and JSON reports.
- Work in Kaggle notebooks, including without internet access.

**Non-goals for MVP:** hosted service, dashboard, model registry or serving, distributed execution, data versioning, automatic scraping or submission, bit-for-bit reproducibility, autonomous agents, sandboxing of user code.

## 4. User journeys

**A. Check a submission (no project needed).** Write a contract file → `ori submission validate --file submission.csv --contract contract.yaml` → read errors → fix → rerun.

**B. Track an experiment.** `ori init` → edit `ori.yaml` and the entry point → `ori validate` → `ori run -p test_size=0.3` → `ori runs show latest`.

**C. Record an outcome (no project or manifest needed).** Submit manually on the platform → `ori runs register --name "notebook v3"` (optionally `--note "what changed"`; prints a run ID; skip if ORI executed the run) → `ori runs annotate <run-id> --source kaggle --metric public_score=0.81` → later add `private_score` → `ori runs show <run-id>`. Without a manifest, records go to `./ori-runs`, or to `--runs-dir`.

**D. Compare and report.** `ori compare --metric accuracy --runs latest:5` → `ori report --run <run-id>`.

**E. Choose between submissions (0.2).** `ori runs register --name "v1" --file submission.csv` → `ori runs annotate latest --source kaggle --metric public_score=0.81` → repeat for `v2` → `ori runs compare --sort public_score` → `ori submission diff v1.csv v2.csv --id-column id`.

## 5. Functional requirements

**P0:** required for 1.0. **P1:** after 1.0 or as capacity allows. **P2:** future. IDs from v1.0 are preserved; new IDs are marked ★.

### 5.1 Project and manifest

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-001 | `ori init` creates a project with a sample manifest and entry point. | P0 |
| FR-002 | The generated manifest passes `ori validate`. | P0 |
| FR-003 | Project name and directory are configurable. | P0 |
| FR-004 | `ori init` never overwrites existing files. | P0 |
| FR-005 | Project templates for common task types. | P1 |
| FR-010 | Versioned YAML manifest. TOML is not supported in MVP. | P0 |
| FR-011 | Manifest declares name, entry point, parameters, metrics, datasets, contracts, and output directory. | P0 |
| FR-012 | Unknown fields and duplicate keys are errors, reported with their location. | P0 |
| FR-013 | The schema is versioned, documented, and published as JSON Schema. | P0 |
| FR-014 | Migration guidance on schema changes. | P1 |

### 5.2 Dataset and prediction validation

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-020 | Check existence, format, encoding, and readability. | P0 |
| FR-021 | CSV in MVP. | P0 |
| FR-022 | Check required columns and declared types (`string`, `int`, `float`, `bool`). | P0 |
| FR-023 | Check nulls and duplicate keys according to policy. | P0 |
| FR-024 | Check row count or row-count range. | P0 |
| FR-025 | Emit a versioned JSON validation report. | P0 |
| FR-026 | Parquet and JSON Lines. | P1 |
| FR-027 | Dataset profiling. | P1 |
| FR-028 | Advisory train/test overlap check. | P2 |
| FR-030 | Check prediction files against a submission contract, given in the manifest or a standalone file. | P0 |
| FR-031 | Check that the identifier column exists. | P0 |
| FR-032 | Check expected row count. | P0 |
| FR-033 | Check target columns, nulls, ranges; reject NaN and infinity unless allowed. | P0 |
| FR-034 | With a reference file, check that ID **set** matches and, if `require_order`, that order matches. ORI never reorders files. | P0 |
| FR-035 | Duplicate IDs are an error by default; the policy is configurable. | P0 |
| FR-036 | Human-readable and JSON reports. | P0 |
| FR-037 | Never upload or submit files. | P0 |

### 5.3 Execution and tracking

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-040 | Run a user-defined entry point following the contract in §7.2. | P0 |
| FR-041 | Pass validated parameters and a run context; allow overrides with `-p key=value`. | P0 |
| FR-042 | Record run ID, timestamps, status, parameters, metrics, artifacts, warnings, and errors. | P0 |
| FR-043 | Record Git commit and dirty state; when dirty, save the diff of tracked files and list untracked files. | P0 |
| FR-044 | Record Python version, platform, and installed package versions. | P0 |
| FR-045 | Record the seed and pass it to user code. ORI does not claim the code used it. | P0 |
| FR-046 | Record SHA-256 for artifacts **and declared datasets** (datasets can be opted out; the opt-out is recorded). | P0 |
| FR-047 | On interrupt or exception, finalize the record as `interrupted` or `failed`. | P0 (was P1) |
| FR-048 | Framework metadata adapters. | P1 |
| FR-049 ★ | List and show runs. | P0 |

### 5.4 External results

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-090 ★ | Attach externally observed metrics to a run, with source, observation time, and optional note. | P0 |
| FR-091 ★ | Register a run not executed by ORI (for example a notebook version) with whatever provenance is known; mark missing fields. | P0 |
| FR-092 ★ | Annotations are append-only. A correction adds an entry; it does not erase one. | P0 |
| FR-093 ★ | Reports label external values as **self-reported**. | P0 |

### 5.5 Comparison and reporting

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-050 | Named scalar metrics. | P0 |
| FR-051 | Direction: `maximize`, `minimize`, `neutral`. | P0 |
| FR-052 | Refuse incompatible comparisons (§7.4) unless overridden; overridden output states why. | P0 |
| FR-053 | Consistent comparison table showing what differs between runs. | P0 |
| FR-054 | CSV and JSON export. | P1 |
| FR-055 | Confidence intervals and statistical tests. | P2 |
| FR-056 ★ | Group repeated runs of an identical configuration; show count, min, mean, max. | P0 |
| FR-057 ★ | Flag when more than one factor (parameter, code, data) differs between compared runs. | P0 |
| FR-060–061 | Markdown and JSON reports. | P0 |
| FR-062 | Include configuration, metrics, environment, provenance, artifacts, and a list of what was **not** captured. | P0 |
| FR-063 | Distinguish ORI-captured facts, metrics logged by user code, external values, and free text. | P0 |
| FR-064 | HTML reports. | P2 |

### 5.6 Kaggle and extensibility

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-070 | A tested Kaggle notebook example, including offline installation. | P0 |
| FR-071 | Export run directories as notebook output. | P0 |
| FR-072 | No Kaggle credentials for core features. | P0 |
| FR-073 | Optional Kaggle API integration, explicitly configured, read-only. | P2 (was P1) |
| FR-074 | ORI provides no feature to bypass access controls or competition restrictions. | P0 |
| FR-075 | No automated submissions. | P0 |
| FR-080–081 | Plugin interfaces and discovery. Not designed until two real integrations exist. | P2 (was P1) |
| FR-082–083 | Optional integrations never break core import. | P1 (was P0) |

## 6. Non-functional requirements

| ID | Category | Requirement |
| --- | --- | --- |
| NFR-001 | Reliability | The same inputs give the same exit code and issue codes. |
| NFR-002 | Portability | Linux, macOS, Windows, all in the CI matrix. |
| NFR-003 | Python | 3.11 and every newer version listed in the CI matrix. |
| NFR-004 | Memory | CSV validation streams rows; memory grows only with unique-key tracking. |
| NFR-005 | Code execution | Only `ori run` imports project code. No other command executes anything from a project (§9). |
| NFR-006 | Privacy | No network access from core. |
| NFR-007 | Usability | Errors name the file, field or column, row where applicable, and rule. |
| NFR-008 | Maintainability | Public APIs are typed and documented; SemVer. |
| NFR-009 | Testability | Each P0 requirement maps to at least one automated test. |
| NFR-010 | Reproducibility | Record provenance; do not promise identical output. |
| NFR-011 | Accessibility | No color-only meaning. |
| NFR-012 | Compatibility | All persisted formats carry `schema_version`. 1.x reads all earlier 1.x records. |
| NFR-013 ★ | Durability | Records are written atomically (temporary file, then replace). |

## 7. Design

### 7.1 Manifest

```yaml
schema_version: "1.0"
project:
  name: baseline-classification
experiment:
  name: baseline-v1
  entrypoint: "experiments.baseline:run"
  seed: 42
datasets:
  train:
    path: data/train.csv
    checksum: true
    rows: {min: 1}
    columns:
      id:        {type: int,   nullable: false}
      feature_a: {type: float, nullable: true}
      target:    {type: int,   nullable: false}
    unique_key: [id]
submission:
  id_column: id
  columns:
    id:         {type: int,   nullable: false}
    prediction: {type: float, nullable: false, min: 0, max: 1}
  rows: {exact: 1000}
  duplicate_ids: error
parameters:
  model:     {type: string, default: baseline}
  test_size: {type: float,  default: 0.2, min: 0.05, max: 0.5}
metrics:
  accuracy:
    direction: maximize
    unit: ratio
    definition_version: 1
    datasets: [train]
outputs:
  directory: ori-runs
```

A standalone contract file contains `schema_version` and the `submission` block.

The manifest holds data only. The one code reference is `entrypoint`, and it makes `ori run` equivalent to running that project's Python code.

### 7.2 Entry-point contract

```python
from ori import RunContext

def run(ctx: RunContext) -> None:
    rows = ctx.dataset_path("train")
    # ... user code ...
    ctx.log_metric("accuracy", score)
    ctx.add_artifact(ctx.run_dir / "predictions.csv", type="prediction_file")
```

`RunContext` provides `params`, `seed`, `run_dir`, `dataset_path()`, `log_metric()`, `add_artifact()`, and `logger`.

- Logging an undeclared metric, or a non-finite value, raises an error.
- A run is `completed` only if the function returns and every declared metric was logged; otherwise `failed`.
- `ori run` executes in the current interpreter and environment.
- `ctx.logger` output goes to `run.log`. Raw stdout is not captured in MVP.

### 7.3 Run record

Statuses: `running` → `completed` | `failed` | `interrupted`. A process killed without cleanup leaves `running`; `runs show` marks such records as possibly stale.

```json
{
  "schema_version": "1.0",
  "run_id": "20261127T120000Z-a1b2c3",
  "origin": "executed",
  "experiment": "baseline-v1",
  "status": "completed",
  "started_at": "2026-11-27T12:00:00Z",
  "completed_at": "2026-11-27T12:00:14Z",
  "seed": 42,
  "parameters": {"model": "baseline", "test_size": 0.2},
  "config_sha256": "<sha256>",
  "metrics": {
    "accuracy": {"value": 0.91, "direction": "maximize",
                 "unit": "ratio", "definition_version": 1}
  },
  "datasets": {"train": {"sha256": "<sha256>", "bytes": 10240}},
  "provenance": {
    "git_commit": "<full-hash>",
    "working_tree_dirty": false,
    "untracked_files": [],
    "python_version": "3.13.1",
    "platform": "<os-arch>",
    "packages": "environment.txt",
    "not_captured": ["hardware", "gpu_driver"]
  },
  "artifacts": [],
  "warnings": [],
  "errors": []
}
```

`origin` is `executed` or `registered` (FR-091). A registered record needs only `schema_version`, `run_id`, `origin`, `name`, and `registered_at`, plus an optional note. Its `status` is `unknown`, and every provenance field not supplied is listed in `not_captured`.

```text
ori-runs/<run-id>/
├── run.json
├── config.snapshot.yaml
├── environment.txt
├── diff.patch          # only when the tree is dirty
├── external.jsonl      # append-only annotations
├── report.md           # generated on demand
├── logs/run.log
└── artifacts/
```

Artifact records hold a path **relative to the run directory**, type, size, SHA-256, and creation time. Types: `prediction_file`, `model_file`, `report_markdown`, `log_file`, `other`.

`diff.patch` can contain secrets or private code. `ori init` adds `ori-runs/` to `.gitignore`, and export warns when a patch is included.

### 7.4 Comparability

Two values of a metric are comparable when all of these match: metric name, direction, unit, `definition_version`, and SHA-256 of every dataset listed for that metric. A missing checksum means **unknown**, treated as incompatible.

External metrics compare only within the same `source` and name. ORI cannot know that an external evaluator changed, and reports say so.

A configuration is "identical" (FR-056) when `config_sha256`, seed, commit, diff, dataset checksums, and package list all match. Runs that differ only by seed are shown as a separate seed group.

### 7.5 CSV rules

- UTF-8, with or without BOM. Other encodings are errors.
- Comma delimiter by default, configurable; header required; duplicate header names are errors.
- Null tokens: empty field by default, configurable.
- `int`: optional sign and digits. `float`: Python float syntax, with finiteness checked separately. `bool`: `true`, `false`, `1`, `0`, case-insensitive.
- Reports list the first 20 offending rows per rule and the total count.
- Checksums are over raw bytes, so line-ending conversion changes them.

### 7.6 Architecture

```text
CLI / Python API
      │
Application   init · validate · run · annotate · compare · report
      │
Domain        manifest · contracts · run record · metrics · comparability
      │
Infrastructure  filesystem · CSV · YAML · git · hashing · run store
```

Domain code imports neither the CLI nor infrastructure. Infrastructure implements interfaces the domain defines.

```text
src/ori/
├── cli/
├── application/
├── domain/
├── infrastructure/
└── api.py
tests/{unit,integration,contract,security,fixtures}/
schemas/{manifest,run-record,validation-report,annotation}-v1.schema.json
```

## 8. CLI

| Command | Executes project code | Release |
| --- | --- | --- |
| `ori --help`, `ori version` | No | 0.1 |
| `ori submission validate` | No | 0.1 |
| `ori dataset validate` | No | 0.1 |
| `ori validate` | No | 0.1 |
| `ori runs list` / `show` / `register` / `annotate` | No | 0.1 |
| `ori init` | No | 0.2 |
| `ori run` | **Yes** | 0.2 |
| `ori compare`, `ori report` | No | 0.3 |

Every command that returns data accepts `--json`. `latest:N` means the N most recently started runs of the current experiment.

| Exit code | Meaning |
| ---: | --- |
| 0 | Success |
| 1 | Unexpected failure |
| 2 | Invalid arguments or configuration |
| 3 | Validation failed or comparison refused |
| 4 | Experiment execution failed |
| 5 | Artifact or storage failure |
| 6 | Optional integration unavailable |

Python API (illustrative, to be finalized by implementation):

```python
from ori.api import SubmissionContract

report = SubmissionContract.from_file("contract.yaml").validate("submission.csv")
for issue in report.issues:
    print(issue.code, issue.message)
```

## 9. Security and privacy

**Trust model.** A project is code. Running `ori run` on a project you did not write is as risky as running its Python scripts. ORI does not sandbox it. All other commands treat manifests, contracts, datasets, and run records as untrusted data.

| Threat | Mitigation | Residual risk |
| --- | --- | --- |
| Hostile YAML | Safe loader; strict schema; size and alias limits | Parser bugs |
| Hostile entry point | Documented trust model; `ori run` prints the entry point before executing | Not prevented |
| Writes escaping the output directory | Resolve paths, including symlinks, and reject escapes | User code can write anywhere |
| Oversized or malformed CSV | Field, row, and file-size limits, configurable | High-cardinality keys use memory |
| Secrets in records | Never dump environment variables; redact known patterns; warn on suspicious parameter names | Redaction is best-effort |
| Markdown injection in reports | Escape user strings | |
| Spreadsheet formula injection in CSV export | Neutralize leading `= + - @` in text cells | |
| Edited run records | Checksums detect accidental change to artifacts | Anyone with write access can rewrite record and checksum. ORI is **not** tamper-proof |
| Dependency compromise | Few dependencies, locked CI, trusted publishing | |
| Network exfiltration by core | No network code in core; tested | User code is unrestricted |

**Paths.** Input data may live outside the project (for example `/kaggle/input`). Reading it is allowed when the path is written explicitly in the manifest or passed on the command line. Writes stay inside the output directory.

A vulnerability reporting process is published in `SECURITY.md` before the first release.

## 10. Kaggle notebooks

- **Internet may be disabled.** Provide a wheel, plus wheels for any dependency the image lacks, as an attached dataset, and install with `pip install --no-index`. Test this path.
- Read data from input directories; write only to the working directory.
- Hidden-test reruns may not preserve run directories. ORI must not be a point of failure in a submission: the example keeps tracking optional around the submission code.
- Check each competition's rules on external packages. Competition rules take precedence over ORI examples.

## 11. Technology

| Area | Choice |
| --- | --- |
| CLI | Typer |
| Schemas | Pydantic v2 |
| Configuration | PyYAML, safe loading, duplicate-key detection added |
| CSV | Standard library `csv`; pandas is not a core dependency |
| Git metadata | `git` through `subprocess` with fixed argument lists and no shell; absence is recorded, not fatal |
| Hashing, JSON | Standard library |
| Quality | pytest, Ruff, one type checker (mypy) |
| Docs | Markdown first; a documentation site is P1 |

Optional extras are added only when code exists that needs them.

## 12. Testing and release

**Tests:** unit (parsing, types, nulls, keys, checksums, comparability); integration (full journeys A–D, failed and interrupted runs); contract (JSON Schemas, exit codes, public API); security (path escape, hostile YAML, oversized input, redaction, no-overwrite, no network, no import outside `ori run`).

**Pull request gates:** lint, format, types, tests on the OS and Python matrix, package build, clean-environment install, secret and dependency scan. Target 80% coverage of the domain layer; coverage does not replace meaningful tests.

**Release:** version and changelog → full gates → build → trusted publishing to PyPI → tagged release → clean install check. Never publish from untrusted pull requests.

**Performance targets** (to be measured on a documented machine, not yet validated): manifest validation under 1 s; 100 MB CSV validation under 10 s; comparing 100 runs under 2 s.

## 13. Roadmap

Milestones are gated by exit criteria rather than dates. Maintainer capacity is not yet known; estimate after 0.1 using actual effort.

| Release | Scope | Exit criteria |
| --- | --- | --- |
| **0.1 Validate and note** | Contracts, CSV validation, JSON reports; run record schema and store; register, annotate, list, show; CI, license, security policy | Journeys A and C work on all three OSes from a clean install; the pilot's past submissions are registered without hand-editing records |
| **0.2 Compare notes** | Table of external values, file hashes with a run, difference of two prediction files (`docs/specs/0.2.md`) | Journey E passes on all three OSes; records written by 0.1 still read |
| **0.3 Record** | Run execution and automatic provenance | Journey B passes, including failure and interrupt cases; earlier records still read; offline Kaggle install tested |
| **0.4 Compare** | Comparability, repeat grouping, reports | Journey D passes on executed runs, and external scores from the pilot can be compared |
| **1.0 Stabilize** | Freeze schemas and public API | All P0 met; at least three people other than the maintainer complete a quickstart |

**First real user.** The maintainer's AI-agent-security work is the pilot: in 0.1, register its past submissions with their public and private scores and notes on what each changed. Registered runs lack code and data provenance, so ORI records those as missing and cannot detect repeats or changed factors for them automatically. ORI must not depend on that project.

**Checkpoint after 0.1.** If nobody outside the project uses the validator or the score records, revisit positioning (§2) before building 0.2 for others. Building it for personal use remains a valid reason to continue.

## 14. Acceptance criteria for 1.0

| # | Criterion | Requirements |
| --- | --- | --- |
| 1 | Clean install and quickstart on three OSes | NFR-002, NFR-003 |
| 2 | `init` produces a valid project and never overwrites | FR-001–004 |
| 3 | Invalid manifests, datasets, and submissions yield the expected issue codes on fixtures | FR-010–037 |
| 4 | Completed, failed, and interrupted runs leave valid records | FR-040–047, NFR-013 |
| 5 | External results can be added and corrected without erasing history | FR-090–093 |
| 6 | Mismatched metric or data is refused; repeats are grouped; multi-factor differences are flagged | FR-052, FR-056–057 |
| 7 | Reports separate captured, logged, external, and free-text content and list gaps | FR-062–063 |
| 8 | Offline Kaggle example runs | FR-070–072 |
| 9 | Tests show no network access and no project import outside `ori run` | NFR-005–006 |
| 10 | Limitations, trust model, and competition compliance are documented | FR-074–075 |

## 15. Success measures

Targets are proposals. Without telemetry, only public or volunteered evidence counts.

| Measure | Proposed target, six months after 0.1 |
| --- | --- |
| People other than the maintainer who report real use | 3 |
| External issues or pull requests | 5 |
| Real projects tracked by the maintainer end to end | 2 |
| Median first response to external issues | within 7 days |

Downloads and stars are recorded with dates but are not targets. Never fabricate adoption figures or solicit stars as a condition of support.

## 16. Governance

Apache-2.0 for its permissive terms and explicit patent grant (maintainer to confirm). Single-maintainer model; changes through issues and pull requests; functional changes need tests; public API changes need documentation; breaking changes need migration notes; `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CITATION.cff` included.

## 17. Risks

| Risk | Mitigation or trigger |
| --- | --- |
| Duplicates mature tools | Validate the wedge; checkpoint after 0.1 |
| Scope growth | A new feature needs a user journey; plugins wait for two real integrations |
| Users skip tracking because it adds friction | Validators standalone; registering a run takes one command |
| False confidence from records | `not_captured`, self-reported labels, no tamper-proof claim |
| Name confusion ("Open Research Infrastructure" is also a general open-science term; "ORI" is a common acronym) | Search before publishing; consider a distinctive name |
| Maintainer burnout | Exit-criteria releases, small surface |

## 18. Decisions

**Decided (27 November 2026):** the primary wedge is linking local runs to external scores, with comparability checks (§2).

**Decided (29 November 2026):** 0.2 compares notes (journey E) before execution is built; references above to what `ori run` adds in "0.2" now mean 0.3.

**Proposed here** (confirm or reverse): YAML only; Python 3.11+; stdlib CSV; local filesystem store; dataset checksums on by default; solo competitor first; external results are P0; plugins deferred.

**Open:**

1. Final project, repository, distribution, and import names (check availability).
2. License confirmation.
3. Run retention and cleanup: is a `runs delete` command needed?
4. Default size limits.
5. Should `ori run` support a subprocess mode for isolation of environment and output capture?
6. Maintainer's weekly capacity.

## 19. Future enhancements

HTML reports, statistical comparison, Parquet and JSONL, DVC and MLflow adapters, remote storage, dashboard, lineage graph, hyperparameter tool adapters, distributed execution, human-supervised assistant features that may suggest or explain but never change data, claim unsupported results, or submit entries.

---

## Appendix — README opening and first demonstration

```markdown
# Open Research Infrastructure

Check your submission files, record what produced each score,
and compare runs without fooling yourself. Local, file-based, no account.
```

**Demonstration:** a small public classification dataset → validate against a contract → run two configurations twice each → register one external score → compare (showing spread and the changed factor) → generate a report. It runs in CI.
