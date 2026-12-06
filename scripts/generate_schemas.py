"""Write the published JSON Schemas from the models. Run after changing a model."""

from pathlib import Path

from ori.domain.issues import validation_report_json_schema
from ori.domain.kaggle import quota_json_schema, submission_record_json_schema
from ori.domain.manifest import manifest_json_schema
from ori.domain.runs import annotation_json_schema, run_record_json_schema

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def main() -> None:
    SCHEMAS.mkdir(exist_ok=True)
    for name, text in (
        ("manifest-v1", manifest_json_schema()),
        ("validation-report-v1", validation_report_json_schema()),
        ("run-record-v1", run_record_json_schema()),
        ("annotation-v1", annotation_json_schema()),
        ("kaggle-quota-v1", quota_json_schema()),
        ("kaggle-submission-record-v1", submission_record_json_schema()),
    ):
        target = SCHEMAS / f"{name}.schema.json"
        target.write_text(text, encoding="utf-8", newline="\n")
        print(target)


if __name__ == "__main__":
    main()
