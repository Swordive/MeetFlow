"""Run Stage 6 accuracy cases against the configured LLM and second-pass verifier.

Usage (from backend/):
    python scripts/evaluate_accuracy.py
    python scripts/evaluate_accuracy.py --dataset app/evaluation/data/accuracy_cases.json --output accuracy-report.json

Use LLM_PROVIDER=openai and the appropriate API settings for a meaningful model evaluation.
The mock provider is useful only for checking that the harness runs; its canned responses are not
an accuracy measurement.
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone, date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.evaluation.scoring import aggregate_reports, score_case  # noqa: E402
from app.integrations.llm_client import get_llm_client  # noqa: E402
from app.services.analysis_logic import SegmentView  # noqa: E402
from app.services.analysis_verification import verify_analysis  # noqa: E402
from app.services.meeting_analysis_service import MeetingMeta, analyze_meeting  # noqa: E402
from app.services.deadline_logic import resolve_deadline  # noqa: E402


async def run(dataset_path: Path, output_path: Path | None) -> dict:
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    settings = get_settings()
    client = get_llm_client(settings)
    reports = []
    raw_cases = []
    for case in cases:
        segments = [SegmentView(
            int(s["index"]), float(s["start"]), float(s["end"]), str(s["speaker"]), str(s["text"])
        ) for s in case["segments"]]
        meta = MeetingMeta(case["title"], case["date_text"], case.get("participants", []),
                           case.get("company_vocabulary", []))
        analysis_result = await analyze_meeting(
            client, meta, segments, settings.llm_max_retries,
            max_chars=settings.llm_analysis_chunk_chars,
            overlap_segments=settings.llm_analysis_chunk_overlap_segments,
        )
        verification = await verify_analysis(client, analysis_result.analysis, segments, settings.llm_max_retries)
        prediction = analysis_result.analysis.model_dump()
        meeting_date = date.fromisoformat(case["meeting_date"])
        for action in prediction.get("action_items", []):
            resolved = resolve_deadline(action.get("deadline_text"), meeting_date)
            action["resolved_deadline_date"] = resolved.date.isoformat() if resolved.date else None
            action["deadline_needs_clarification"] = resolved.needs_clarification
        verification_dict = verification.as_dict()
        reports.append(score_case(case, prediction, verification_dict))
        raw_cases.append({
            "case_id": case.get("id"),
            "analysis": prediction,
            "verification": verification_dict,
            "analysis_attempts": analysis_result.attempts,
            "chunks_processed": analysis_result.chunks_processed,
            "analysis_warnings": analysis_result.warnings,
        })

    base_url = (settings.openai_base_url or "").casefold()
    provider_name = (
        "google_gemini" if "generativelanguage.googleapis.com" in base_url
        else settings.llm_provider
    )
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider_name,
        "adapter": "openai_compatible" if settings.llm_provider == "openai" else settings.llm_provider,
        "model": settings.llm_model if settings.llm_provider != "mock" else "mock",
        "note": ("Mock provider output is canned and MUST NOT be presented as a real accuracy result."
                 if settings.llm_provider == "mock" else
                 "Lexical matching is approximate; review matched pairs and edge cases before reporting."),
        "evaluation_notes": [
            "Task-candidate metrics include CONFIRMED, TENTATIVE, NO_OWNER and HYPOTHETICAL action-item candidates; candidate extraction does not mean the item is eligible for automatic assignment.",
            "Automatic-assignment eligibility is scored separately from task-candidate extraction. Production assignment also depends on verification, employee matching, confidence thresholds and conflict checks.",
            "Assignee aliases are accepted only when explicitly listed in the human-labelled case; the scorer does not infer identity from substring matches.",
            "Open questions are scored separately from decision rows and action-item candidates.",
            "Verification counts describe second-pass workflow outcomes. They do not measure semantic verification precision or recall; adversarial labelled support/non-support cases are required for that claim.",
        ],
        "aggregate": aggregate_reports(reports),
        "cases": reports,
        "raw_results": raw_cases,
    }
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Wrote report to {output_path}")
    else:
        print(rendered)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate meeting analysis against labelled transcripts.")
    parser.add_argument("--dataset", type=Path, default=Path("app/evaluation/data/accuracy_cases.json"))
    parser.add_argument("--output", type=Path, default=Path("accuracy-report.json"))
    args = parser.parse_args()
    asyncio.run(run(args.dataset, args.output))


if __name__ == "__main__":
    main()
