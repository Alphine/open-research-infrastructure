"""GitHub Action helper: run ``ori`` on submission files and publish a Check Run.

This file is not part of the ``ori`` package. ORI itself makes no network requests; only this
script does, and only when the Action runs it with a token. Standard library only.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

MAX_ANNOTATIONS_PER_REQUEST = 50  # GitHub's limit per create or update call.
MAX_ANNOTATIONS = 200  # Our own cap, so a bad file cannot flood the API.
MAX_FILES = 50
SUMMARY_LIMIT = 60_000  # The API accepts 65535 characters.
TITLE_LIMIT = 200
CONTROL_CHARS = {c: " " for c in [*range(0x20), 0x7F] if chr(c) not in "\n"}

Report = dict[str, object]
Opener = Callable[[urllib.request.Request], bytes]


def clean(text: str) -> str:
    """Replace control characters other than newline; text may come from a user's CSV."""
    return text.translate(CONTROL_CHARS)


def expand_files(patterns: Sequence[str], root: Path) -> list[str]:
    """Expand newline-separated paths or globs to sorted repository-relative POSIX paths.

    Paths that leave ``root`` are refused: the Action must not read outside the checkout.
    """
    found: set[str] = set()
    base = root.resolve()
    for pattern in patterns:
        pattern = pattern.strip()
        if not pattern:
            continue
        matches = glob.glob(pattern, root_dir=base, recursive=True)  # noqa: PTH207 - root_dir keeps it in the checkout
        for match in matches or [pattern]:
            resolved = (base / match).resolve()
            if not resolved.is_relative_to(base):
                raise ValueError(f"path is outside the workspace: {match!r}")
            if resolved.is_dir():
                continue
            found.add(resolved.relative_to(base).as_posix())
    if len(found) > MAX_FILES:
        raise ValueError(f"more than {MAX_FILES} files; narrow the 'files' input")
    return sorted(found)


def failed_report(path: str, message: str) -> Report:
    """A report for a file that ORI could not check at all (bad contract, crash)."""
    return {
        "schema_version": "1.0",
        "kind": "submission",
        "file": path,
        "valid": False,
        "rows_checked": 0,
        "issues": [
            {
                "code": "TOOL_ERROR",
                "severity": "error",
                "column": None,
                "rows": [],
                "count": 1,
                "message": message,
            }
        ],
    }


def run_ori(path: str, contract: str, reference: str, cwd: Path) -> Report:
    """Run ``ori submission validate --json`` for one file and parse its report."""
    command = [sys.executable, "-m", "ori", "submission", "validate", "--file", path]
    command += ["--contract", contract, "--json"]
    if reference:
        command += ["--reference", reference]
    result = subprocess.run(  # noqa: S603 - fixed argv, no shell
        command, cwd=cwd, capture_output=True, encoding="utf-8", check=False, timeout=600
    )
    if result.returncode not in (0, 3):
        detail = clean(result.stderr.strip())[:500] or f"exit code {result.returncode}"
        return failed_report(path, f"ORI could not check this file: {detail}")
    try:
        document = json.loads(result.stdout)
    except json.JSONDecodeError:
        return failed_report(path, "ORI printed no valid JSON report")
    if not isinstance(document, dict):
        return failed_report(path, "ORI printed an unexpected report")
    return document


def _issues(report: Report) -> list[Mapping[str, object]]:
    issues = report.get("issues")
    if not isinstance(issues, list):
        return []
    return [issue for issue in issues if isinstance(issue, dict)]


def _rows(issue: Mapping[str, object]) -> list[int]:
    rows = issue.get("rows")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, int) and not isinstance(row, bool) and row > 0]


def build_annotations(reports: Sequence[Report]) -> list[dict[str, object]]:
    """One annotation per reported row; an issue without rows points at line 1.

    ORI counts data rows from 1 and skips the header, so row N is line N + 1 (a quoted field
    that spans lines shifts later rows; the table in the summary has the exact row numbers).
    """
    annotations: list[dict[str, object]] = []
    for report in reports:
        path = str(report.get("file", ""))
        for issue in _issues(report):
            level = "failure" if issue.get("severity") == "error" else "warning"
            code = clean(str(issue.get("code", "ISSUE")))
            column = issue.get("column")
            where = f" (column {clean(str(column))})" if isinstance(column, str) else ""
            message = f"{code}{where}: {clean(str(issue.get('message', '')))}"
            lines = [row + 1 for row in _rows(issue)] or [1]
            for line in lines:
                annotations.append(
                    {
                        "path": path,
                        "start_line": line,
                        "end_line": line,
                        "annotation_level": level,
                        "title": code,
                        "message": message,
                    }
                )
    # Errors first, then a stable order, so the cap keeps the most useful ones.
    annotations.sort(
        key=lambda a: (
            a["annotation_level"] != "failure",
            str(a["path"]),
            int(str(a["start_line"])),
        )
    )
    return annotations[:MAX_ANNOTATIONS]


def count_issues(reports: Sequence[Report]) -> tuple[int, int]:
    """Return (errors, warnings), counted as occurrences."""
    errors = warnings = 0
    for report in reports:
        for issue in _issues(report):
            count = issue.get("count")
            amount = count if isinstance(count, int) and count > 0 else 1
            if issue.get("severity") == "error":
                errors += amount
            else:
                warnings += amount
    return errors, warnings


def next_steps(report: Report) -> list[str]:
    """Plain-language fixes for an invalid file; the same advice the ``ori_ui`` page shows."""
    if report.get("valid") is True:
        return []
    from ori_ui.data import recommend  # installed together with ORI by action.yml

    simulated: dict[str, object] = {"valid": False, "validation": {"issues": _issues(report)}}
    return [clean(item.text) for item in recommend(simulated)]


def render_summary(reports: Sequence[Report]) -> str:
    """Markdown for the Check Run and for ``GITHUB_STEP_SUMMARY``."""
    errors, warnings = count_issues(reports)
    lines = [
        "## ORI submission check",
        "",
        f"{len(reports)} file(s) checked: **{errors}** error(s), **{warnings}** warning(s).",
        "",
    ]
    for report in reports:
        mark = "PASS" if report.get("valid") is True else "FAIL"
        name = clean(str(report.get("file", ""))).replace("|", "\\|")
        lines.append(f"### {mark} `{name}` - {report.get('rows_checked', 0)} row(s) checked")
        issues = _issues(report)
        if not issues:
            lines.append("")
            continue
        steps = next_steps(report)
        if steps:
            lines += ["", "**What to do next**", *[f"- {step}" for step in steps]]
        lines += ["", "| Severity | Code | Column | Count | Rows | Message |"]
        lines.append("|---|---|---|---|---|---|")
        for issue in issues:
            rows = _rows(issue)
            count = issue.get("count", len(rows))
            shown = ", ".join(str(row) for row in rows)
            if isinstance(count, int) and count > len(rows) and rows:
                shown += ", ..."
            cells = [
                str(issue.get("severity", "")),
                str(issue.get("code", "")),
                str(issue.get("column") or ""),
                str(count),
                shown,
                str(issue.get("message", "")),
            ]
            lines.append("| " + " | ".join(clean(c).replace("|", "\\|") for c in cells) + " |")
        lines.append("")
    text = "\n".join(lines)
    return text if len(text) <= SUMMARY_LIMIT else text[:SUMMARY_LIMIT] + "\n\n_Summary truncated._"


def conclusion_for(reports: Sequence[Report]) -> str:
    """``failure`` if any file is invalid, ``neutral`` if nothing was checked, else ``success``."""
    if not reports:
        return "neutral"
    return "success" if all(r.get("valid") is True for r in reports) else "failure"


def resolve_head_sha(env: Mapping[str, str], event: Mapping[str, object] | None) -> str:
    """The commit a check belongs to: a PR's head, not the temporary merge commit."""
    pull = (event or {}).get("pull_request")
    if isinstance(pull, dict):
        head = pull.get("head")
        if isinstance(head, dict) and isinstance(head.get("sha"), str):
            return str(head["sha"])
    return env.get("GITHUB_SHA", "")


def build_check_run(
    reports: Sequence[Report], name: str, head_sha: str, now: datetime
) -> dict[str, object]:
    """The body of ``POST /repos/{owner}/{repo}/check-runs`` (first batch of annotations)."""
    annotations = build_annotations(reports)
    errors, warnings = count_issues(reports)
    title = f"{errors} error(s), {warnings} warning(s)" if reports else "No files checked"
    return {
        "name": name[:TITLE_LIMIT],
        "head_sha": head_sha,
        "status": "completed",
        "conclusion": conclusion_for(reports),
        "completed_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "output": {
            "title": title,
            "summary": render_summary(reports),
            "annotations": annotations[:MAX_ANNOTATIONS_PER_REQUEST],
        },
    }


def _escape(text: str, *, prop: bool) -> str:
    """Escape for a workflow command, as the Actions runner defines it."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if prop else text


def workflow_commands(annotations: Sequence[Mapping[str, object]]) -> list[str]:
    """Fallback for tokens that cannot write checks (fork PRs): ``::error file=...`` lines."""
    lines = []
    for item in annotations:
        kind = "error" if item["annotation_level"] == "failure" else "warning"
        props = (
            f"file={_escape(str(item['path']), prop=True)},line={item['start_line']},"
            f"title={_escape(str(item['title']), prop=True)}"
        )
        lines.append(f"::{kind} {props}::{_escape(str(item['message']), prop=False)}")
    return lines


def api_base(env: Mapping[str, str]) -> str:
    """The API root; HTTPS only, so a token is never sent in clear text."""
    base = env.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    if urllib.parse.urlsplit(base).scheme != "https":
        raise ValueError("GITHUB_API_URL must use https")
    return base


def http_send(request: urllib.request.Request) -> bytes:
    """Real transport; replaced by a fake in tests."""
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - https checked
        data: bytes = response.read()
    return data


def _request(
    method: str, url: str, token: str, body: Mapping[str, object] | None
) -> urllib.request.Request:
    return urllib.request.Request(  # noqa: S310 - https checked in api_base
        url,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "ori-check-run-action",
        },
    )


def call_api(
    method: str, url: str, token: str, body: Mapping[str, object], send: Opener
) -> dict[str, object]:
    parsed = json.loads(send(_request(method, url, token, body)) or b"{}")
    return parsed if isinstance(parsed, dict) else {}


def publish_check_run(
    reports: Sequence[Report],
    *,
    repository: str,
    name: str,
    head_sha: str,
    token: str,
    api: str,
    send: Opener = http_send,
    now: datetime | None = None,
) -> int:
    """Create the Check Run, then attach remaining annotations in batches. Returns its id."""
    payload = build_check_run(reports, name, head_sha, now or datetime.now(UTC))
    url = f"{api}/repos/{repository}/check-runs"
    created = call_api("POST", url, token, payload, send)
    run_id = created.get("id")
    if not isinstance(run_id, int):
        raise RuntimeError("GitHub did not return a check run id")
    rest = build_annotations(reports)[MAX_ANNOTATIONS_PER_REQUEST:]
    output = payload["output"]
    assert isinstance(output, dict)  # noqa: S101 - narrowing for the type checker
    for start in range(0, len(rest), MAX_ANNOTATIONS_PER_REQUEST):
        batch = {
            "output": {
                "title": output["title"],
                "summary": output["summary"],
                "annotations": rest[start : start + MAX_ANNOTATIONS_PER_REQUEST],
            }
        }
        call_api("PATCH", f"{url}/{run_id}", token, batch, send)
    return run_id


COMMENT_MARKER = "<!-- ori-check -->"
COMMENT_LIMIT = 60_000


def pull_number(event: Mapping[str, object] | None) -> int | None:
    """The PR number when the workflow runs for a pull request, else None."""
    pull = (event or {}).get("pull_request")
    number = pull.get("number") if isinstance(pull, dict) else None
    return number if isinstance(number, int) and not isinstance(number, bool) else None


def build_comment(reports: Sequence[Report]) -> str:
    """The sticky comment: the summary under a hidden marker so it can be found and updated."""
    body = f"{COMMENT_MARKER}\n{render_summary(reports)}"
    return body if len(body) <= COMMENT_LIMIT else body[:COMMENT_LIMIT] + "\n\n_Truncated._"


def upsert_comment(
    reports: Sequence[Report],
    *,
    repository: str,
    number: int,
    token: str,
    api: str,
    send: Opener = http_send,
) -> str:
    """Create the sticky comment or update the one a previous run left. Returns the action."""
    base = f"{api}/repos/{repository}/issues"
    existing = json.loads(
        send(_request("GET", f"{base}/{number}/comments?per_page=100", token, None)) or b"[]"
    )
    mine = next(
        (
            c
            for c in existing if isinstance(c, dict)
            and isinstance(c.get("body"), str)
            and str(c["body"]).startswith(COMMENT_MARKER)
            and isinstance(c.get("id"), int)
        ),
        None,
    )  # fmt: skip
    body = {"body": build_comment(reports)}
    if mine is None:
        call_api("POST", f"{base}/{number}/comments", token, body, send)
        return "created"
    call_api("PATCH", f"{base}/comments/{mine['id']}", token, body, send)
    return "updated"


def write_outputs(path: str | None, reports: Sequence[Report], check_run_id: int | None) -> None:
    """Step outputs for later steps: ``valid``, ``errors``, ``warnings``, ``check-run-id``."""
    if not path:
        return
    errors, warnings = count_issues(reports)
    values = {
        "valid": str(conclusion_for(reports) != "failure").lower(),
        "errors": str(errors),
        "warnings": str(warnings),
        "check-run-id": "" if check_run_id is None else str(check_run_id),
    }
    with Path(path).open("a", encoding="utf-8", newline="\n") as handle:
        for key, value in values.items():
            handle.write(f"{key}={value}\n")


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", required=True, help="newline-separated paths or globs")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--reference", default="")
    parser.add_argument("--check-name", default="ORI submission")
    parser.add_argument("--fail-on-error", default="true", choices=["true", "false"])
    parser.add_argument("--comment", default="true", choices=["true", "false"])
    parser.add_argument("--dry-run", action="store_true", help="never call the GitHub API")
    return parser.parse_args(argv)


def main(argv: Sequence[str], env: Mapping[str, str], send: Opener = http_send) -> int:
    args = parse_args(argv)
    root = Path(env.get("GITHUB_WORKSPACE") or Path.cwd())
    try:
        files = expand_files(args.files.splitlines(), root)
    except ValueError as error:
        print(f"::error::{clean(str(error))}")
        return 2
    if not files:
        print("::warning::No submission files matched the 'files' input.")
    reports = [run_ori(path, args.contract, args.reference, root) for path in files]

    summary = render_summary(reports)
    summary_file = env.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with Path(summary_file).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(summary + "\n")
    else:
        print(summary)

    token = env.get("ORI_GITHUB_TOKEN", "")
    repository = env.get("GITHUB_REPOSITORY", "")
    if token and repository and not args.dry_run:
        event_path = env.get("GITHUB_EVENT_PATH")
        event: dict[str, object] | None = None
        if event_path and Path(event_path).is_file():
            loaded = json.loads(Path(event_path).read_text(encoding="utf-8"))
            event = loaded if isinstance(loaded, dict) else None
        check_run_id: int | None = None
        try:
            check_run_id = publish_check_run(
                reports,
                repository=repository,
                name=args.check_name,
                head_sha=resolve_head_sha(env, event),
                token=token,
                api=api_base(env),
                send=send,
            )
            number = pull_number(event)
            if args.comment == "true" and number is not None:
                try:
                    upsert_comment(
                        reports,
                        repository=repository,
                        number=number,
                        token=token,
                        api=api_base(env),
                        send=send,
                    )
                except urllib.error.HTTPError as error:
                    error.close()
                    print(
                        f"::warning::Could not write the PR comment (HTTP {error.code}); "
                        "give the job 'pull-requests: write' to enable it."
                    )
        except urllib.error.HTTPError as error:
            error.close()
            # A fork PR's token is read-only (403): fall back to workflow commands.
            print(
                f"::warning::Could not create the Check Run (HTTP {error.code}); "
                "showing annotations through workflow commands instead."
            )
            for line in workflow_commands(build_annotations(reports)):
                print(line)
    else:
        for line in workflow_commands(build_annotations(reports)):
            print(line)
        check_run_id = None

    write_outputs(env.get("GITHUB_OUTPUT"), reports, check_run_id)
    failed = conclusion_for(reports) == "failure"
    return 1 if failed and args.fail_on_error == "true" else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ))
