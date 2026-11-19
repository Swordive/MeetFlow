"""Re-score stored LLM predictions against an updated labelled dataset without API calls.

Example:
    python scripts/rescore_accuracy_report.py \
      --input accuracy-report-prompt-v2.json \
      --output accuracy-report-rescored.json

The source report must contain ``raw_results`` from evaluate_accuracy.py. This script does not
call the LLM; it only applies the current deterministic scorer and current human labels.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.evaluation.scoring import aggregate_reports, score_case  # noqa: E402


def rescore(input_path: Path, output_path: Path, dataset_path: Path) -> dict:
    source = json.loads(input_path.read_text(encoding="utf-8"))
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    raw_results = source.get("raw_results")
    if not isinstance(raw_results, list):
        raise ValueError("Input report has no raw_results array; it cannot be re-scored offline.")

    labels = {case["id"]: case for case in cases}
    raw_ids = [row.get("case_id") for row in raw_results]
    unknown_ids = [case_id for case_id in raw_ids if case_id not in labels]
    missing_ids = sorted(set(labels) - set(raw_ids))
    if unknown_ids or missing_ids:
        raise ValueError(
            f"Dataset/report case IDs do not match. Unknown in report: {unknown_ids}; "
            f"missing from report: {missing_ids}"
        )

    reports = []
    for row in raw_results:
        case = labels[row["case_id"]]
        reports.append(score_case(case, row.get("analysis", {}), row.get("verification", {})))

    output = dict(source)
    output["rescored_at"] = datetime.now(timezone.utc).isoformat()
    output["rescore_note"] = (
        "Scores recalculated from stored raw_results using the current labelled dataset and "
        "scoring code. No LLM/API calls were made; generated_at remains the original inference time."
    )
    output["cases"] = reports
    output["aggregate"] = aggregate_reports(reports)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Re-scored {len(reports)} cases from stored predictions; no LLM calls made.")
    print(f"Wrote report to {output_path}")
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Re-score an accuracy report without calling the LLM.")
    parser.add_argument("--input", type=Path, required=True, help="Existing report containing raw_results")
    parser.add_argument("--output", type=Path, default=Path("accuracy-report-rescored.json"))
    parser.add_argument("--dataset", type=Path, default=Path("app/evaluation/data/accuracy_cases.json"))
    args = parser.parse_args()
    rescore(args.input, args.output, args.dataset)


if __name__ == "__main__":
    main()
