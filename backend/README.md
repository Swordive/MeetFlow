# Meeting Intelligence: backend

AI-powered meeting-to-task automation. This repository is built in stages; the current state is **Stage 3** (architecture and database, authentication and roles, employees/departments/projects, meetings, audio upload and live recording, transcription, speaker diarization and the background pipeline).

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
