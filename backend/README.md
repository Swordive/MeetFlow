# Meeting Intelligence: backend

AI-powered meeting-to-task automation. This repository is built in stages; the current state is **Stage 3** (architecture and database, authentication and roles, employees/departments/projects, meetings, audio upload and live recording, transcription, speaker diarization, the background pipeline, and AI analysis with decisions, tasks and Minutes of Meeting, e-mailed assignments, task tracking and deadline reminders).

## Run locally
```bash
cp .env.example .env            # set SECRET_KEY and JWT_SECRET_KEY to long random values
docker compose up -d db redis
sh scripts/make_initial_migration.sh   # one time: generates migrations/versions/*initial_schema.py. Review and commit it
docker compose up --build       # api (runs `alembic upgrade head`), worker, scheduler
```
- API docs: http://localhost:8001/docs (host port 8001; change in docker-compose.yml)
- Liveness: `GET /health`; readiness (Postgres and Redis): `GET /api/v1/health/ready`

## First-time setup after Stage 2
```bash
docker compose build
docker compose run --rm api alembic revision --autogenerate -m "auth tokens"   # adds refresh_tokens, user_tokens
docker compose run --rm api alembic upgrade head
docker compose run --rm api python scripts/create_superuser.py you@company.com    # prompts for a password
docker compose up
```
Then log in at `/docs` via `POST /api/v1/auth/login`, and use the returned `access_token` with the **Authorize** button.

## Stage 3: meetings and the processing pipeline
```bash
docker compose build
docker compose run --rm api alembic revision --autogenerate -m "meetings pipeline"   # new columns + live_sessions table
docker compose run --rm api alembic upgrade head
docker compose up
```
**Try it with the built-in demo providers** (no ML needed; `WHISPER_PROVIDER=mock`, `DIARIZATION_PROVIDER=mock`):
1. Create employees whose names match the demo script: *Anita Rao*, *Rahul Sharma*, *Priya Nair*.
2. `POST /meetings` (as manager/admin) with those employees in `participant_employee_ids` and `recording_consent_confirmed: true`.
3. `POST /meetings/{id}/upload-audio` with any short real audio file (the mock ignores the content but the file must be valid audio).
4. `POST /meetings/{id}/process`, then poll `GET /meetings/{id}/status`.
5. `GET /meetings/{id}/transcript` and `GET /meetings/{id}/speakers`: the three speakers resolve to the three employees.

**Real transcription and speaker detection:** build with `INSTALL_ML=true` (PowerShell: `$env:INSTALL_ML="true"; docker compose build`), then set `WHISPER_PROVIDER=faster_whisper` (or `openai` with `OPENAI_API_KEY`), `DIARIZATION_PROVIDER=pyannote` and `PYANNOTE_AUTH_TOKEN`. The pyannote token is a Hugging Face token whose account has accepted the terms of `pyannote/speaker-diarization-3.1` (and `pyannote/segmentation-3.0`). Models download on first use into a persistent volume.

**Pipeline behaviour:** processing runs in the Celery worker (queue `pipeline`). Each stage skips work already done, a failure is recorded on the meeting (`status=FAILED`, `failed_stage`, `failure_reason`), and calling `/process` again resumes from the failed stage. Use `from_stage` / `force` to redo a stage deliberately. Voice and introduction matches only ever consider the meeting's participant list; anything uncertain stays unidentified for a human to confirm with `PATCH /meetings/{id}/speakers`.

**Live recording (WebSocket):** `ws://localhost:8001/api/v1/meetings/{id}/live`. Protocol is documented at the top of `app/api/v1/live.py`. First message must be `{"type":"auth","token":"<access token>"}`.

## Stage 4: analysis, tasks and Minutes of Meeting
```bash
docker compose build
docker compose run --rm api alembic revision --autogenerate -m "analysis"   # adds meetings.analysis_json
docker compose run --rm api alembic upgrade head
docker compose up
```
Pipeline order is now TRANSCRIBING, DIARIZING, ANALYZING, EXTRACTING_TASKS, GENERATING_MOM. For a meeting that already finished Stage 3, call `POST /meetings/{id}/process` with `{"from_stage": "ANALYZING"}`; no re-upload is needed.

With `LLM_PROVIDER=mock` the analysis is canned for the demo meeting. For a real model set `LLM_PROVIDER=openai`, `OPENAI_API_KEY`, `LLM_MODEL` (and `OPENAI_BASE_URL` for another OpenAI-compatible provider).

**To get the exact dates from the spec** (Thursday 5 and Friday 6 November), create the demo meeting with `"scheduled_start": "2026-11-02T10:00:00+05:30"`. If a meeting is held on a Friday and someone says "by Friday", the deadline is deliberately flagged as ambiguous instead of guessed.

**What you can read:** `GET /meetings/{id}/decisions` (with transcript evidence), `GET /decisions/{id}`, `GET /meetings/{id}/tasks`, `GET /meetings/{id}/mom` (structured minutes plus the file list), `GET /meetings/{id}/download?format=pdf|docx|html`. `/status` now also reports decision and task counts.

**How tasks are decided:** the model extracts; deterministic code decides. Names are matched against the employee directory (exact, normalised, participant list, speaker, project, department; duplicates are never guessed), deadlines are resolved from the spoken wording using the meeting date and timezone, and a configurable confidence band is computed from the model's score combined with identity, clarity and conflict checks. HIGH tasks are created as `PENDING_VERIFICATION`, ready for Stage 5 to email; MEDIUM tasks are created as `NEEDS_CLARIFICATION` with the reason; LOW items are not tasks and appear under pending issues. Reprocessing never duplicates or deletes tasks.

**Organisation templates:** put `<name>.html.j2` and/or `<name>.docx` in a folder, mount it into the containers and set `MOM_TEMPLATE_DIR`; `organisation_settings.mom_template` selects the name. Anything missing falls back to the built-in `default`.

## Stage 5: assignments, tracking and reminders
**No migration is needed for Stage 5.** Rebuild and restart (the worker now also listens on an `email` queue):
```bash
docker compose build
docker compose up -d
```
Mail goes through `MAIL_BACKEND`: `log` (default, nothing is sent; messages appear in `docker compose logs worker`), `gmail` or `microsoft`.

**Flow.** After a meeting is processed, HIGH-confidence tasks are queued automatically and e-mailed to the employee's directory address, then become `ASSIGNED`. Delivery is tracked in `/notifications/email-history`. A failed e-mail never loses or duplicates a task: the same record is retried with growing delays (up to `EMAIL_MAX_ATTEMPTS`), and a safety-net job re-checks every two minutes.

**Task lifecycle.** `PENDING_VERIFICATION` then `ASSIGNED` (when the e-mail is sent), `ACKNOWLEDGED`, `IN_PROGRESS`, `COMPLETED`. Employees acknowledge, start, complete, add progress notes, or flag a task as unclear. Managers also cancel, reopen, edit deadlines, reassign (the new person gets their own e-mail), and resolve flagged tasks (`POST /tasks/{id}/resolve` supplies the missing assignee or deadline and sends it). Overdue is derived from the deadline and never replaces the real status. Every change is in `GET /tasks/{id}/history`.

**Reminders.** Configured per organisation in `PUT /admin/settings` (`reminder_schedule_hours`, default `[-48, -24, 0, 24]`, anchored at 09:00 on the deadline day in the organisation timezone). A reminder is claimed in the database before it is sent, so it can never go out twice. Reminders that were due before a task was assigned, or that were missed by more than `REMINDER_MAX_LAG_HOURS`, are skipped rather than sent late. Overdue reminders can also notify the employee's manager.

**Connecting Gmail or Microsoft (when you want real e-mail).**
1. Set `TOKEN_ENCRYPTION_KEY` (command in `.env.example`) and `MAIL_BACKEND=gmail` or `microsoft`.
2. Google: create an OAuth client (type *Web application*) in Google Cloud, enable the Gmail API, add the redirect URI `http://localhost:8001/api/v1/integrations/gmail/callback`, and put the client id/secret in `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`. Microsoft: register an app in Microsoft Entra with the redirect URI `.../microsoft/callback`, delegated permissions `Mail.Send` and `User.Read`, and set the `MICROSOFT_*` values (including `MICROSOFT_REDIRECT_URI`).
3. As an administrator call `POST /admin/integrations/gmail/connect` (or `microsoft`), open the returned URL in a browser, sign in as the account that should send the mail and approve. Tokens are stored encrypted. `GET /admin/integrations` shows the state.
Until the account is connected, assignment e-mails fail safely and are retried; nothing is lost.

## Auth model
- Registration is limited to e-mails already in the employee directory (`REGISTRATION_REQUIRES_DIRECTORY_MATCH`) and always creates an `EMPLOYEE`. Elevated roles are granted by an admin via `PATCH /users/{id}/role` (Administrators can grant Manager/Employee; only a Super Administrator can grant or modify Administrator).
- Access tokens are short-lived JWTs; refresh tokens are opaque, stored hashed, rotated on every use, and reuse of an old one revokes the whole session.
- Role and active state are re-checked from the database on every request.
- E-mail verification and password-reset links are written to the log by the `log` mailer in development (`docker compose logs api`). Real delivery arrives with the e-mail integration in Stage 5.

## Migrations
```bash
docker compose run --rm api alembic revision --autogenerate -m "describe change"
docker compose run --rm api alembic upgrade head
docker compose run --rm api alembic downgrade -1
```

## Tests
```bash
pip install -r requirements.txt
pytest
```

## Configuration
All settings come from environment variables (see `.env.example`). AI and e-mail credentials are only needed from Stages 3 to 5; setup instructions for them are added with those stages. Never commit `.env`.

See `docs/ARCHITECTURE.md` for the structure, entity relationships and checklist.
