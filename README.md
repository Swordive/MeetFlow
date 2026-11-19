# Homingo: Meeting Intelligence

Turns a recorded meeting into documentation and tracked work, *from conversation to execution*. A meeting is recorded or uploaded, transcribed, split by speaker, matched to employees, analysed, summarised into Minutes of Meeting, and turned into tasks that are emailed to the right people and followed up with reminders.

The LLM extracts information; the backend decides. Raw model output never directly creates a task or sends an email.

Status as of 19 November 2026: Stages 1 to 6 are complete; Stage 7 is next. The code lives in the `backend` folder, so every command below is run from there and every path (`app/`, `scripts/`, `docs/`) is relative to it.


## Overview

FastAPI + Celery + PostgreSQL + Redis, run with Docker Compose.

## Technology

- **API:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2.0 (async), Alembic
- **Data and queues:** PostgreSQL, Redis, Celery (worker plus scheduler)
- **Speech:** faster-whisper or OpenAI-compatible Whisper; pyannote.audio for diarization; a mock provider for demos
- **LLM:** any OpenAI-compatible API (currently Google Gemini through its OpenAI-compatible endpoint), or a built-in mock
- **Security:** argon2 passwords, JWT access tokens, rotating refresh tokens

## Quick start

Run these in cmd from the `backend` folder.

```cmd
copy .env.example .env
docker compose build
docker compose up -d
docker compose run --rm api python scripts/create_superuser.py you@company.com
```

Fill in `JWT_SECRET_KEY` (at least 32 random characters) in `.env` first. The API container runs `alembic upgrade head` on every start, so migrations apply automatically.

- API docs: http://localhost:8001/docs
- Stop: `docker compose stop` (`docker compose down` removes containers but keeps data)
- After changing `requirements.txt` or the Dockerfile: `docker compose up --build -d`
- After changing `.env`: `docker compose down`, then `docker compose up -d`
- After editing code under `app/`: `docker compose restart worker scheduler` (the API reloads itself)

The worker must read three queues (`-Q default,pipeline,email`, already set in `docker-compose.yml`). Without `pipeline`, processing stays at QUEUED; without `email`, assignment emails are never sent.

## Gemini key setup

The analysis and verification steps need an LLM. The free Gemini API key works through Google's OpenAI-compatible endpoint, so no code change is needed, only `.env`.

1. Create a key in Google AI Studio (https://aistudio.google.com/apikey).
2. Put these in `backend/.env`:

```
LLM_PROVIDER=openai
OPENAI_API_KEY=<your Gemini key>
OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.1-flash-lite
```

3. Apply it: `docker compose down`, then `docker compose up -d`.
4. Check it: run a meeting through `/process` (see below) or run the evaluation script. A bad key fails the analysis stage with the provider error recorded on the meeting.

Notes:

- `.env` is git-ignored. Never commit it or paste the key into a document or chat.
- Free keys have rate limits. The evaluation scripts make many calls, so a rate-limit error means waiting and re-running.
- To go back to the offline demo, set `LLM_PROVIDER=mock`. The mock is refused when `APP_ENV=production`.

## Key configuration

| Setting | Default | Effect |
| --- | --- | --- |
| `LLM_PROVIDER` | `mock` | `mock` or `openai` (any OpenAI-compatible service) |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL` | none | Provider credentials, endpoint and model |
| `LLM_MAX_RETRIES` | 2 | Retries when the model returns invalid JSON (exact errors are sent back) |
| `LLM_ANALYSIS_CHUNK_CHARS` | 18000 | Approximate size of one analysis window; longer transcripts are split |
| `LLM_ANALYSIS_CHUNK_OVERLAP_SEGMENTS` | 2 | Segments shared between adjacent windows |
| `WHISPER_PROVIDER` | `mock` | `mock`, `faster_whisper` or `openai` |
| `DIARIZATION_PROVIDER` | `mock` | `mock`, `none` or `pyannote` |
| `MAIL_BACKEND` | `log` | `log` writes mail to the container log; `gmail` or `microsoft` sends for real |
| `EMAIL_MAX_ATTEMPTS` | 6 | Delivery attempts per assignment email |
| `REMINDER_MAX_LAG_HOURS` | 12 | A reminder later than this is skipped |

Real transcription and diarization need a build with `INSTALL_ML=true`. See `.env.example` for every setting.

## Using the API: end-to-end flow

1. `POST /auth/login`, then authorise in `/docs` with the access token (valid 30 minutes).
2. `POST /employees` for everyone who will attend, be named or receive tasks (needs an email address).
3. `POST /meetings` with participants and `recording_consent_confirmed: true`.
4. `POST /meetings/{id}/upload-audio` (or stream over the WebSocket).
5. `POST /meetings/{id}/process` with body `{}`, then poll `GET /meetings/{id}/status` until `COMPLETED`. After a failure call it again to resume; `from_stage` and `force` redo a stage.
6. Review `/transcript`, `/speakers`, `/decisions`, `/tasks`, `/mom`, `/download?format=pdf`.
7. Verified tasks are emailed automatically. Settle flagged tasks with `POST /tasks/{id}/resolve`.
8. With `MAIL_BACKEND=log`, assignment and reminder emails appear in `docker compose logs worker`.

## What Stage 6 added

**Independent verification.** After analysis, a separate LLM call checks each candidate task, decision and open question against the transcript, field by field (scope, assignee, assigner, assignment kind, acceptance, deadline, priority, evidence). Quotes must be exact substrings of the cited segments, checked in code. Verdicts are `VERIFIED`, `NEEDS_REVIEW` or `NOT_CLAIMED`. A task is auto-assigned only when `ai_verification_details.assignment_ready` is true; otherwise it goes to `NEEDS_CLARIFICATION`. Managers can edit and approve flagged tasks; the original AI verdicts are preserved next to the manager's resolution. A narrow code-level scope guard also rejects invented quantities and unsupported procurement actions. Details: `docs/STAGE6_FIELD_LEVEL_VERIFICATION.md`.

**Dispatch gated twice.** Task extraction downgrades unverified tasks, and `assignment_service.dispatch_assignment` independently refuses unverified AI tasks. Manager approval is recorded in `email_logs.manual_approved` and survives retries.

**Long meetings.** Transcripts are split into overlapping, segment-aligned windows. Evidence indices are remapped to the original transcript before results are merged.

**Company vocabulary and Hindi-English speech.** `company_vocabulary` (up to 100 terms, set through `PUT /admin/settings`) is passed to the analysis prompts and to Whisper. Prompts preserve code-switching, and vocabulary hints can never count as evidence.

**ASR confidence.** Whisper confidence is stored per segment, averaged over a task's evidence, and fed into task scoring. Below 0.70 a task cannot be HIGH. This is a heuristic, not a calibrated probability.

**Voice profiles with consent.** `POST /employees/me/voice-profile/consent` opts in; `DELETE /employees/me/voice-profile` revokes and deletes the embedding. Enrolment happens only after a clear self-introduction matched to a consenting participant, never from a voice-only guess.

**Corrections and feedback.** `POST /meetings/{id}/analysis-feedback` stores a `WRONG` flag or a `CORRECTION` (with a corrected value) against one task or decision. `GET /admin/analysis-feedback/summary` counts them, so accuracy can also be measured on real use. Corrections never silently change the transcript or task.

**Evaluation tools.** Labelled datasets live in `app/evaluation/data/`; scripts are in `scripts/`.

**Migrations.** `st6verify20261118` (analysis_feedback table, verification and `asr_confidence` columns, `company_vocabulary`, `email_logs.manual_approved`) and `st6fieldverify20261119` (per-field verification details on tasks and decisions). Existing meetings are not re-analysed; tasks that were still pending verification are marked `NEEDS_REVIEW`.

## How to test the Stage 6 functions

**1. Unit tests**

```cmd
docker compose exec api pytest -q
```

Focused run for the verifier, analysis and scoring:

```cmd
docker compose exec api pytest -q app/tests/test_analysis_verification.py app/tests/test_meeting_analysis.py app/tests/test_verification_evaluation.py app/tests/test_evaluation_scoring.py app/tests/test_employee_matching.py app/tests/test_manager_verification_override.py
```

**2. Verification gate (needs the Gemini key)**

Run a meeting through `/process`, then `GET /meetings/{id}/tasks`. Check `ai_verification_status` and `ai_verification_details` (per-field statuses, quotes, `assignment_ready`). A task with `assignment_ready: false` must show as `NEEDS_CLARIFICATION` and no email may appear in `docker compose logs worker`. `GET /meetings/{id}/decisions` shows `verification_details` for decisions. Fix a flagged task with `PUT /tasks/{id}` and `POST /tasks/{id}/resolve`, and confirm the email is then sent once.

**3. Long-meeting chunking**

Set `LLM_ANALYSIS_CHUNK_CHARS=1500` in `.env`, restart (`down`, `up -d`), then reprocess a meeting with `POST /meetings/{id}/process` and body `{"from_stage": "ANALYZING", "force": true}`. The result should be the same set of tasks and decisions as before, with no duplicates. Restore the value afterwards.

**4. Company vocabulary**

`PUT /admin/settings` with `{"company_vocabulary": ["Homingo", "PCB", "firmware"]}`, read it back with `GET /admin/settings`, then reprocess a meeting.

**5. ASR confidence**

With a real Whisper provider (`INSTALL_ML=true`), tasks show `asr_confidence`; with the mock provider it is empty. The scoring rule is covered by the unit tests.

**6. Voice-profile consent**

Log in as an employee-linked user, `POST /employees/me/voice-profile/consent` (expect `consent_given: true`), then `DELETE /employees/me/voice-profile` (expect `consent_given: false`, `enrolled: false`). Enrolment itself needs real diarization.

**7. Feedback**

```json
POST /meetings/{id}/analysis-feedback
{"target_type": "TASK", "target_id": "<task id>", "feedback_type": "WRONG", "note": "Wrong owner"}
```

Then, as an administrator, `GET /admin/analysis-feedback/summary` should show the count. A second submission by the same user on the same item replaces the first.

**8. Accuracy and verification benchmarks (needs the Gemini key)**

```cmd
docker compose exec api python scripts/evaluate_accuracy.py --output /app/accuracy-report.json
docker compose cp api:/app/accuracy-report.json .\accuracy-report.json

docker compose exec api python scripts/evaluate_verification.py --output /app/verification-report.json
docker compose cp api:/app/verification-report.json .\verification-report.json

docker compose exec api python scripts/rescore_accuracy_report.py --input /app/accuracy-report.json --output /app/accuracy-report-rescored.json
```

The rescore script recalculates from stored model output without calling the LLM again. Inspect every false positive and false negative in the reports.

## Measured results (Gemini 3.1 Flash Lite)

| Benchmark | Size | Result |
| --- | --- | --- |
| Accuracy set, task candidates (rescored with corrected labels) | 3 transcripts, 6 candidates | precision 1.0, recall 1.0 |
| Accuracy set, decisions | 6 labelled | precision 1.0, recall 0.83, F1 0.91 |
| Accuracy set, open questions | 2 labelled | precision 1.0, recall 1.0 |
| Verification benchmark, item level (latest run) | 13 adversarial cases | 6 true positive, 7 true negative, 0 errors |
| Verification benchmark, field level (latest run) | 75 field checks | 0 errors |

Read these numbers with care:

- The datasets are tiny and synthetic. They are diagnostics, not a production accuracy figure.
- The task-candidate score of 1.0 follows a label correction (one commitment in the Hinglish transcript had been left out of the labels). The first run scored recall 0.8; after the prompt update the second run found that commitment, which then counted as one invented task (precision 0.83) until the label was corrected and the report rescored.
- The verification score went from 0.85 (first field run) to 0.92 to 1.0 across three runs, and a scope guard was added in response to a failure seen in that same 13-case set. Treat the latest 1.0 as tuned on its own test set and add held-out cases before quoting it.
- Verification counts in the accuracy report show workflow coverage, not verifier accuracy.

## What is left

**Stage 6 follow-ups (small, worth doing before claiming accuracy):**

- Grow the labelled accuracy and verification sets and hold some cases out from tuning.
- Run with a real Whisper and pyannote build (`INSTALL_ML=true`) and check real speech, Hindi-English mixing, ASR confidence and voice enrolment.
- Test chunking on a genuinely long recording, not only on small chunk sizes.
- Run database-backed integration tests (the unit tests do not touch PostgreSQL); planned for Stage 9.
- Use a stronger or paid model for the final accuracy report if the judges score accuracy.

**Next stages (backend only; a separate team builds the front end):**

| Stage | Tier | Contents |
| --- | --- | --- |
| 7 | Must | Search and history, dashboard and analytics, "needs attention" queue, one-click acknowledge links, editable transcript corrections, live status updates, consistent error format and request IDs, API examples, Postman collection, integration guide, seed script |
| 8 | Must | Meeting-platform layer (Zoom first), transcript import (Zoom, Teams, Meet), per-meeting "do not process" |
| 9 | Must | Database-backed integration and end-to-end tests, production Docker config, rate limiting on all endpoints, retention, backups and alerts, one-command demo with a measured-accuracy report |
| 10 | Should | Privacy and security: export and deletion, two-factor, SSO, encrypted audio, redaction |
| 11 | Could | Daily-work integrations: minutes approval, digests, escalation, Slack and Teams, Planner and Jira export, calendar |
| 12 | Later | "Ask your meetings", semantic search, analytics, subtasks, multi-organisation, meeting bot |

Known limits today: no web front end (email links use `FRONTEND_BASE_URL`), PDF text in Indian scripts needs extra fonts, real Gmail and Microsoft sending, live WebSocket recording and CSV import against real files have not been exercised.

## Project layout (inside `backend/`)

- `app/api/v1` thin HTTP routes
- `app/services` business rules, verification, pipeline
- `app/integrations` replaceable adapters (LLM, speech, diarization, mail)
- `app/workers` Celery tasks and schedule
- `app/models` database tables; `migrations/` holds the Alembic history
- `app/evaluation` datasets and scoring code
- `app/tests` unit tests
- `scripts/` superuser creation and evaluation tools
- `docs/` architecture and Stage 6 verification notes

The earlier `STAGE6_*.md` files in this folder are patch notes from the Stage 6 iterations and can be kept as history.
