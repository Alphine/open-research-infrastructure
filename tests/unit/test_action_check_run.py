"""The Action helper builds Check Run payloads offline; the API is a fake."""

import io
import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import ori_check_run as action

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def issue(code: str, severity: str, rows: list[int], count: int | None = None) -> dict[str, object]:
    return {
        "code": code,
        "severity": severity,
        "column": "prediction",
        "rows": rows,
        "count": len(rows) if count is None else count,
        "message": "bad value",
    }


def report(*issues: dict[str, object], file: str = "sub.csv") -> action.Report:
    valid = not any(i["severity"] == "error" for i in issues)
    return {
        "schema_version": "1.0",
        "kind": "submission",
        "file": file,
        "valid": valid,
        "rows_checked": 3,
        "issues": list(issues),
    }


def test_annotation_line_is_row_plus_header() -> None:
    items = action.build_annotations([report(issue("OUT_OF_RANGE", "error", [3]))])
    assert [(a["start_line"], a["end_line"], a["annotation_level"]) for a in items] == [
        (4, 4, "failure")
    ]
    assert items[0]["path"] == "sub.csv"
    assert items[0]["title"] == "OUT_OF_RANGE"


def test_issue_without_rows_points_at_line_one_and_warning_level() -> None:
    items = action.build_annotations([report(issue("COLUMN_UNEXPECTED", "warning", []))])
    assert [(a["start_line"], a["annotation_level"]) for a in items] == [(1, "warning")]


def test_errors_come_before_warnings_and_total_is_capped() -> None:
    many = issue("TYPE_INVALID", "error", list(range(1, 151)))
    more = issue("OUT_OF_RANGE", "error", list(range(1, 151)))
    items = action.build_annotations([report(issue("W", "warning", [1]), many, more)])
    assert len(items) == action.MAX_ANNOTATIONS
    assert all(a["annotation_level"] == "failure" for a in items)


@pytest.mark.parametrize(
    ("issues", "valid", "expected"),
    [
        ([], True, "success"),
        ([issue("W", "warning", [1])], True, "success"),
        ([issue("E", "error", [1])], False, "failure"),
    ],
)
def test_conclusion_follows_validity(
    issues: list[dict[str, object]], valid: bool, expected: str
) -> None:
    assert valid == (not any(i["severity"] == "error" for i in issues))
    assert action.conclusion_for([report(*issues)]) == expected


def test_conclusion_is_neutral_when_nothing_was_checked() -> None:
    assert action.conclusion_for([]) == "neutral"


def test_counts_use_issue_count_not_listed_rows() -> None:
    reports = [report(issue("E", "error", [1, 2], count=40), issue("W", "warning", [5]))]
    assert action.count_issues(reports) == (40, 1)


def test_payload_shape_and_first_batch_limit() -> None:
    reports = [report(issue("E", "error", list(range(1, 121))))]
    payload = action.build_check_run(reports, "ORI submission", "abc123", NOW)
    output = payload["output"]
    assert isinstance(output, dict)
    assert payload["head_sha"] == "abc123"
    assert payload["status"] == "completed"
    assert payload["conclusion"] == "failure"
    assert payload["completed_at"] == "2026-12-06T12:00:00Z"
    assert len(output["annotations"]) == 50
    assert output["title"] == "120 error(s), 0 warning(s)"


def test_summary_escapes_pipes_and_control_characters() -> None:
    bad = issue("E", "error", [1])
    bad["message"] = "a|b\x1b[31mred\x07"
    text = action.render_summary([report(bad)])
    assert "a\\|b" in text
    assert "\x1b" not in text
    assert "\x07" not in text


def test_summary_marks_truncated_row_list() -> None:
    text = action.render_summary([report(issue("E", "error", [1, 2], count=99))])
    assert "1, 2, ..." in text
    assert "| 99 |" in text


def test_head_sha_prefers_pull_request_head() -> None:
    event = {"pull_request": {"head": {"sha": "headsha"}}}
    assert action.resolve_head_sha({"GITHUB_SHA": "merge"}, event) == "headsha"
    assert action.resolve_head_sha({"GITHUB_SHA": "pushsha"}, {}) == "pushsha"
    assert action.resolve_head_sha({"GITHUB_SHA": "pushsha"}, None) == "pushsha"


def test_api_base_requires_https() -> None:
    assert action.api_base({}) == "https://api.github.com"
    assert action.api_base({"GITHUB_API_URL": "https://ghe.example/api/v3/"}) == (
        "https://ghe.example/api/v3"
    )
    with pytest.raises(ValueError, match="https"):
        action.api_base({"GITHUB_API_URL": "http://evil.example"})


def test_workflow_command_escapes_newlines_and_percent() -> None:
    item = {
        "path": "a,b.csv",
        "start_line": 2,
        "annotation_level": "failure",
        "title": "E",
        "message": "50%\nnext",
    }
    assert action.workflow_commands([item]) == [
        "::error file=a%2Cb.csv,line=2,title=E::50%25%0Anext"
    ]


class FakeApi:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, object], str]] = []

    def __call__(self, request: urllib.request.Request) -> bytes:
        data = request.data
        assert isinstance(data, bytes)
        auth = request.get_header("Authorization")
        self.calls.append((request.get_method(), request.full_url, json.loads(data), auth or ""))
        return b'{"id": 77}'


def test_publish_posts_then_patches_remaining_annotations() -> None:
    fake = FakeApi()
    reports = [report(issue("E", "error", list(range(1, 121))))]  # 120 annotations
    run_id = action.publish_check_run(
        reports,
        repository="o/r",
        name="n",
        head_sha="abc",
        token="tok",  # noqa: S106 - fake value
        api="https://api.github.com",
        send=fake,
        now=NOW,
    )
    assert run_id == 77
    assert [(m, u) for m, u, _, _ in fake.calls] == [
        ("POST", "https://api.github.com/repos/o/r/check-runs"),
        ("PATCH", "https://api.github.com/repos/o/r/check-runs/77"),
        ("PATCH", "https://api.github.com/repos/o/r/check-runs/77"),
    ]
    sizes = [len(c[2]["output"]["annotations"]) for c in fake.calls]  # type: ignore[index]
    assert sizes == [50, 50, 20]
    assert all(c[3] == "Bearer tok" for c in fake.calls)


def test_expand_files_globs_sorts_and_refuses_escape(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / "a.csv").write_text("x\n", encoding="utf-8")
    assert action.expand_files(["sub/*.csv", "a.csv", "", "a.csv"], tmp_path) == [
        "a.csv",
        "sub/b.csv",
    ]
    with pytest.raises(ValueError, match="outside"):
        action.expand_files(["../x.csv"], tmp_path)


def test_main_runs_ori_end_to_end_without_network(tmp_path: Path) -> None:
    (tmp_path / "contract.yaml").write_text(
        'schema_version: "1.0"\nsubmission:\n  id_column: id\n  columns:\n'
        "    id: {type: int, nullable: false}\n"
        "    prediction: {type: float, nullable: false, min: 0, max: 1}\n"
        "  rows: {exact: 3}\n",
        encoding="utf-8",
    )
    (tmp_path / "bad.csv").write_text("id,prediction\n1,0.2\n2,\n3,1.5\n", encoding="utf-8")
    summary = tmp_path / "summary.md"
    env = {"GITHUB_WORKSPACE": str(tmp_path), "GITHUB_STEP_SUMMARY": str(summary)}
    code = action.main(["--files", "bad.csv", "--contract", "contract.yaml"], env)
    assert code == 1
    assert "FAIL" in summary.read_text(encoding="utf-8")
    code = action.main(
        ["--files", "bad.csv", "--contract", "contract.yaml", "--fail-on-error", "false"], env
    )
    assert code == 0


def test_main_falls_back_to_workflow_commands_on_http_403(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "contract.yaml").write_text("not: a contract\n", encoding="utf-8")
    (tmp_path / "s.csv").write_text("id\n1\n", encoding="utf-8")

    def deny(request: urllib.request.Request) -> bytes:
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, io.BytesIO(b""))  # type: ignore[arg-type]

    env = {
        "GITHUB_WORKSPACE": str(tmp_path),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "s.md"),
        "ORI_GITHUB_TOKEN": "tok",
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": "abc",
    }
    code = action.main(["--files", "s.csv", "--contract", "contract.yaml"], env, send=deny)
    out = capsys.readouterr().out
    assert code == 1  # an unusable contract is a failed check, not a pass
    assert "HTTP 403" in out
    assert "::error file=s.csv" in out


def _send_recorder(responses: dict[str, bytes]) -> tuple[list[tuple[str, str]], action.Opener]:
    calls: list[tuple[str, str]] = []

    def send(request: urllib.request.Request) -> bytes:
        calls.append((request.get_method(), request.full_url))
        return next((v for k, v in responses.items() if k in request.full_url), b"{}")

    return calls, send


def test_pull_number_reads_only_pull_request_events() -> None:
    assert action.pull_number({"pull_request": {"number": 7}}) == 7
    assert action.pull_number({"push": {}}) is None
    assert action.pull_number(None) is None


def test_upsert_comment_creates_when_there_is_none() -> None:
    calls, send = _send_recorder({"/comments?per_page": b"[]"})

    result = action.upsert_comment(
        [report()],
        repository="o/r",
        number=4,
        token="t",  # noqa: S106
        api="https://api.example",
        send=send,
    )

    assert result == "created"
    assert calls[-1] == ("POST", "https://api.example/repos/o/r/issues/4/comments")


def test_upsert_comment_updates_the_marked_comment_only() -> None:
    other = {"id": 1, "body": "hello"}
    mine = {"id": 2, "body": f"{action.COMMENT_MARKER}\nold"}
    calls, send = _send_recorder({"/comments?per_page": json.dumps([other, mine]).encode()})

    result = action.upsert_comment(
        [report()],
        repository="o/r",
        number=4,
        token="t",  # noqa: S106
        api="https://api.example",
        send=send,
    )

    assert result == "updated"
    assert calls[-1] == ("PATCH", "https://api.example/repos/o/r/issues/comments/2")


def test_write_outputs_reports_validity_and_counts(tmp_path: Path) -> None:
    out = tmp_path / "out.txt"
    bad = report(issue("OUT_OF_RANGE", "error", [2]), issue("X", "warning", [3]))

    action.write_outputs(str(out), [bad], 9)

    assert out.read_text(encoding="utf-8").splitlines() == [
        "valid=false",
        "errors=1",
        "warnings=1",
        "check-run-id=9",
    ]


def test_summary_explains_how_to_fix_an_invalid_file() -> None:
    bad = report(issue("OUT_OF_RANGE", "error", [2]))

    text = action.render_summary([bad])

    assert "What to do next" in text
    assert "OUT_OF_RANGE" in text
    assert "What to do next" not in action.render_summary([report()])
