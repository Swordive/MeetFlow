"""The demo's expectation checks and the report writer (no services needed)."""
import importlib.util
import json
import pathlib

SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _task(title, who=None, status="ASSIGNED"):
    return {"title": title, "description": "", "assignee_id": "x" if who else None, "assignee_name": who, "status": status}


GOOD_TASKS = [_task("Send revised PCB order", "Rahul Verma"), _task("Fix OTA crash", "Priya Nair"),
              _task("Check packaging samples", None, "NEEDS_CLARIFICATION")]
GOOD_DECISIONS = [{"kind": "CONFIRMED", "text": "Go ahead with the matte finish"}, {"kind": "SUGGESTION", "text": "Cheaper battery supplier"}]


def test_a_correct_result_meets_every_expectation():
    run = _load("demo_run")
    results = run.check_expectations(GOOD_TASKS, GOOD_DECISIONS)
    assert len(results) == 8 and all(r["passed"] for r in results), results


def test_a_task_held_for_clarification_still_counts_as_the_right_owner():
    """'end of next week' is deliberately not turned into a date, so the OTA task waits for a manager but belongs to Priya."""
    run = _load("demo_run")
    held = [GOOD_TASKS[0], _task("Fix OTA update crash", "Priya Nair", "NEEDS_CLARIFICATION"), GOOD_TASKS[2]]
    assert all(r["passed"] for r in run.check_expectations(held, GOOD_DECISIONS))


def test_wrong_results_are_caught():
    run = _load("demo_run")
    passed = lambda tasks, decisions: [r["passed"] for r in run.check_expectations(tasks, decisions)]
    guessed_rahul = GOOD_TASKS + [_task("Look at packaging samples", "Rahul Mehta")]
    assert not all(passed(guessed_rahul, GOOD_DECISIONS))
    assert not passed(GOOD_TASKS, GOOD_DECISIONS + [{"kind": "CONFIRMED", "text": "Switch battery supplier"}])[5]
    assert not passed(GOOD_TASKS[1:], GOOD_DECISIONS)[0]  # the PCB task is missing
    assert not passed(GOOD_TASKS, [])[4]  # no confirmed matte decision


def test_report_is_built_from_the_given_files_and_flags_mock_runs(tmp_path):
    report = _load("demo_report")
    run = {"generated_at": "2026-12-02T10:00:00+00:00", "llm_provider": "mock", "llm_model": "mock", "processing_seconds": 12.0,
           "counts": {"decisions": 1, "tasks": 1, "needs_clarification": 0}, "minutes_formats": ["PDF"], "tasks": [],
           "decisions": [], "expectations": [{"expectation": "X", "passed": True}, {"expectation": "Y", "passed": False}]}
    text = report.build(run, None, None)
    assert "mock LLM was used" in text and "1 of 2" in text and "No accuracy report found" in text
    acc = {"model": "m", "provider": "p", "generated_at": "2026-11-18T00:00:00+00:00", "aggregate": {"cases": 3, "task_candidates": {
        "expected": 6, "predicted": 6, "correctly_matched": 5, "missed": 1, "invented": 0, "precision": 1.0, "recall": 0.8333, "f1": 0.9091}}}
    assert "| Task candidates | 6 | 5 | 1 | 0 | 100% | 83% | 91% |" in report.build(None, acc, None)
