"""The product's main promise, checked against a real PostgreSQL and Redis with the mock providers:
recording -> transcript -> speakers -> analysis -> minutes -> tasks -> assignment e-mails -> follow-up."""
import datetime as dt
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.config import get_settings
from app.models import EmailLog, Task
from app.models.enums import EmailStatus, ProcessingStatus, Role, TaskStatus
from app.services.assignment_service import dispatch_assignment
from app.services.pipeline_service import run_pipeline
from app.tests.integration.helpers import login_headers, make_employee, make_user, make_wav

API = "/api/v1"
MANAGER = "anita.rao@test.example.com"
RAHUL = "rahul.verma@test.example.com"
PRIYA = "priya.nair@test.example.com"


async def setup_people(sessions):
    anita = await make_employee(sessions, "T001", "Anita Rao", MANAGER)
    rahul = await make_employee(sessions, "T002", "Rahul Verma", RAHUL)
    priya = await make_employee(sessions, "T003", "Priya Nair", PRIYA)
    await make_user(sessions, MANAGER, Role.MANAGER, anita)
    await make_user(sessions, RAHUL, Role.EMPLOYEE, rahul)
    await make_user(sessions, PRIYA, Role.EMPLOYEE, priya)
    return anita, rahul, priya


async def create_meeting_with_audio(client, headers, people, tag="a") -> str:
    # MockTranscriber always says the confirmed tasks are due Thursday and Friday.
    # Anchor the meeting to the next Wednesday in the organisation timezone so those
    # weekday-only deadlines remain unambiguous regardless of when the test suite runs.
    tz = ZoneInfo("Asia/Kolkata")
    today = dt.datetime.now(tz).date()
    days_until_wednesday = (2 - today.weekday()) % 7
    meeting_day = today + dt.timedelta(days=days_until_wednesday)
    scheduled_start = dt.datetime.combine(meeting_day, dt.time(10, 0), tzinfo=tz)
    r = await client.post(f"{API}/meetings", headers=headers, json={
        "title": "Hardware status",
        "scheduled_start": scheduled_start.isoformat(),
        "timezone": "Asia/Kolkata",
        "participant_employee_ids": [str(p.id) for p in people],
    })
    assert r.status_code == 201, r.text
    meeting_id = r.json()["id"]
    assert (await client.post(f"{API}/meetings/{meeting_id}/consent", headers=headers)).status_code == 200
    up = await client.post(f"{API}/meetings/{meeting_id}/upload-audio", headers=headers,
                           files={"file": ("standup.wav", make_wav(2.0, tag), "audio/wav")})
    assert up.status_code == 201, up.text
    return meeting_id


async def process_meeting(client, sessions, headers, meeting_id: str, body: dict | None = None) -> None:
    """POST /process, then do what the Celery worker would do with the queued job."""
    r = await client.post(f"{API}/meetings/{meeting_id}/process", headers=headers, json=body)
    assert r.status_code == 202, r.text
    force = bool((body or {}).get("force"))
    await run_pipeline(sessions, get_settings(), uuid.UUID(meeting_id), ProcessingStatus(r.json()["start_stage"]), force)


async def run_email_jobs(sessions, queued_jobs, mailer) -> list[str]:
    """Do what the email worker would do with every queued assignment job."""
    outcomes = []
    for job in [j for j in queued_jobs if j["name"] == "email.dispatch_task"]:
        task_id, automatic, *rest = job["args"]
        outcomes.append(await dispatch_assignment(sessions, get_settings(), uuid.UUID(task_id), automatic=automatic,
                                                  manual_approved=bool(rest and rest[0]), mailer=mailer))
    return outcomes


async def test_meeting_goes_from_recording_to_assignment_emails(client, sessions, mailer, queued_jobs):
    anita, rahul, priya = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, (anita, rahul, priya))

    r = await client.post(f"{API}/meetings/{meeting_id}/process", headers=manager)
    assert r.status_code == 202, r.text
    assert [j["name"] for j in queued_jobs] == ["meeting.run_pipeline"] and queued_jobs[0]["args"][0] == meeting_id
    await run_pipeline(sessions, get_settings(), uuid.UUID(meeting_id), ProcessingStatus(r.json()["start_stage"]))

    # -- the run finished and produced the expected artefacts
    status = (await client.get(f"{API}/meetings/{meeting_id}/status", headers=manager)).json()
    assert status["status"] == "COMPLETED" and status["progress_percent"] == 100 and status["failure_reason"] is None
    assert status["segment_count"] == 10 and status["task_count"] == 2 and status["decision_count"] >= 3

    # -- speakers were named from introductions, never guessed
    speakers = {s["speaker_label"]: s for s in (await client.get(f"{API}/meetings/{meeting_id}/speakers", headers=manager)).json()}
    assert {s["employee_name"] for s in speakers.values()} == {"Anita Rao", "Rahul Verma", "Priya Nair"}
    assert all(s["method"] == "introduction" for s in speakers.values())

    # -- the transcript keeps the raw ASR text and cites real segments
    segments = (await client.get(f"{API}/meetings/{meeting_id}/transcript", headers=manager)).json()["items"]
    assert [s["segment_index"] for s in segments] == list(range(10))
    assert all(s["original_text"] and s["corrected_text"] is None for s in segments)

    # -- tasks: only the two clear, accepted assignments; the ownerless one is not a task
    tasks = {t["title"]: t for t in (await client.get(f"{API}/meetings/{meeting_id}/tasks", headers=manager)).json()}
    assert set(tasks) == {"Confirm hardware delivery", "Complete testing plan"}
    hardware, testing = tasks["Confirm hardware delivery"], tasks["Complete testing plan"]
    assert hardware["assignee_name"] == "Rahul Verma" and testing["assignee_name"] == "Priya Nair"
    for t, weekday in ((hardware, 3), (testing, 4)):  # the model reports wording; the backend resolves the date
        assert t["status"] == "PENDING_VERIFICATION" and t["confidence_band"] == "HIGH" and t["ai_verification_status"] == "VERIFIED"
        deadline = dt.date.fromisoformat(t["deadline_date"])
        assert deadline.weekday() == weekday and deadline >= dt.date.today()
    assert not any("backup power" in t.lower() for t in tasks)

    # -- minutes exist and name the people and the decision
    mom = (await client.get(f"{API}/meetings/{meeting_id}/mom", headers=manager)).json()["minutes"]
    assert mom["title"] == "Hardware status" and set(mom["participants"]) == {"Anita Rao", "Rahul Verma", "Priya Nair"}
    assert "testing begins after hardware delivery" in mom["summary"].lower()

    # -- analysis queued one assignment job per verified task; the worker sends one e-mail each, to the directory address
    assert sorted(j["args"][0] for j in queued_jobs if j["name"] == "email.dispatch_task") == sorted([hardware["id"], testing["id"]])
    assert await run_email_jobs(sessions, queued_jobs, mailer) == ["sent", "sent"]
    assert sorted(m.to for m in mailer.sent) == [PRIYA, RAHUL]
    by_recipient = {m.to: m for m in mailer.sent}
    assert "Confirm hardware delivery" in by_recipient[RAHUL].subject + by_recipient[RAHUL].body
    async with sessions() as db:
        assert (await db.execute(select(func.count()).select_from(EmailLog).where(EmailLog.status == EmailStatus.SENT))).scalar_one() == 2
        assert {t.status for t in (await db.execute(select(Task))).scalars()} == {TaskStatus.ASSIGNED}

    # -- running the same jobs again (a redelivered message) never sends a second e-mail
    again = await run_email_jobs(sessions, queued_jobs, mailer)
    assert len(mailer.sent) == 2 and all(o != "sent" for o in again), again

    # -- the assignee sees only their task, and can acknowledge and complete it
    rahul_headers = await login_headers(client, RAHUL)
    mine = (await client.get(f"{API}/tasks", headers=rahul_headers)).json()
    assert [t["id"] for t in mine["items"]] == [hardware["id"]]
    assert (await client.get(f"{API}/tasks/{testing['id']}", headers=rahul_headers)).status_code in (403, 404)
    assert (await client.post(f"{API}/tasks/{hardware['id']}/acknowledge", headers=rahul_headers)).json()["status"] == "ACKNOWLEDGED"
    assert (await client.patch(f"{API}/tasks/{hardware['id']}/status", headers=rahul_headers, json={"status": "IN_PROGRESS"})).status_code == 200
    done = await client.patch(f"{API}/tasks/{hardware['id']}/status", headers=rahul_headers, json={"status": "COMPLETED"})
    assert done.status_code == 200 and done.json()["status"] == "COMPLETED"
    history = (await client.get(f"{API}/tasks/{hardware['id']}/history", headers=manager)).json()
    assert "ACKNOWLEDGED" in str(history) and "COMPLETED" in str(history)

    # -- the manager's dashboard reflects the work
    assert (await client.get(f"{API}/dashboard", headers=manager)).status_code == 200


async def test_reprocessing_never_duplicates_tasks_or_emails(client, sessions, mailer, queued_jobs):
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, people)
    await process_meeting(client, sessions, manager, meeting_id)
    await run_email_jobs(sessions, queued_jobs, mailer)
    assert len(mailer.sent) == 2

    await process_meeting(client, sessions, manager, meeting_id, {"force": True, "from_stage": "ANALYZING"})
    await run_email_jobs(sessions, queued_jobs, mailer)
    async with sessions() as db:
        assert (await db.execute(select(func.count()).select_from(Task))).scalar_one() == 2
    assert len(mailer.sent) == 2


async def test_processing_is_refused_without_consent(client, sessions, queued_jobs):
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    r = await client.post(f"{API}/meetings", headers=manager, json={"title": "No consent", "participant_employee_ids": [str(p.id) for p in people]})
    meeting_id = r.json()["id"]
    up = await client.post(f"{API}/meetings/{meeting_id}/upload-audio", headers=manager,
                           files={"file": ("a.wav", make_wav(1.0, "noconsent"), "audio/wav")})
    attempt = await client.post(f"{API}/meetings/{meeting_id}/process", headers=manager)
    assert up.status_code in (201, 400, 409, 422) and attempt.status_code in (400, 409, 422), (up.text, attempt.text)
    assert not [j for j in queued_jobs if j["name"] == "meeting.run_pipeline"]


async def test_do_not_process_blocks_uploads_and_processing(client, sessions, queued_jobs):
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, people)
    on = await client.put(f"{API}/meetings/{meeting_id}/do-not-process", headers=manager, json={"do_not_process": True})
    assert on.status_code == 200 and on.json()["do_not_process"] is True
    assert (await client.post(f"{API}/meetings/{meeting_id}/process", headers=manager)).status_code in (400, 403, 409)
    refused = await client.post(f"{API}/meetings/{meeting_id}/upload-audio", headers=manager,
                                files={"file": ("b.wav", make_wav(1.0, "dnp2"), "audio/wav")})
    assert refused.status_code in (400, 403, 409)
    assert not [j for j in queued_jobs if j["name"] == "meeting.run_pipeline"]


async def test_a_failing_stage_is_recorded_and_resumable(client, sessions, queued_jobs, monkeypatch):
    people = await setup_people(sessions)
    manager = await login_headers(client, MANAGER)
    meeting_id = await create_meeting_with_audio(client, manager, people)

    from app.integrations import llm_client
    from app.integrations.llm_client import LLMError

    class Broken:
        def complete(self, messages):
            raise LLMError("provider is down")

    monkeypatch.setattr("app.services.analysis_stages.get_llm_client", lambda settings: Broken(), raising=False)
    monkeypatch.setattr(llm_client, "get_llm_client", lambda settings: Broken())
    await process_meeting(client, sessions, manager, meeting_id)
    failed = (await client.get(f"{API}/meetings/{meeting_id}/status", headers=manager)).json()
    assert failed["status"] == "FAILED" and failed["failed_stage"] and failed["failure_reason"]
    assert failed["segment_count"] == 10  # the transcript survived the failure

    monkeypatch.undo()
    retry = await client.post(f"{API}/meetings/{meeting_id}/process", headers=manager)
    assert retry.status_code == 202 and retry.json()["start_stage"] != "TRANSCRIBING"  # resumes where it stopped
    await run_pipeline(sessions, get_settings(), uuid.UUID(meeting_id), ProcessingStatus(retry.json()["start_stage"]))
    assert (await client.get(f"{API}/meetings/{meeting_id}/status", headers=manager)).json()["status"] == "COMPLETED"
