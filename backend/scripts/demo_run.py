"""Runs the demo meeting through the real stack (API, worker, database) and checks the result against what the script says.

One command does everything (see demo.cmd):
    docker compose exec api python scripts/demo_run.py --output /app/demo-run.json

It logs in as the demo manager, starts the analysis of the scripted demo meeting (POST /meetings/{id}/process), waits for
COMPLETED, reads back the tasks, decisions and minutes, and compares them with eight expectations taken from the script in
app/demo/sample_data.py. Run scripts/seed_demo.py first. Needs the worker running, and a real LLM (LLM_PROVIDER=openai)
for a meaningful result: the mock returns canned output.
"""
import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.demo import sample_data as demo  # noqa: E402

API = "/api/v1"
DONE = {"COMPLETED", "FAILED"}


def say(text: str = "") -> None:
    print(text, flush=True)


def login(client: httpx.Client, email: str, password: str) -> dict:
    r = client.post(f"{API}/auth/login", json={"email": email, "password": password})
    if r.status_code == 202:
        sys.exit("Login needs e-mail approval (LOGIN_EMAIL_APPROVAL=true). Set it to false in .env for the demo, then 'docker compose up -d api'.")
    if r.status_code == 429:
        sys.exit("Rate limited. Wait a minute and run again.")
    if r.status_code != 200:
        sys.exit(f"Login failed ({r.status_code}): {r.text[:200]}\n"
                 f"Seed the demo with the same password:  python scripts/seed_demo.py --password <password>   (logins that already exist keep their old password)")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def find_meeting(client: httpx.Client, headers: dict) -> dict:
    r = client.get(f"{API}/meetings", headers=headers, params={"q": "Homingo", "page_size": 50})
    r.raise_for_status()
    for item in r.json()["items"]:
        if item["title"] == demo.MEETING_TITLE:
            return item
    sys.exit("Demo meeting not found. Run scripts/seed_demo.py first.")


def wait_for(client: httpx.Client, headers: dict, meeting_id: str, timeout: float) -> dict:
    started, last = time.time(), None
    while True:
        r = client.get(f"{API}/meetings/{meeting_id}/status", headers=headers)
        r.raise_for_status()
        st = r.json()
        if st["status"] != last:
            say(f"  {st['status']:<17} {st['progress_percent']:>3}%   ({time.time() - started:4.0f}s)")
            last = st["status"]
        if st["status"] in DONE:
            return st
        if time.time() - started > timeout:
            sys.exit(f"Still {st['status']} after {timeout:.0f}s. Is the worker running (docker compose ps)?")
        time.sleep(3)


def _blob(task: dict) -> str:
    return f"{task.get('title') or ''} {task.get('description') or ''}".lower()


def _assigned(task: dict) -> bool:
    return task.get("assignee_id") is not None and "CLARIF" not in str(task.get("status", "")).upper()


def check_expectations(tasks: list[dict], decisions: list[dict]) -> list[dict]:
    """Eight expectations from the demo script. Plain substring checks: a failed check means 'look at this', not proof of a bug."""
    def assigned_to(name: str, word: str) -> bool:
        return any(_assigned(t) and name.lower() in (t.get("assignee_name") or "").lower() and word in _blob(t) for t in tasks)

    def confirmed(word: str) -> bool:
        return any(d["kind"] == "CONFIRMED" and word in d["text"].lower() for d in decisions)

    checks = [
        ("Rahul Verma is assigned the PCB order", assigned_to("Rahul Verma", "pcb")),
        # Owner identified; the task may be held for a manager because "end of next week" is not a date (by design).
        ("Priya Nair is identified as owner of the OTA crash fix",
         any("priya" in (t.get("assignee_name") or "").lower() and "ota" in _blob(t) for t in tasks)),
        ("Packaging samples (nobody took it) is not auto-assigned", not any(_assigned(t) and ("packag" in _blob(t) or "sample" in _blob(t)) for t in tasks)),
        ("The ambiguous 'Rahul' was never guessed (no task for Rahul Mehta)", not any("mehta" in (t.get("assignee_name") or "").lower() for t in tasks)),
        ("Matte finish is recorded as a confirmed decision", confirmed("matte")),
        ("Battery supplier is NOT a confirmed decision", not confirmed("battery")),
        ("Shipping date is NOT a confirmed decision (disagreement)", not (confirmed("thirtieth") or confirmed("ship"))),
        ("Battery supplier / certification question is not turned into an assigned task",
         not any(_assigned(t) and ("battery" in _blob(t) or "certif" in _blob(t)) for t in tasks)),
    ]
    return [{"expectation": text, "passed": ok} for text, ok in checks]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--base-url", default="http://localhost:8000", help="API address as seen from where this runs")
    p.add_argument("--email", default="anita.rao@demo.example.com")
    p.add_argument("--password", default="Demo-Pass-2026")
    p.add_argument("--timeout", type=float, default=900, help="seconds to wait for processing")
    p.add_argument("--output", type=Path, default=Path("demo-run.json"))
    args = p.parse_args()

    settings = get_settings()
    say(f"LLM: {settings.llm_provider} / {settings.llm_model if settings.llm_provider != 'mock' else 'mock (canned output, not a real result)'}")
    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        headers = login(client, args.email, args.password)
        meeting = find_meeting(client, headers)
        say(f"Demo meeting: {meeting['title']}  ({meeting['id']})")
        say("Starting analysis ...")
        t0 = time.time()
        r = client.post(f"{API}/meetings/{meeting['id']}/process", headers=headers, json={"from_stage": "ANALYZING", "force": True})
        if r.status_code not in (200, 202):
            sys.exit(f"Could not start processing ({r.status_code}): {r.text[:300]}")
        status = wait_for(client, headers, meeting["id"], args.timeout)
        seconds = time.time() - t0
        if status["status"] == "FAILED":
            sys.exit(f"Processing FAILED at {status.get('failed_stage')}: {status.get('failure_reason')}")
        tasks = client.get(f"{API}/meetings/{meeting['id']}/tasks", headers=headers).json()
        decisions = client.get(f"{API}/meetings/{meeting['id']}/decisions", headers=headers).json()
        mom = client.get(f"{API}/meetings/{meeting['id']}/mom", headers=headers).json()

    say(f"\nDone in {seconds:.0f}s: {len(decisions)} decisions, {len(tasks)} tasks "
        f"({status.get('needs_clarification_count', 0)} need clarification), minutes in "
        f"{', '.join(sorted({d['format'] for d in mom.get('documents', [])})) or 'no files'}.")
    say("\nTasks")
    for t in tasks:
        who = t.get("assignee_name") or t.get("assignee_name_raw") or "nobody"
        say(f"  [{t['status']}] {t['title']}  -> {who}  due {t.get('deadline_date') or t.get('deadline_raw') or 'n/a'}  verification {t.get('ai_verification_status')}")
    say("\nDecisions")
    for d in decisions:
        say(f"  [{d['kind']}] {d['text']}")

    results = check_expectations(tasks, decisions)
    say("\nChecks against the demo script")
    for c in results:
        say(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['expectation']}")
    passed = sum(c["passed"] for c in results)
    say(f"\n{passed}/{len(results)} expectations met.")

    args.output.write_text(json.dumps({
        "generated_at": datetime.now(UTC).isoformat(),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model if settings.llm_provider != "mock" else "mock",
        "meeting_id": meeting["id"], "meeting_title": meeting["title"],
        "processing_seconds": round(seconds, 1),
        "counts": {"decisions": len(decisions), "tasks": len(tasks), "needs_clarification": status.get("needs_clarification_count", 0)},
        "minutes_formats": sorted({d["format"] for d in mom.get("documents", [])}),
        "tasks": [{k: t.get(k) for k in ("title", "status", "assignee_name", "assignee_name_raw", "deadline_date", "deadline_raw",
                                         "priority", "confidence_band", "ai_verification_status")} for t in tasks],
        "decisions": [{"kind": d["kind"], "text": d["text"], "verification_status": d.get("verification_status")} for d in decisions],
        "expectations": results,
    }, indent=2), encoding="utf-8")
    say(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
