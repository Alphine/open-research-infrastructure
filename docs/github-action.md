# GitHub Action: ORI submission check

The action runs `ori submission validate` on CSV files in your repository and reports the result as a
**Check Run** with an annotation on each failing row, plus a table in the job summary. It uses the
GitHub REST API (`POST /repos/{owner}/{repo}/check-runs`, then `PATCH` for annotations beyond 50).

`ori` itself makes no network requests. Only `scripts/ori_check_run.py` talks to GitHub, and only when
the action runs it with a token.

## Use it

```yaml
name: ORI check
on:
  pull_request:
    paths: ["**/submission*.csv"]
permissions:
  contents: read
  checks: write
  pull-requests: write
jobs:
  ori:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: Alphine/open-research-infrastructure@v0.2.0  # or pin a commit SHA
        with:
          files: submission.csv
          contract: contract.yaml
```

A copy to adapt is in [`.github/workflows/ori-check-example.yml`](../.github/workflows/ori-check-example.yml).
The contract format is the one in the README; example files are in `examples/action/`.

## Inputs

| Input | Default | Meaning |
| --- | --- | --- |
| `files` | required | Paths or globs, one per line, relative to the workspace (at most 50 files). |
| `contract` | required | Contract YAML. |
| `reference` | empty | Reference CSV, passed to `--reference`. |
| `check-name` | `ORI submission` | Name of the Check Run. |
| `fail-on-error` | `true` | Fail the step if any file is invalid. |
| `comment` | `true` | On pull requests, keep one comment with the summary, updated in place. |
| `token` | `github.token` | Token that creates the Check Run. |
| `python-version` | `3.12` | Python for ORI (3.11 or newer). |

## Permissions

The minimum is `contents: read` (for checkout) and `checks: write`. The sticky comment also needs `pull-requests: write`; without it the step prints a warning and carries on (or set `comment: "false"`). Nothing else is used. The action
sends the token only to `GITHUB_API_URL` and refuses a URL that is not HTTPS.

## Outputs

Give the step an `id` to use them: `valid` (`true`/`false`), `errors`, `warnings`, `check-run-id`.

```yaml
- id: ori
  uses: Alphine/open-research-infrastructure@v0.2.0
  with: {files: submission.csv, contract: contract.yaml, fail-on-error: "false"}
- run: echo "errors: ${{ steps.ori.outputs.errors }}"
```

## What you see

- On a pull request, one comment (found by a hidden marker) holds the summary and is updated on each push.
- For an invalid file the summary adds a "What to do next" list with plain-language fixes.

- Each reported row becomes an annotation: errors as failures, warnings as warnings. An issue without
  a row (for example a missing column) is annotated on line 1.
- Row numbers in ORI count data rows and skip the header, so row N is shown on line N + 1. A quoted
  field that spans lines shifts later rows; the summary table has ORI's own row numbers.
- At most 200 annotations are sent, errors first. ORI lists at most 20 rows per issue.
- A file ORI cannot check (bad contract, crash) gives a `TOOL_ERROR` issue and a failed check.
- The conclusion is `success` when every file is valid, `failure` otherwise, `neutral` if no file
  matched.

## Pull requests from forks

On a `pull_request` from a fork, `GITHUB_TOKEN` is read-only and the API call returns 403. The action
then prints the same findings as workflow commands (`::error file=...`), which still show on the
job. Do not switch to `pull_request_target` to get write access unless you understand the risk of
running code from a fork.

## Limits

Only the checkout is read: a path that leaves the workspace is refused. The Check Run is attached to
the pull request's head commit, not the temporary merge commit.
