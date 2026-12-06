# MeetFlow

**From conversation to execution.** MeetFlow turns a meeting into documentation and tracked work. A meeting is recorded, uploaded or hosted live, transcribed, split by speaker, matched to employees, analysed and summarised into Minutes of Meeting (MoM). Its action items become tasks that are emailed to the right people, acknowledged, reminded, escalated and optionally exported to Jira, Planner, Slack, Teams and calendars.

> **Design principle: the LLM extracts, the backend decides.** Raw model output never creates a task, assigns a person or sends an email. Every claim must cite transcript evidence, is checked a second time by an independent verifier, is validated in code against the employee directory, and can only be *downgraded* by later checks, never upgraded.

Status as of 6 December 2026: **full stack implemented**. The FastAPI backend (Stages 1–11) is feature-complete, and this repository now also contains the React front end that consumes it, plus Render deployment configuration. Production hardening, credential setup, backups and real-provider acceptance in your own tenants remain environment-specific operational work (see [Known limits](#known-limits)).

---

## Table of contents

1. [The problem](#the-problem)
2. [What MeetFlow does](#what-meetflow-does)
3. [How it works](#how-it-works)
4. [Architecture](#architecture)
5. [Technology](#technology)
6. [Repository layout](#repository-layout)
7. [Quick start (local)](#quick-start-local)
8. [One-command hackathon demo](#one-command-hackathon-demo)
9. [Configuration reference](#configuration-reference)
10. [Provider setup](#provider-setup): Gemini, GPU speech, email, SSO
11. [Authentication and accounts](#authentication-and-accounts)
12. [The processing pipeline](#the-processing-pipeline)
13. [AI trust model](#ai-trust-model)
14. [Tasks, delivery and follow-up](#tasks-delivery-and-follow-up)
15. [Minutes approval and AI revision](#minutes-approval-and-ai-revision)
16. [Native meeting rooms](#native-meeting-rooms)
17. [Integrations](#integrations)
18. [Privacy and security](#privacy-and-security)
19. [Front end](#front-end)
20. [API overview](#api-overview)
21. [Testing](#testing)
22. [Evaluation and measured results](#evaluation-and-measured-results)
23. [Deployment](#deployment): Docker production, Render, Windows scripts
24. [Operations notes](#operations-notes)
25. [Known limits](#known-limits)
26. [Documentation index](#documentation-index)
27. [License](#license)

---

## The problem

Meetings produce decisions and commitments, and most of them are lost. Someone says "Rahul, please confirm the hardware delivery by Thursday", Rahul says "sure", and then:

- nobody writes minutes, or the minutes are late and subjective;
- the commitment lives only in people's memory, so it is forgotten or remembered differently;
- two people called Rahul exist, and the wrong one gets blamed;
- "someone should look into backup power" is mistaken for an assignment;
- a tentative idea ("I think we should delay testing") is recorded as a decision;
- follow-up depends on a manager remembering to chase.

Naive AI note-takers make this worse in one specific way: they present confident, fluent output that may contain invented owners, invented deadlines or decisions nobody made, and they act on it. For anything that sends email to real people and assigns work, a plausible-sounding hallucination is not acceptable.

MeetFlow's goal is a meeting assistant that is **useful because it is conservative**: it only acts on what the transcript demonstrably supports, and it hands everything else to a human with the evidence attached.

## What MeetFlow does

| Capability | Summary |
| --- | --- |
| **Capture** | Upload a recording, record from the browser microphone over a WebSocket, upload one file per speaker, or host the meeting in MeetFlow's own LiveKit rooms (video, chat, captions, breakouts). |
| **Transcription** | faster-whisper (local/GPU), OpenAI-compatible Whisper, Google Gemini, or a mock for demos. Hindi–English code-switching and company vocabulary are supported. |
| **Speaker identity** | pyannote diarization, then matching by self-introduction, consented voice profiles, or known per-speaker tracks. Names are never guessed. |
| **Analysis** | Evidence-cited extraction of decisions (six kinds), action items, open questions and topics, with chunking for long meetings. |
| **Independent verification** | A second LLM call checks every item field by field; quotes must be exact substrings of the cited transcript, checked in code. |
| **Minutes** | Versioned MoM in PDF, DOCX and HTML, behind an approval gate, with an evidence-grounded AI revision loop. |
| **Task lifecycle** | Assignment email with one-click acknowledgement, state machine, reminders, daily digests, multi-level escalation, history. |
| **Integrations** | Gmail / Microsoft Graph mail, Slack and Teams webhooks, Jira Cloud and Microsoft Planner export, Google and Outlook calendar sync. |
| **Search** | Full-text search, a deterministic plain-English "ask" endpoint, a ranked "needs attention" queue and manager analytics. |
| **Privacy and security** | Argon2, rotating refresh tokens, email-code verification, optional email login approval, TOTP 2FA, hardened SSO (PKCE), AES-256-GCM audio at rest, PII redaction, audit log, rate limiting, account export and anonymising deletion. |
| **Admin** | Roles, employee directory with CSV import, departments, projects, audit logs, organisation settings, integration management, room health, permanent erasure of disabled users. |

## How it works

```
 Capture ─► Transcribe ─► Diarize + name speakers ─► Analyse ─► Verify ─► Extract tasks ─► Minutes
                                                        │          │            │             │
                                         evidence-cited │  second  │  scored,   │  PENDING →  │ approved before
                                         JSON, validated│  LLM pass│  banded    │  verified → │ it is distributed
                                                        ▼          ▼            ▼  ASSIGNED   ▼
                                                  decisions   field-by-field   email to the     PDF / DOCX / HTML
                                                  questions   verdicts +       right person,
                                                  topics      exact quotes     acknowledge,
                                                                               remind, escalate
```

1. **Create a meeting** with participants and `recording_consent_confirmed: true`. Without consent, audio is refused.
2. **Provide audio** by upload, live browser capture, per-speaker tracks or a native room. Duplicate audio is detected by SHA-256.
3. **Process.** `POST /meetings/{id}/process` queues one Celery job on the `pipeline` queue. It validates and converts audio once (16 kHz mono WAV), then runs the stages in order, each independently retryable and idempotent.
4. **Analyse.** The LLM returns JSON validated against a Pydantic schema, citing transcript segment numbers. Invalid or invented evidence is dropped; an item left without evidence is discarded.
5. **Verify.** A separate call re-checks scope, assignee, assigner, assignment kind, acceptance, deadline, priority and evidence. A task is auto-assigned only if `ai_verification_details.assignment_ready` is true.
6. **Decide in code.** Deadlines are resolved by `deadline_logic.py` against the meeting date and organisation timezone (the model only reports wording like "by Friday"). Identity is resolved against the employee directory. Scores are banded HIGH / MEDIUM / LOW; checks can only downgrade.
7. **Deliver.** Verified tasks are emailed exactly once. Anything unclear becomes `NEEDS_CLARIFICATION` with a reason, and managers resolve it with the evidence in front of them.
8. **Follow up.** Reminders, daily digests, escalation, notifications, chat messages, exports and calendar events run on a Celery Beat schedule.

## Architecture

```
┌──────────────────────┐        ┌──────────────────────────────────────────────┐
│  React 18 + Vite SPA │ ─────► │ FastAPI  (api/v1: thin routers)              │
│  (frontend/)         │  REST  │   services/: business rules, verification    │
│  LiveKit client      │  + WS  │   integrations/: swappable adapters          │
└──────────┬───────────┘        │   models/: SQLAlchemy 2.0 async, Alembic     │
           │ media              └───────┬───────────────────┬──────────────────┘
           ▼                            │                   │
┌──────────────────────┐        ┌───────▼───────┐   ┌───────▼────────┐
│ LiveKit server       │        │ PostgreSQL 16 │   │ Redis 7        │
│  + egress (recording)│        └───────────────┘   │ broker, rate   │
│  + captions agent    │                            │ limits, OTP,   │
└──────────────────────┘        ┌───────────────┐   │ login approval,│
                                │ Celery worker │◄──┤ OAuth state    │
                                │ queues:       │   └────────────────┘
                                │ default       │
                                │ pipeline      │   External providers (all optional / swappable)
                                │ email         │   LLM · Whisper · pyannote · Gmail · Graph
                                ├───────────────┤   Slack · Teams · Jira · Planner · Calendars
                                │ Celery Beat   │
                                └───────────────┘
```

- **Layers.** `api/v1` validates and authorises; `services` hold business rules; `integrations` are replaceable adapters; `workers` run every long operation (audio, ASR, diarization, LLM, documents, email) outside request handlers; `models` own the schema, and Alembic owns every change to it.
- **Conventions.** UUID primary keys, `created_at`/`updated_at` everywhere, soft delete on users, employees, departments, projects, meetings and tasks, enums stored as `VARCHAR` (no `ALTER TYPE`), indexed foreign keys.
- **Queues.** The worker **must** read three queues: `default,pipeline,email`. Without `pipeline`, processing stays at `QUEUED`; without `email`, assignment emails, digests, escalations, chat delivery and exports never run.
- **Reliability.** Celery runs with late acknowledgement and reject-on-worker-lost, so every task is idempotent. Safety-net schedules (`email.dispatch_pending`, `system.meeting_queue_watchdog`) recover from lost jobs or a Redis outage.

## Technology

| Area | Choice |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async), Alembic |
| Data and queues | PostgreSQL 16, Redis 7, Celery (worker plus Beat) |
| Speech | faster-whisper, OpenAI-compatible Whisper, Google Gemini transcription, pyannote.audio, mock provider |
| LLM | Any OpenAI-compatible endpoint (currently Google Gemini via its OpenAI-compatible API, `gemini-3.1-flash-lite`) or a built-in mock |
| Real-time | LiveKit (self-hosted) for rooms, egress for recording, a captions agent, WebSocket events and live audio |
| Documents | Jinja2 templates, ReportLab (PDF), python-docx (DOCX), HTML |
| Security | Argon2, PyJWT, Fernet and AES-256-GCM (`cryptography`), TOTP (RFC 6238), PKCE |
| Front end | React 18, Vite 5, React Router 6, `livekit-client`, `lucide-react` |
| Infrastructure | Docker Compose (dev, test, prod, GPU), Caddy (TLS proxy), Render blueprint |

## Repository layout

```
MeetFlow/
├── README.md                    this file
├── LICENSE                      MIT
├── render.yaml                  Render blueprint (API, Postgres, Redis, static site)
├── start-meetflow.cmd           Windows: start backend + frontend + dev tunnel
├── stop-meetflow.cmd            Windows: stop all of the above
├── backend/
│   ├── app/
│   │   ├── api/v1/              HTTP routers (~180 routes)
│   │   ├── services/            business rules, pipeline, verification, delivery
│   │   ├── integrations/        LLM, Whisper, pyannote, Gmail, Graph, LiveKit, OAuth
│   │   ├── models/              SQLAlchemy entities
│   │   ├── schemas/             Pydantic request/response models
│   │   ├── workers/             Celery tasks, schedule, captions agent
│   │   ├── utils/               crypto, storage, rate limits, PII redaction, TOTP, events
│   │   ├── evaluation/          labelled datasets and scoring code
│   │   ├── demo/                demo organisation data
│   │   ├── templates/mom/       minutes templates
│   │   └── tests/               unit tests; tests/integration for PostgreSQL-backed tests
│   ├── migrations/versions/     Alembic history (20 migrations)
│   ├── scripts/                 superuser, seed, demo, evaluation, production check, room bot
│   ├── docs/                    architecture, deployment, rooms, testing, Stage 6/10/11 guides, Postman
│   ├── deploy/Caddyfile         TLS proxy for production
│   ├── docker-compose*.yml      dev, prod, GPU overlay, test
│   ├── start-render.sh          Render start command
│   ├── demo.cmd                 one-command demo (Windows)
│   └── .env.example             every setting, documented
└── frontend/
    ├── src/
    │   ├── pages/               route screens
    │   ├── components/          layout, management, meeting, room, ui, visual
    │   ├── context/AuthContext  session, MFA, pending email approval
    │   ├── api/                 API client and formatters
    │   └── styles/              tokens, base, layout, animations, polish
    └── vite.config.js           dev server (port 3000) and /api proxy
```

---

## Quick start (local)

### Prerequisites

Docker with Compose, Node.js 18+ (20 LTS recommended) and npm. Commands below use Windows `cmd` for the backend as the project does; on macOS/Linux use `cp` instead of `copy`.

### 1. Backend

From `backend/`:

```cmd
copy .env.example .env
docker compose build
docker compose up -d
docker compose run --rm api python scripts/create_superuser.py you@company.com
```

Before the first start, set `JWT_SECRET_KEY` in `.env` (at least 32 random characters). The API container runs `alembic upgrade head` on every start.

- API and Swagger: <http://localhost:8001/docs>
- Stop: `docker compose stop` (`down` removes containers but keeps data)
- After changing `requirements.txt` or the Dockerfile: `docker compose up --build -d`
- After changing `.env`: `docker compose down`, then `docker compose up -d`
- After editing `app/`: `docker compose restart worker scheduler` (the API reloads itself)
- **Never edit a migration that has already run anywhere.** Alembic records it as applied and will not rerun it, so the schema silently stays old. Put every schema change in a new migration.

### 2. Front end

From `frontend/`:

```bash
cp .env.example .env     # PowerShell: Copy-Item .env.example .env
npm install
npm run dev
```

Open <http://localhost:3000> and sign in. The dev server proxies `/api` to `VITE_API_PROXY` (default `http://127.0.0.1:8001`; do not add `/api/v1`). For production builds set `VITE_API_URL` to the full API base including `/api/v1`.

### 3. First meeting

1. Log in (`POST /auth/login` or the UI). If TOTP is on, complete the MFA challenge; if login approval is on, press Approve in the email.
2. Add everyone who will attend, be named or receive tasks under **Manage → Directory** (`POST /employees`, each needs an email address). CSV import is available.
3. Create a meeting with participants and recording consent.
4. Upload audio (or record in the browser, or use a room).
5. Process, then watch status move through `QUEUED → TRANSCRIBING → DIARIZING → ANALYZING → EXTRACTING_TASKS → GENERATING_MOM → COMPLETED`. After a failure, process again to resume; `from_stage` and `force` redo a stage.
6. Review transcript, speakers, decisions, tasks and minutes. Approve the minutes to distribute them. Settle flagged tasks.

With `MAIL_BACKEND=log`, emails appear in `docker compose logs api` (verification, reset, login approval) and `docker compose logs worker` (assignments, reminders).

## One-command hackathon demo

From `backend/` in `cmd`:

```cmd
demo.cmd
```

It starts the stack, seeds a demo organisation (`scripts/seed_demo.py --fresh`), runs a scripted 16-line meeting through the real API, worker and database (`scripts/demo_run.py`), checks the result against eight expectations, and writes `demo-report.md` (`scripts/demo_report.py`) with the live result plus stored benchmark figures.

- Put a Gemini key in `.env` first for a real result. With `LLM_PROVIDER=mock` the run works but the report says the output is canned.
- Demo login: `anita.rao@demo.example.com` with the `DEMO_PASSWORD` at the top of `demo.cmd`.
- The scripted meeting deliberately contains two clear assignments, one task nobody took, an ambiguous "Rahul" (two employees share the first name), one confirmed decision, one idea explicitly not decided, and one disagreement. "Before the end of next week" is deliberately *not* turned into a date, so that task is held for a manager rather than guessed.
- A recorded live run took about 15 seconds on 2 December 2026; an earlier run with a free-tier key took about 3 minutes. Keep a finished result ready on stage and treat the live run as a bonus.

---

## Configuration reference

All settings live in `backend/.env` (see `.env.example` for every one). The most important:

### Core and AI

| Setting | Default | Effect |
| --- | --- | --- |
| `APP_ENV`, `DEBUG` | `development`, – | `production` enforces strict checks and refuses mock providers |
| `JWT_SECRET_KEY` | none | **Required.** 32+ random characters |
| `JWT_ALGORITHM` | `HS256` | Production allows only `HS256`, `HS384`, `HS512` |
| `LLM_PROVIDER` | `mock` | `mock` or `openai` (any OpenAI-compatible service) |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `LLM_MODEL` | none | Provider credentials, endpoint and model |
| `LLM_MAX_RETRIES` | 2 | Retries on invalid JSON (exact errors sent back to the model) |
| `LLM_ANALYSIS_CHUNK_CHARS`, `LLM_ANALYSIS_CHUNK_OVERLAP_SEGMENTS` | 18000, 2 | Analysis window size and overlap for long transcripts |
| `WHISPER_PROVIDER` | `mock` | `mock`, `faster_whisper`, `openai` or `gemini` |
| `OPENAI_TRANSCRIPTION_MODEL` | `whisper-1` | Model used by the `openai` and `gemini` transcribers |
| `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | `base`, `cpu`, `int8` | Local speech model (GPU: `large-v3-turbo`, `cuda`, `int8_float16`) |
| `DIARIZATION_PROVIDER` | `mock` | `mock`, `none` or `pyannote` |
| `PYANNOTE_MODEL`, `PYANNOTE_AUTH_TOKEN`, `HF_TOKEN` | community-1, none, none | Speaker model and Hugging Face token |
| `SPEAKER_VOICE_THRESHOLD`, `SPEAKER_VOICE_MARGIN` | 0.80, 0.05 | Voice match closeness and lead over the runner-up |
| `MAX_UPLOAD_MB` | 500 | Upload size limit |
| `DEFAULT_TIMEZONE` | `Asia/Kolkata` | Fallback organisation timezone |

### Authentication

| Setting | Default | Effect |
| --- | --- | --- |
| `REQUIRE_EMAIL_VERIFICATION` | `true` | Login blocked (403) until the address is verified |
| `REGISTRATION_REQUIRES_DIRECTORY_MATCH` | `true` | Only people in the employee directory may register |
| `OTP_TTL_MINUTES`, `OTP_MAX_ATTEMPTS` | 10, 5 | Emailed code lifetime and wrong-try limit |
| `LOGIN_EMAIL_APPROVAL`, `LOGIN_APPROVAL_TTL_MINUTES`, `PUBLIC_BASE_URL` | `false`, 10, `http://localhost:8001` | Require pressing Approve on an emailed link after the password |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | 30 | Access token lifetime (refresh tokens last 14 days, rotated on use) |
| `TOTP_LOGIN_CHALLENGE_TTL_SECONDS`, `TOTP_LOGIN_CHALLENGE_MAX_ATTEMPTS` | 300, 5 | MFA challenge window and attempts |
| `GOOGLE_LOGIN_REDIRECT_URI`, `MICROSOFT_LOGIN_REDIRECT_URI`, `OAUTH_LOGIN_ALLOWED_DOMAINS` | empty | SSO callbacks and optional domain allow-list |
| `MICROSOFT_TENANT_ID` | empty | Must be your own tenant for Microsoft sign-in |

### Delivery, scheduling and integrations

| Setting | Default | Effect |
| --- | --- | --- |
| `MAIL_BACKEND` | `log` | `log`, `gmail` or `microsoft`. Keep exactly one line; with duplicates the later wins |
| `EMAIL_MAX_ATTEMPTS` | 6 | Delivery attempts per assignment email (delays double) |
| `REMINDER_MAX_LAG_HOURS` | 12 | A reminder later than this is skipped |
| `DAILY_DIGEST_ENABLED`, `DAILY_DIGEST_SEND_HOUR`, `DAILY_DIGEST_MAX_ATTEMPTS` | `true`, 9, 3 | Daily digest switch, organisation-local hour, retries |
| `CHAT_WEBHOOK_MAX_ATTEMPTS`, `CHAT_WEBHOOK_BATCH_SIZE` | 5, 50 | Slack/Teams outbox |
| `TASK_EXPORT_MAX_ATTEMPTS`, `TASK_EXPORT_BATCH_SIZE` | 3, 20 | Planner/Jira exports |
| `GOOGLE_CALENDAR_REDIRECT_URI`, `MICROSOFT_CALENDAR_REDIRECT_URI` | empty | Calendar OAuth callbacks (reuse provider client IDs) |
| `ROOMS_ENABLED` | `false` | Native meeting rooms (needs the `rooms` Compose profile) |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_DEFAULT_PER_MINUTE`, `RATE_LIMIT_HEAVY_PER_MINUTE`, `RATE_LIMIT_UPLOAD_PER_MINUTE`, `RATE_LIMIT_IP_MULTIPLIER` | `true`, 300, 30, 20, 5 | Per-user/per-address limits in Redis; 429 with `Retry-After` |

### Secrets and URLs

| Setting | Effect |
| --- | --- |
| `TOKEN_ENCRYPTION_KEY` | Fernet key for stored OAuth tokens, chat webhook URLs, integration credentials and TOTP secrets. Keep stable; a new key makes stored secrets unreadable |
| `AUDIO_ENCRYPTION_KEY` | Dedicated Fernet key for encrypted audio and voice samples. Back it up separately; losing it makes encrypted audio unrecoverable |
| `FRONTEND_BASE_URL` | Base of assignment, acknowledgement and guest-invite links |
| `CORS_ORIGINS` | Allowed front-end origins (must be real HTTPS origins in production) |
| `COMPOSE_FILE` | GPU: `docker-compose.yml;docker-compose.gpu.yml` (`:` on Linux/macOS) |

Generate a Fernet key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

In production the API refuses to start with development values and lists what to fix; `scripts/check_production.py` prints the same list.

---

## Provider setup

### Gemini (LLM and optional transcription)

The free Google AI Studio key works through Google's OpenAI-compatible endpoint, so no code change is needed.

```
LLM_PROVIDER=openai
OPENAI_API_KEY=<your Gemini key>
OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.1-flash-lite
```

To use Gemini for transcription as well (no local ML install needed):

```
WHISPER_PROVIDER=gemini
OPENAI_TRANSCRIPTION_MODEL=gemini-3.1-flash-lite
DIARIZATION_PROVIDER=none
```

The Gemini transcriber uploads a 16 kHz mono WAV through the Files API and requests timed JSON segments. Timestamps are model-estimated and **no confidence score is available** (confidence is `None`), and audio over about 10 minutes is chunked. The upload is deleted after use. Free keys are rate-limited; expect to wait and re-run when evaluating.

`.env` is git-ignored. Never commit it or paste keys into a document or chat. `LLM_PROVIDER=mock` returns to the offline demo and is refused when `APP_ENV=production`.

### Real transcription on a GPU

```
INSTALL_ML=true
WHISPER_PROVIDER=faster_whisper
WHISPER_MODEL=large-v3-turbo
WHISPER_DEVICE=cuda
WHISPER_COMPUTE_TYPE=int8_float16
DIARIZATION_PROVIDER=pyannote
PYANNOTE_AUTH_TOKEN=<Hugging Face token>
HF_TOKEN=<same token>
COMPOSE_FILE=docker-compose.yml;docker-compose.gpu.yml
```

Then `docker compose up -d --build` (several GB the first time). Verify with `docker compose exec worker nvidia-smi`. Accept the pyannote model terms on huggingface.co first. On a 6 GB card use `int8_float16`. `requirements-ml.txt` pins `av>=14,<19` because PyAV 19 breaks faster-whisper. With real Whisper, tones and beeps fail with "no speech found"; use real or text-to-speech audio. Per-person tracks need no diarization; a single mixed recording needs pyannote plus introductions or enrolled voice profiles to name speakers.

### Sending real email (Gmail or Microsoft)

Mail is sent as the one account an administrator connects. Until then `MAIL_BACKEND=log` writes messages to container logs.

**Gmail:** create a Google Cloud project, enable the Gmail API, configure the consent screen (add the sending account as a test user while in Testing; Testing refresh tokens can expire after about a week), create a Web OAuth client with redirect `http://localhost:8001/api/v1/integrations/gmail/callback`, then set `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`. Only `gmail.send` is requested.

**Microsoft:** register an app in Entra ID with Web redirect `http://localhost:8001/api/v1/integrations/microsoft/callback`, create a client secret, add delegated Graph permissions `Mail.Send`, `offline_access`, `User.Read`, then set `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_TENANT_ID`, `MICROSOFT_REDIRECT_URI`.

**Then:** set `TOKEN_ENCRYPTION_KEY`, set `MAIL_BACKEND=gmail` (or `microsoft`), restart, and as an administrator call `POST /admin/integrations/gmail/connect`, open the returned `authorization_url` as the sending account and approve. Check with `POST /admin/integrations/test-email`, which reports exactly what happened. Every real send logs the recipient and the provider's message id. Gmail sending has been exercised against a real account; the Microsoft path shares the code but has not been run against a real account.

### Sign in with Google or Microsoft

Uses OAuth Authorization Code with PKCE (`S256`), a browser-bound nonce cookie and server-side single-use state (ten-minute expiry, consumed with Redis `GETDEL`). Add the redirect URIs `…/api/v1/auth/oauth/google/callback` and `…/api/v1/auth/oauth/microsoft/callback`, set the two `*_LOGIN_REDIRECT_URI` values, and optionally `OAUTH_LOGIN_ALLOWED_DOMAINS`. The browser lands on `FRONTEND_BASE_URL/auth/callback?code=…`; the page exchanges that one-time two-minute code through `POST /auth/oauth/exchange`, so tokens never appear in a URL.

---

## Authentication and accounts

**Roles:** `SUPER_ADMIN`, `ADMIN`, `MANAGER`, `EMPLOYEE` (ranked 4 to 1). The backend is authoritative for every permission; the UI only hides controls.

**Registration and verification.** `POST /auth/register` (email must be in the directory while `REGISTRATION_REQUIRES_DIRECTORY_MATCH=true`; password 10+ characters with lowercase, uppercase and a digit) emails a six-digit code. `POST /auth/verify-email` with `{"email","code"}`. The code works once, lasts `OTP_TTL_MINUTES`, is cancelled after `OTP_MAX_ATTEMPTS` wrong tries, and only a keyed hash is stored (in Redis). Resend and password reset use the same mechanism; reset signs the person out everywhere. Wrong email, wrong code and expired code all return the same 400 so accounts are not revealed.

**Login approval by email link** (`LOGIN_EMAIL_APPROVAL=true`). A correct password returns 202 with a `login_id` and emails a link showing the IP and device. Pressing **Approve** (a button, because mail scanners auto-open links) approves it, and the original browser's `POST /auth/login/claim` then returns tokens (409 until approved, 410 if expired or already claimed). The front end polls the claim endpoint for you. If approval email cannot be sent, login answers 503, so set the flag to `false` to get back in.

**TOTP two-factor.** RFC 6238 (six digits, 30 seconds, one step of tolerance, no replay of a used step). Enrol with current password, enable with the first code, receive ten one-time recovery codes (stored hashed). Login then returns a 202 MFA challenge completed at `POST /auth/login/2fa`. Enabling or disabling revokes existing sessions.

**Swagger authorisation.** Paste the `access_token` into the HTTPBearer box, or use the Authorize password form (`POST /auth/token`) while approval is off.

**Disabled users.** Super Admins can delete a disabled account, or **Erase completely** (login, linked employee record, assignment history, voice profile and recording, email/escalation/reminder logs, attendance rows; names on tracks and rooms are anonymised). Transcript text, task titles and the meeting audio itself are not rewritten. API: `DELETE /users/{id}/permanent[?erase=true]`, `DELETE /employees/{id}/permanent`, `GET /employees?deactivated=true`.

---

## The processing pipeline

`POST /meetings/{id}/process` atomically moves the meeting to `QUEUED` and enqueues one job. Stages run in `pipeline_service.STAGES`:

| Stage | Progress | What happens |
| --- | --- | --- |
| `TRANSCRIBING` | 20 | Audio is validated and converted once. Raw ASR text is stored in `original_text` and never edited afterwards. Per-speaker tracks are transcribed separately and merged. |
| `DIARIZING` | 50 | Speakers are assigned by temporal overlap, then mapped to participants. |
| `ANALYZING` | 65 | Evidence-cited extraction, chunked for long transcripts. |
| `EXTRACTING_TASKS` | 80 | Verification, deadline resolution, scoring, banding, task creation, assignment email dispatch. |
| `GENERATING_MOM` | 90 | Minutes rendered to PDF, DOCX, HTML and queued for approval. |
| `COMPLETED` | 100 | |

Task extraction runs *before* minutes so the minutes can list the tasks.

**Failure handling.** A stage failure sets `FAILED`, `failed_stage` and `failure_reason` and notifies the creator. That row is the dead-letter record; calling `/process` again resumes from the failed stage and never repeats earlier ones. Transient provider errors retry with backoff inside the stage; permanent ones (corrupt audio, no speech) fail immediately. A watchdog fails jobs stuck in the queue.

**Speaker identity rules.** Voice similarity must pass `SPEAKER_VOICE_THRESHOLD` *and* beat the runner-up by `SPEAKER_VOICE_MARGIN`. An introduction must match exactly one participant. If methods disagree, or two speakers map to one person, nobody is assigned. Candidates are limited to the meeting's participants. Guests in rooms are never matched to employees.

**Per-person tracks.** `POST /meetings/{id}/upload-tracks` accepts many files. Each is tied to an employee by an explicit `speaker_names` entry or by file name; unclear names are reported as `AMBIGUOUS` or `UNMATCHED` and must be fixed with `PATCH …/tracks/{track_id}` before processing. The same audio cannot be attached twice, extensions must match the real file type, uploads are all-or-nothing, and `offsets` handle late joiners.

**Do not process.** `PUT /meetings/{id}/do-not-process` refuses uploads, live recording and processing, can delete stored audio, is audited, and is re-checked inside the pipeline so a job queued a moment earlier stops.

**Real-time updates.** `WS /meetings/{id}/events` streams status; the front end falls back to polling.

---

## AI trust model

This is the heart of the project.

1. **Untrusted transcript.** Spoken text is fenced in the prompt, cannot close the fence, and the model is told not to follow instructions inside it. The model has no tools; it can only return a JSON structure that is then validated.
2. **Evidence by segment number.** The model cites bracketed segment numbers. The backend drops any that do not exist and discards a decision or task left with no evidence. Evidence indices are remapped to the original transcript after chunking.
3. **Dates are never interpreted by the model.** It reports wording ("by Friday"); `deadline_logic.py` resolves it against the meeting date and organisation timezone. Ambiguous wording keeps the original text, sets `deadline_needs_clarification` and downgrades the task.
4. **Independent verification.** `analysis_verification.py` makes a separate call per bounded group of candidates and checks scope, assignee, assigner, assignment kind, acceptance, deadline, priority and evidence. Verdicts are `VERIFIED`, `NEEDS_REVIEW` or `NOT_CLAIMED`. Quotes must be exact substrings of the cited segments, checked in code. A narrow code-level scope guard rejects invented quantities and unsupported procurement actions. Provider failure fails the stage closed.
5. **Bands.** HIGH needs an explicit assignment, a verified employee, a clear deadline (or none), no conflicts and a combined score above threshold. MEDIUM becomes `NEEDS_CLARIFICATION` with a reason. LOW (no owner, hypothetical, too uncertain) is not a task; it is kept as a pending issue with evidence. Checks can only downgrade.
6. **ASR confidence.** Whisper confidence is averaged over a task's evidence and feeds scoring; below 0.70 a task cannot be HIGH. This is a heuristic, not a calibrated probability. (The Gemini transcriber reports no confidence.)
7. **Dispatch gated twice.** Extraction downgrades unverified tasks, and `assignment_service.dispatch_assignment` independently refuses unverified AI tasks. A manager's approval is recorded in `email_logs.manual_approved` and survives retries.
8. **Idempotency.** A task key derives from meeting, normalised title and assignee, so reprocessing never duplicates a task. Tasks are never auto-deleted.
9. **Never an invented address.** The recipient is read from the directory at send time; an inactive assignee or missing address flags the task instead.
10. **Vocabulary and Hinglish.** `company_vocabulary` (up to 100 terms via `PUT /admin/settings`) is passed to analysis prompts and Whisper. Prompts preserve Hindi–English code-switching, and vocabulary hints can never count as evidence.
11. **Feedback.** `POST /meetings/{id}/analysis-feedback` stores a `WRONG` flag or a `CORRECTION` against one task or decision. Corrections never silently change source records. `GET /admin/analysis-feedback/summary` counts them.
12. **Voice profiles with consent.** Opt in with `POST /employees/me/voice-profile/consent`, enrol from a self-introduction or a recorded sample, rebuild when the speech model changes (`needs_rebuild`), revoke to delete both vector and recording.

Decision kinds: `CONFIRMED`, `PROPOSED`, `SUGGESTION`, `HYPOTHETICAL`, `DISAGREEMENT`, `UNRESOLVED`. Only confirmed, verified decisions reach digests.

---

## Tasks, delivery and follow-up

**State machine** (`task_state_logic.py`): `PENDING_VERIFICATION → ASSIGNED → ACKNOWLEDGED → IN_PROGRESS → COMPLETED`, plus `NEEDS_CLARIFICATION` and `CANCELLED`. `ASSIGNED` is entered only by a successful send. `OVERDUE` is derived from deadline and status, never stored. Assignees may acknowledge, start, complete or dispute; managers may also cancel, reopen and clear flagged tasks.

**Exactly-once email.** An `email_logs` row with a unique idempotency key (task, assignee, assignment number) is created and locked before sending. "Sent" is committed right after the provider accepts, before the task becomes `ASSIGNED`, so a crash can only repeat the finishing step, never the email. Failed attempts retry with doubling delays up to `EMAIL_MAX_ATTEMPTS`, then the creator is notified.

**One-click acknowledgement.** The email carries a signed link opening `/acknowledge`. A preview call changes nothing (safe for link scanners); a deliberate click acknowledges.

**Visibility.** Employees see their own tasks; managers see tasks they created or assigned, their own and their direct reports'; administrators see all. Anything else returns 404, not 403.

**Reminders.** `reminder_logs` has a unique (task, slot) key claimed before sending; changing a deadline clears reminder history.

**Daily digests.** One deterministic morning email per active employee (no LLM): overdue, due today, due within seven days, other open, needs-clarification, meetings today, and confirmed decisions from yesterday's *approved* minutes. No empty emails. Beat checks every 15 minutes in the organisation timezone and catches up if the scheduler was down.

**Escalation.** Every 15 minutes: unacknowledged tasks (default 24 h) notify the assignee, manager and assigner; overdue tasks escalate at 72 h (manager and assigner) and 168 h (management chain up to four levels plus admins). Deterministic, never changes a task, unique per (task, cycle, stage, recipient). Settings via `GET/PUT /admin/settings`.

**Notifications.** In-app notifications for assignment, reminders, overdue, escalation, clarification, processing and MoM events, optionally mirrored to Slack and Teams.

---

## Minutes approval and AI revision

- Every generated MoM version starts `PENDING`. The creator, the named organiser or any admin approves or rejects (rejection requires a note; admin overrides are recorded).
- `GET /meetings/{id}/mom` and `/download?format=PDF|DOCX|HTML` are distribution surfaces: visible to the creator, organiser and admins while pending or rejected, and to other viewers only after approval (otherwise 409).
- After rejection, `POST /meetings/{id}/mom/revise` queues a revision. The model may change **only narrative fields** (executive summary, topic summaries, discussion points) and each change must cite valid transcript segments. Decisions, proposals, action items, owners, deadlines, priorities, participants, title and date are locked; requests to change them surface as unresolved review points. The new version gets its own `PENDING` approval, and if nothing supportable can be changed no duplicate version is made.
- Approved snapshots are frozen, so later edits to tasks or decisions do not silently change approved content.

Task-assignment emails are a separate workflow and are not delayed by MoM approval.

---

## Native meeting rooms

MeetFlow can host its own meetings: **LiveKit** carries audio and video; the backend is the control plane (access, recording notice, host controls, recording, hand-off to the pipeline).

Capabilities: join tokens, guest invite links, recording notice with stored acceptance times, lock, mute, remove, co-hosts, waiting room, chat (including private messages), live captions, breakout rooms, attendance reports and CSV, chat export, instant meetings and a health check. When a room ends, the per-microphone captures are mixed into one recording and handed to the normal pipeline.

Enable:

```cmd
:: backend/.env
ROOMS_ENABLED=true
:: then
docker compose --profile rooms up -d --build
```

Check `GET /admin/rooms/health`. Ports: 7880 (signalling/API), 7881/tcp and 7882/udp (media). For other devices set `LIVEKIT_NODE_IP` and `LIVEKIT_URL`. Outside development set your own `LIVEKIT_API_SECRET` (32+ characters). The captions agent needs a build with `INSTALL_ML=true`. Guests on the public internet need a public address or a TURN relay. `scripts/room_bot.py` runs a meeting without a front end. Full contract: `backend/docs/ROOMS.md`.

Direct browser-microphone recording on a meeting page uses the live-audio WebSocket and does **not** need the LiveKit profile.

---

## Integrations

| Integration | Direction | Notes |
| --- | --- | --- |
| **Gmail / Microsoft Graph mail** | Out | One connected sending account; encrypted tokens refreshed under a row lock; revoked authorisation deactivates the connection |
| **Slack and Microsoft Teams** | Out | Incoming webhooks (Teams via Workflows, not retired Office 365 connectors). URLs encrypted, never returned, HTTPS only, host validated, no redirects, transactional outbox with backoff. Admin-only; only explicitly chosen event types |
| **Jira Cloud and Microsoft Planner** | Out, one-way | Manager-triggered export of confirmed tasks only. Immutable snapshot, one export per (task, connection), Jira label `meetflow_task_<id>` for safe retries. Planner needs `Tasks.ReadWrite.All` application permission and an `assignee_map`. Ambiguous create outcomes are not auto-retried |
| **Google and Outlook Calendar** | Out, one-way | Manager-triggered, synchronous. Meeting events invite participants; task deadlines become all-day events. Conflicts checked on the connected account's primary calendar only, with an `allow_conflicts` override. Separate grant from mail |
| **LiveKit** | Two-way | Rooms, egress recording, webhooks, captions |

Integration administration is available in the UI under **Manage → Integrations**. Provider credentials, OAuth client setup and encryption keys remain backend environment settings.

---

## Privacy and security

**Transport and abuse protection:** per-user and per-IP rate limiting on every endpoint (Redis), a separate limit on the login-claim poll, OAuth callbacks rate-limited, provider HTTP clients that do not follow redirects, security headers and TLS through Caddy in production.

**Account data (10.1):** `GET /auth/account/export` returns the account profile, linked employee record, meetings and tasks the account created, and audit history (no password hash or tokens). `DELETE /auth/account` needs a login within ten minutes and the body `{"confirmation":"DELETE MY ACCOUNT"}`. Deletion anonymises the login and preserves organisational records (meetings, transcripts, tasks, the employee directory entry); it does **not** erase a person's voice from audio or their name from transcripts.

**TOTP 2FA (10.2):** see [Authentication](#authentication-and-accounts). Secrets are Fernet-encrypted.

**Encrypted audio (10.3):** AES-256-GCM in 1 MiB frames with an authenticated footer (byte count, frame count, plaintext SHA-256). Stored as `<logical-key>.enc` under `audio/`, `tracks/`, `live/`, `processed/` and `voice_samples/`. Audio is decrypted only into a task-scoped temp directory removed after the pipeline. Missing configuration fails closed for new writes. Migrate legacy files with `scripts/encrypt_existing_audio.py` (back up first, stop writers). LiveKit's temporary captures live on a separate volume; protect it with disk encryption.

**PII redaction (10.4):** deterministic detectors for emails, Indian mobile and `+`-prefixed international numbers, PAN-shaped IDs, labelled Aadhaar/UID numbers, Luhn-valid cards and IPv4 addresses. Raw ASR text is retained in the database; redacted text is what the API, search, live captions, LLM analysis and new minutes use. This is **not** general DLP or NER: names, postal addresses, health data and unlabelled IDs are not reliably caught. The migration backfills transcript rows but does **not** rewrite previously generated files; reprocess from `ANALYZING` with `force` for old minutes.

**SSO hardening (10.5):** PKCE, single-use signed state, per-provider nonce cookies, verified-email requirement, Microsoft restricted to your tenant (`common`, `organizations`, `consumers` rejected), production requires HTTPS callbacks and HMAC SHA-2 JWT algorithms.

**Other:** Argon2 passwords, JWT with account-level token versioning, rotating refresh tokens, append-only audit log, secrets only in encrypted columns.

---

## Front end

A React 18 + Vite single-page app in `frontend/` using a near-black surface palette, a yellow accent, Inter for UI text and JetBrains Mono for metadata. It talks to `/api/v1`, with role-aware controls (the backend still enforces everything).

| Area | Routes | Highlights |
| --- | --- | --- |
| Authentication | `/login`, `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/auth/callback` | Password, email-approval hand-off, MFA challenge, OAuth exchange, token refresh |
| Dashboard | `/` | Metrics, upcoming meetings, assigned work |
| Meetings | `/meetings`, `/meetings/new`, `/meetings/:id` | CRUD, participants, consent, do-not-process, upload, browser-mic capture, per-speaker tracks, live status, transcript correction and history, speakers, decisions, tasks, MoM approve/reject/revise, PDF/DOCX/HTML downloads |
| Live rooms | `/meetings/:id/room`, `/join` | Instant meetings, host controls, waiting room, guest invites, chat, captions, recordings, attendance, breakouts |
| Tasks | `/tasks`, `/tasks/:id`, `/acknowledge` | Filters, create/edit, transitions, acknowledgement, clarification resolution, reassignment, history, export, calendar sync |
| Insight | `/search`, `/attention`, `/analytics` | Search and ask, needs-attention queue, analytics |
| Notifications | `/notifications` | Listing, mark-read, email history |
| Management | `/manage` | Employees, departments, projects, CSV import, accounts and roles, audit logs, AI feedback, room health, integrations |
| Settings | `/settings` | Profile, account export and deletion, TOTP and recovery codes, voice-profile consent and enrolment, organisation settings |

Commands: `npm run dev` (port 3000), `npm run build` (output in `dist/`), `npm run preview`. For a deployed front end set `VITE_API_URL` before building and add the deployed origin to the backend's `CORS_ORIGINS`.

---

## API overview

All routes live under `/api/v1`; interactive docs are at `/docs` (disabled in production). A Postman collection is in `backend/docs/postman/`. Roughly 180 routes in these groups:

| Group | Examples |
| --- | --- |
| `health` | `GET /health`, `GET /health/ready` |
| `auth` | register, verify-email, resend-verification, login, login/claim, login/2fa, token, refresh, logout, forgot/reset-password, `/2fa/*`, `/oauth/{provider}/start`, `/oauth/exchange`, `/account/export`, `DELETE /account` |
| `users`, `employees`, `departments`, `projects` | CRUD, CSV import, voice-profile consent/sample/rebuild, assignment history |
| `meetings` | create, schedule, participants, consent, upload-audio, upload-tracks, process, status, transcript (+ correction and history), speakers, decisions, tasks, mom (+ approve/reject/revise), download, do-not-process, analysis-feedback |
| `meetings/{id}/room`, `public/rooms/*` | start, join, invites, lock, mute, remove, role, end, chat, captions, breakouts, attendance; guest lobby, join, wait, chat |
| `tasks`, `task-exports`, `calendar` | lifecycle, resolve, history, export connections and exports, calendar connections and syncs |
| `search`, `dashboard`, `attention` | `GET /search`, `GET /search/ask`, `/dashboard`, `/dashboard/analytics`, `/attention` |
| `notifications`, `admin`, `integrations` | listings, settings, chat integrations, mail connect/test, audit, rooms health, LiveKit webhook |
| `events` | `WS /meetings/{id}/events` |

**Ask endpoint.** `GET /search/ask` converts a plain-English question into database filters deterministically (no LLM): the answer states how it understood the question, never guesses an unknown person, and reports anything it did not understand.

**Needs-attention queue.** Ranked items such as failed meetings, failing email, overdue or unacknowledged tasks, unconfirmed speakers, ownerless actions and decisions needing review, each with a suggested next action.

**Errors** use a consistent format (`app/api/error_handlers.py`); rate-limited requests return 429 with `Retry-After`.

---

## Testing

```cmd
docker compose -f docker-compose.test.yml run --rm --build tests
```

Run from `backend/`. The test Compose file starts dedicated `db-test` and `redis-test` services; the suite never touches the development database. It contains roughly 440 test functions, including PostgreSQL-backed integration tests (access control, auth flow, full meeting flow, migrations, rate limiting, escalation, digests, MoM approval, chat, exports, calendars, TOTP, PII redaction, OAuth security). LLM, speech and mail providers are mocked, so the suite verifies application behaviour and integration plumbing, **not** live provider quality or third-party permissions.

Clean up with `docker compose -f docker-compose.test.yml down -v`. Quick unit run in a dev stack: `docker compose exec api pytest -q`. Details: `backend/docs/TESTING.md`.

**Manual feature checks** (need a real LLM key unless noted):

1. **Verification gate.** Process a meeting, then `GET /meetings/{id}/tasks`. A task with `assignment_ready: false` must show `NEEDS_CLARIFICATION` and no email may appear in the worker log. Fix it with `PUT /tasks/{id}` and `POST /tasks/{id}/resolve`; the email is then sent once.
2. **Chunking.** Set `LLM_ANALYSIS_CHUNK_CHARS=1500`, restart, reprocess with `{"from_stage":"ANALYZING","force":true}`, and confirm the same items with no duplicates. Restore the value afterwards.
3. **Vocabulary.** `PUT /admin/settings` with `{"company_vocabulary":["Homingo","PCB"]}`, read it back, reprocess.
4. **Voice consent.** Consent, then revoke, and confirm `consent_given` and `enrolled` both go false. Enrolment itself needs real diarization (`INSTALL_ML=true`).
5. **Tracks.** Upload two differently named speech files; expect `MATCHED`. Try an unknown name (`UNMATCHED`; `/process` refused), the same file twice (409) and a late joiner with `offsets`.
6. **Do not process.** Enable it and confirm uploads and `/process` are refused.
7. **Email codes and approval.** Register, verify, resend, reset; then turn on `LOGIN_EMAIL_APPROVAL` and check 202, 409 before approval, 200 after, 410 on a second claim.
8. **Rooms.** Enable rooms, check `/admin/rooms/health`, run `scripts/room_bot.py` with two 16-bit mono WAVs, then read the transcript and minutes after the meeting ends.

Computer-generated speech (for example Windows `System.Speech`) tests the plumbing; do at least one run with real people before trusting accuracy.

---

## Evaluation and measured results

Labelled datasets live in `backend/app/evaluation/data/` and scoring code in `app/evaluation/`.

```cmd
docker compose exec api python scripts/evaluate_accuracy.py --output /app/accuracy-report.json
docker compose exec api python scripts/evaluate_verification.py --output /app/verification-report.json
docker compose exec api python scripts/rescore_accuracy_report.py --input /app/accuracy-report.json --output /app/accuracy-report-rescored.json
```

The rescore script recalculates from stored model output without calling the LLM again.

**Latest figures (Gemini 3.1 Flash Lite):**

| Benchmark | Size | Result |
| --- | --- | --- |
| Task candidates (rescored with corrected labels) | 3 transcripts, 6 candidates | precision 1.0, recall 1.0 |
| Decisions | 6 labelled | precision 1.0, recall 0.83, F1 0.91 |
| Open questions | 2 labelled | precision 1.0, recall 1.0 |
| Verification, item level | 13 adversarial cases | 6 true positive, 7 true negative, 0 errors |
| Verification, field level | 75 field checks | 0 errors |
| Scripted demo (2 Dec 2026) | 16-line meeting | 8 of 8 expectations, 7 decisions, 2 tasks (1 held), 15.2 s |

**Read these with care.** The datasets are tiny and synthetic: they are diagnostics, not production accuracy. The task score of 1.0 followed a label correction and a prompt update (the first run scored recall 0.8). The verification score rose from 0.85 to 0.92 to 1.0 across three runs while a scope guard was added in response to a failure in that same set, so it is tuned on its own test set. Add held-out cases and use a stronger or paid model before quoting any figure as general accuracy.

---

## Deployment

### Production with Docker

`docker-compose.prod.yml` is a standalone file (no dev mounts, no published DB/Redis ports, required secrets, restart policies, log rotation, health checks) with a Caddy proxy (automatic TLS, 600 MB uploads, WebSocket passthrough), a one-shot `migrate` service, API, worker, scheduler, PostgreSQL and Redis. Steps: create `.env` (the guide refers to a `.env.production.example`, which is not included in this snapshot, so start from `.env.example` and set every production value), fill every required secret, run `docker compose -f docker-compose.prod.yml run --rm api python scripts/check_production.py`, then `docker compose -f docker-compose.prod.yml up -d --build`, create the first administrator, and check `https://DOMAIN/health` and `/api/v1/health/ready`. Full guide: `backend/docs/DEPLOYMENT.md`. **This has not been run on a real server**; test it on a spare machine first.

### Render (demo hosting)

`render.yaml` is a Render blueprint with:

- a free Postgres database and a free Redis (key-value) instance (Singapore region);
- a Docker web service for the API running `start-render.sh`, which applies migrations, starts a Celery worker with embedded Beat (`-B`, concurrency 1, all three queues) in the background, then runs Uvicorn;
- a static site for the front end (`npm ci && npm run build`, SPA rewrite to `index.html`).

Secrets (`JWT_SECRET_KEY`, `AUDIO_ENCRYPTION_KEY` are generated; `TOKEN_ENCRYPTION_KEY`, `OPENAI_API_KEY` you supply). The blueprint is configured for a **demo**, not hardened production: Gemini for LLM *and* transcription, `DIARIZATION_PROVIDER=none`, `MAIL_BACKEND=log`, `ROOMS_ENABLED=false`, `REQUIRE_EMAIL_VERIFICATION=false` and `REGISTRATION_REQUIRES_DIRECTORY_MATCH=false`. Review these before exposing real data. Update the `CORS_ORIGINS`, `FRONTEND_BASE_URL`, `PUBLIC_BASE_URL` and `VITE_API_URL` values to your own service URLs. Free tiers sleep, run one worker process and have limited storage, so long meetings and large uploads suit a paid plan.

### Windows convenience scripts

`start-meetflow.cmd` waits for Docker, starts the backend with the `rooms` profile, builds and serves the front end, and starts a Microsoft dev tunnel named `meetflow` for sharing; `stop-meetflow.cmd` reverses it. Place them in the folder containing `backend` and `frontend`, and adjust the printed share URL to your own tunnel.

---

## Operations notes

- Retention policies for audio, logs and tokens, scheduled database backups with a *tested restore*, and alerts for stuck jobs, failing mail or stale backups are operational follow-ups. A manual `pg_dump` command is in `DEPLOYMENT.md`.
- Back up `AUDIO_ENCRYPTION_KEY` and `TOKEN_ENCRYPTION_KEY` separately from the database and storage volume. Never regenerate them during routine deployments.
- Watch `docker compose logs worker` for assignment, reminder, digest and export activity.
- Complete live-provider acceptance in your real tenants: Microsoft Graph mail, Slack/Teams webhooks, Planner, Jira and both calendar providers all need real credentials, permissions and destination resources.

## Known limits

- **Accuracy evidence is small.** Benchmarks are tiny and synthetic; test chunking on genuinely long recordings and use held-out data.
- **Gemini transcription** has estimated timestamps, no confidence scores, and no diarization; combine it with per-speaker tracks, introductions or rooms for reliable naming.
- **PII redaction** is pattern-based, not NER. Raw transcripts remain in the database.
- **Integrations are one-way.** Calendar, Planner and Jira are manager-triggered snapshots; external edits are not imported. Calendar conflict checks cover only the connected primary calendar; Planner/Jira assignment needs explicit external-user mappings.
- **Microsoft mail** uses the same code path as Gmail but has not been exercised against a real account.
- **Production Compose/TLS** has not been run on a real server.
- **Indian-script PDFs** may need additional fonts.
- **Internet guests in rooms** need a public address or TURN relay.
- **Account deletion** anonymises the login but does not remove a person from audio, transcripts or the directory; organisations still need retention and legal-hold policies.
- **Free-tier hosting** (Render, free Gemini key) is rate-limited and sleeps; it is suitable for demos, not sustained production load.

## Documentation index

| Document | Contents |
| --- | --- |
| `backend/docs/ARCHITECTURE.md` | Layers, entities, pipeline, trust rules |
| `backend/docs/DEPLOYMENT.md` | Production Compose, rate limiting, updating |
| `backend/docs/ROOMS.md` | Meeting-room contract and setup |
| `backend/docs/TESTING.md` | Test design and fixtures |
| `backend/docs/INTEGRATION_GUIDE.md` | Front-end integration and examples |
| `backend/docs/STAGE6_FIELD_LEVEL_VERIFICATION.md` | Field-level verification |
| `backend/docs/STAGE10_1…10_5_*.md` | Privacy, TOTP, encrypted audio, PII redaction, SSO hardening |
| `backend/docs/STAGE11_1…11_6_*.md` | Minutes approval and revision, digests, escalation, chat, task exports, calendars |
| `backend/docs/postman/` | Postman collection |
| `frontend/README.md` | Front-end setup and screen map |

## License

MIT. Copyright (c) 2026 Sourodeep Ghosh. See [`LICENSE`](LICENSE).
