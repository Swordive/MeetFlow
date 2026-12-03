"""Writes one readable report (Markdown) from the live demo run and the stored accuracy benchmarks. Standard library only.

    python scripts/demo_report.py --run demo-run.json --accuracy accuracy-report-rescored.json \
        --verification verification-field-report-v3.json --output demo-report.md

Every figure comes from a file produced by a real run (the caveats at the end are fixed text). Missing files are skipped and said so.
"""
import argparse
import json
from datetime import UTC, datetime
from pathlib import Path


def load(path: Path | None):
    if path and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def stamp(iso: str | None) -> str:
    return (iso or "unknown")[:10]


def build(run: dict | None, acc: dict | None, ver: dict | None) -> str:
    out = [f"# MeetFlow: demo and measured accuracy report", "",
           f"Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}. Every figure below was produced by a run; "
           "the source and date of each is named next to it.", ""]

    out += ["## 1. Live demo run", ""]
    if run is None:
        out += ["_No demo run found (`demo-run.json`). Run `demo.cmd` first._", ""]
    else:
        mock = run.get("llm_provider") == "mock"
        c = run["counts"]
        out += [f"A scripted 16-line meeting was processed end to end through the real API, worker and database "
                f"({run['llm_provider']}, model {run['llm_model']}, {stamp(run['generated_at'])}).", "",
                f"- Processing time: **{run['processing_seconds']} s**",
                f"- Result: **{c['decisions']} decisions, {c['tasks']} tasks** ({c['needs_clarification']} held for clarification)",
                f"- Minutes produced as: {', '.join(run.get('minutes_formats') or []) or 'none'}", ""]
        if mock:
            out += ["> **The mock LLM was used. Its output is canned and is not an accuracy result.**", ""]
        exp = run["expectations"]
        passed = sum(e["passed"] for e in exp)
        out += [f"### Checked against what the script says: {passed} of {len(exp)}", "", "| Result | Expectation |", "| --- | --- |"]
        out += [f"| {'PASS' if e['passed'] else 'FAIL'} | {e['expectation']} |" for e in exp]
        out += ["", "The meeting was written to contain two clear assignments, one task nobody took, an ambiguous first name "
                "(two employees are called Rahul), one confirmed decision, one idea that was explicitly not decided, and one "
                "disagreement. These checks are simple text comparisons; a FAIL means look at the item, not that the system is broken.", ""]
        if run["tasks"]:
            out += ["### Tasks produced", "", "| Task | Status | Owner | Due | Verification |", "| --- | --- | --- | --- | --- |"]
            for t in run["tasks"]:
                owner = t.get("assignee_name") or (f"unresolved: {t['assignee_name_raw']}" if t.get("assignee_name_raw") else "nobody")
                out.append(f"| {t['title']} | {t['status']} | {owner} | {t.get('deadline_date') or t.get('deadline_raw') or 'n/a'} | {t.get('ai_verification_status')} |")
            out.append("")

    out += ["## 2. Extraction accuracy on labelled transcripts", ""]
    if acc is None:
        out += ["_No accuracy report found._", ""]
    else:
        a = acc["aggregate"]
        out += [f"{a['cases']} human-labelled transcripts, {acc.get('model')} ({acc.get('provider')}), run {stamp(acc.get('generated_at'))}"
                + (f", rescored {stamp(acc['rescored_at'])} with corrected labels" if acc.get("rescored_at") else "") + ".", "",
                "| What was extracted | Labelled | Found | Missed | Invented | Precision | Recall | F1 |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for key, label in (("task_candidates", "Task candidates"), ("decisions", "Decisions"), ("open_questions", "Open questions")):
            m = a.get(key) or {}
            if m:
                out.append(f"| {label} | {m['expected']} | {m['correctly_matched']} | {m['missed']} | {m['invented']} | {pct(m['precision'])} | {pct(m['recall'])} | {pct(m['f1'])} |")
        out.append("")

    out += ["## 3. Verification: does the second check catch unsupported tasks?", ""]
    if ver is None:
        out += ["_No verification report found._", ""]
    else:
        a = ver["aggregate"]
        f = a.get("field_level", {})
        out += [f"A separate model call checks each candidate against the transcript and may reject it. Tested on {a['cases']} adversarial cases "
                f"(some supported by the transcript, some deliberately not), {ver.get('model')}, run {stamp(ver.get('generated_at'))}.", "",
                f"- Item level: {a['true_positives']} supported items accepted, {a['true_negatives']} unsupported items rejected, "
                f"{a['false_positives']} wrongly accepted, {a['false_negatives']} wrongly rejected (accuracy {pct(a['accuracy'])}).",
                ]
        if f:
            o = f["overall"]
            out.append(f"- Field level (owner, deadline, scope, evidence and more): {f['cases']} checks, {o['false_positives']} wrongly accepted, "
                       f"{o['false_negatives']} wrongly rejected (accuracy {pct(o['accuracy'])}).")
        out.append("")

    out += ["## Read these numbers with care", "",
            "- The labelled sets are tiny (3 transcripts, 13 verification cases) and synthetic. They show the method works; they are not a production accuracy figure.",
            "- The task score of 100% followed a label correction (one real commitment had been left out of the labels) and a prompt update. The first run scored 80% recall.",
            "- The verification score rose across three runs while a scope check was added in response to a failure in the same set, so it is tuned on its own test set. Held-out cases are needed before quoting it as general accuracy.",
            "- The LLM only proposes. The backend decides: a task is emailed only if verification passes and the owner is matched to the employee directory; anything else is held for a person to resolve.",
            ""]
    return "\n".join(out)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--run", type=Path, default=Path("demo-run.json"))
    p.add_argument("--accuracy", type=Path, default=Path("accuracy-report-rescored.json"))
    p.add_argument("--verification", type=Path, default=Path("verification-field-report-v3.json"))
    p.add_argument("--output", type=Path, default=Path("demo-report.md"))
    a = p.parse_args()
    for label, path in (("demo run", a.run), ("accuracy report", a.accuracy), ("verification report", a.verification)):
        if not path.exists():
            print(f"note: {label} not found at {path}, that section is skipped")
    a.output.write_text(build(load(a.run), load(a.accuracy), load(a.verification)), encoding="utf-8")
    print(f"Wrote {a.output}")


if __name__ == "__main__":
    main()
