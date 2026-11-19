"""Evaluate second-pass verification against labelled supported/unsupported claims.

Usage:
    python scripts/evaluate_verification.py
    python scripts/evaluate_verification.py --output verification-report.json

Use a real LLM provider. The mock provider is not a semantic benchmark.
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.evaluation.verification_scoring import aggregate_field_verification_results, aggregate_verification_results  # noqa: E402
from app.integrations.llm_client import get_llm_client  # noqa: E402
from app.schemas.analysis import MeetingAnalysis  # noqa: E402
from app.services.analysis_logic import SegmentView  # noqa: E402
from app.services.analysis_verification import NEEDS_REVIEW, VERIFIED, verify_analysis  # noqa: E402


def _build_analysis(case: dict) -> MeetingAnalysis:
    indexes = case["evidence_segments"]
    item_type = case["item_type"]
    claim = case["claim"]
    common = {"evidence_segments": indexes}
    payload = {"meeting_summary": "Adversarial verification test case."}
    if item_type == "TASK":
        payload["action_items"] = [{
            "title": claim["title"], "description": claim.get("description"),
            "assignee_name": claim.get("assignee_name"), "assigned_by_name": claim.get("assigned_by_name"),
            "assignment_kind": claim["assignment_kind"],
            "accepted_by_assignee": claim.get("accepted_by_assignee", False),
            "deadline_text": claim.get("deadline_text"), "confidence": 0.9, **common,
        }]
    elif item_type == "DECISION":
        payload["decisions"] = [{"kind": claim["kind"], "text": claim["text"], "confidence": 0.9, **common}]
    elif item_type == "OPEN_QUESTION":
        payload["unresolved_issues"] = [{"question": claim["question"], **common}]
    else:
        raise ValueError(f"Unsupported item_type in dataset: {item_type}")
    return MeetingAnalysis.model_validate(payload)


async def run(dataset_path: Path, output_path: Path | None) -> dict:
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    settings = get_settings()
    client = get_llm_client(settings)
    rows = []
    field_rows = []
    for case_number, case in enumerate(cases, start=1):
        print(f"[{case_number}/{len(cases)}] Verifying {case['id']} ({case['item_type']})...", flush=True)
        by_index = {int(s["index"]): s for s in case["segments"]}
        segments = [SegmentView(
            index, float(by_index[index].get("start", 0)), float(by_index[index].get("end", 0)),
            str(by_index[index]["speaker"]), str(by_index[index]["text"]),
        ) for index in sorted(by_index)]
        analysis = _build_analysis(case)
        report = await verify_analysis(client, analysis, segments, settings.llm_max_retries)
        result = report.get(case["item_type"], 0)
        predicted_supported = bool(result and result.status == VERIFIED)
        field_results = {}
        for field_name, field_expectation in case.get("field_expectations", {}).items():
            field_result = result.fields.get(field_name) if result else None
            field_predicted = bool(field_result and field_result.status == VERIFIED)
            field_payload = {
                "status": field_result.status if field_result else NEEDS_REVIEW,
                "quotes": field_result.quotes if field_result else [],
                "speaker_segment_indices": field_result.speaker_segment_indices if field_result else [],
                "reason": field_result.reason if field_result else "No field-level result was returned.",
            }
            field_results[field_name] = field_payload
            field_rows.append({
                "case_id": case["id"], "field_name": field_name,
                "expected_supported": bool(field_expectation),
                "predicted_supported": field_predicted,
            })
        rows.append({
            "case_id": case["id"], "item_type": case["item_type"],
            "expected_supported": bool(case["expected_supported"]),
            "predicted_supported": predicted_supported,
            "status": result.status if result else NEEDS_REVIEW,
            "quotes": result.quotes if result else [],
            "reason": result.reason if result else "No verification result was returned.",
            "fields": field_results,
            "assignment_ready": result.assignment_ready if result else False,
            "attempts": report.attempts,
            "rationale": case.get("rationale"),
        })
        print(f"    result: expected={bool(case['expected_supported'])}, "
              f"predicted={predicted_supported}, status={result.status if result else NEEDS_REVIEW}",
              flush=True)

    aggregate = aggregate_verification_results(rows)
    aggregate["field_level"] = aggregate_field_verification_results(field_rows)
    base_url = (settings.openai_base_url or "").casefold()
    provider = "google_gemini" if "generativelanguage.googleapis.com" in base_url else settings.llm_provider
    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider,
        "adapter": "openai_compatible" if settings.llm_provider == "openai" else settings.llm_provider,
        "model": settings.llm_model if settings.llm_provider != "mock" else "mock",
        "note": "Small adversarial diagnostic set; review every false positive/negative. Mock output is not a semantic accuracy result.",
        "aggregate": aggregate,
        "cases": rows,
    }
    rendered = json.dumps(output, ensure_ascii=False, indent=2)
    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote report to {output_path}")
    else:
        print(rendered)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate semantic evidence verification against labelled adversarial claims.")
    parser.add_argument("--dataset", type=Path, default=Path("app/evaluation/data/verification_cases.json"))
    parser.add_argument("--output", type=Path, default=Path("verification-report.json"))
    args = parser.parse_args()
    asyncio.run(run(args.dataset, args.output))


if __name__ == "__main__":
    main()
