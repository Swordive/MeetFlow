# MeetFlow

Turns a recorded meeting into documentation and tracked work, *from conversation to execution*. A meeting is recorded or uploaded, transcribed, split by speaker, matched to employees, analysed, summarised into Minutes of Meeting, and turned into tasks that are emailed to the right people and followed up with reminders.

The LLM extracts information; the backend decides. Raw model output never directly creates a task or sends an email.

Status as of 3 December 2026: **backend implementation complete**. Stages 1–11 are implemented, including all five Stage 10 privacy/security workstreams (10.1–10.5) and all six Stage 11 daily-work integrations (11.1–11.6). This repository contains the backend; the API and Swagger documentation are the current interface, while a separate front end can consume the APIs. Stage-specific implementation notes are kept under `backend/docs/`. Stage 9 added database-backed integration tests ([`backend/docs/TESTING.md`](backend/docs/TESTING.md)), production Docker guidance and rate limiting ([`backend/docs/DEPLOYMENT.md`](backend/docs/DEPLOYMENT.md)), and a one-command demo with a measured-accuracy report (see "Hackathon demo"). Gmail sending and several email-authentication flows have been exercised against a real Gmail account. The backend feature roadmap is closed; no further backend feature stages are planned. Deployment, credential setup, backups and real-provider acceptance remain environment-specific operational responsibilities, not unfinished implementation stages. Every command below is run from `backend/`, and paths such as `app/`, `scripts/` and `docs/` are relative to that directory.


## Overview

FastAPI + Celery + PostgreSQL + Redis, run with Docker Compose.

## Technology

- **API:** Python 3.12, FastAPI, Pydantic, SQLAlchemy 2.0 (async), Alembic
- **Data and queues:** PostgreSQL, Redis, Celery (worker plus scheduler)
- **Speech:** faster-whisper or OpenAI-compatible Whisper; pyannote.audio for diarization; a mock provider for demos
- **LLM:** any OpenAI-compatible API (currently Google Gemini through its OpenAI-compatible endpoint), or a built-in mock
- **Security:** Argon2 passwords, JWT access tokens with account-level invalidation, rotating refresh tokens, email verification/reset codes, optional email login approval, TOTP two-factor authentication, hardened Google/Microsoft OAuth (PKCE and single-use state), encrypted OAuth/TOTP credentials, encrypted audio at rest, transcript PII redaction and endpoint rate limiting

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
- Never edit a migration that has already run anywhere. Alembic records it as applied and will not run it again, so the database silently keeps the old schema (this caused a 500 on meeting creation once; `st8roomsfix` repairs it). Put every schema change in a new migration.

The worker must read three queues (`-Q default,pipeline,email`, already set in `docker-compose.yml`). Without `pipeline`, processing stays at QUEUED; without `email`, assignment emails are never sent.

## Hackathon demo (one command, on localhost)

From the `backend` folder in cmd:

```cmd
demo.cmd
```

It starts the stack, loads the demo organisation (`scripts/seed_demo.py`), runs the scripted meeting through the real API, worker and database (`scripts/demo_run.py`), checks the result against eight expectations taken from the script, and writes `demo-report.md` (`scripts/demo_report.py`): the live result plus the stored accuracy and verification benchmarks, each with its model and date.

- For a real result put the Gemini key in `.env` first. With `LLM_PROVIDER=mock` the run works but the report says the output is canned.
- Login for the API docs (http://localhost:8001/docs): `anita.rao@demo.example.com` / the password at the top of `demo.cmd` (`DEMO_PASSWORD`). Demo logins that already exist keep their old password unless the seed runs with `--reset-passwords` (`@demo.example.com` accounts only); put your own password in `demo.cmd`.
- `seed_demo.py --fresh` replaces the demo meeting with a new one dated now, so tasks completed in earlier runs and past deadlines do not carry over. `demo.cmd` uses it.
- A real run took about 3 minutes with the free Gemini key. Show a finished result on stage and keep the live run as the backup.
- One expectation is worth knowing: "before the end of next week" is deliberately not turned into a date, so that task is held for a manager (owner identified, deadline unresolved) instead of being guessed.
- To refresh the benchmarks in the report, rerun the evaluation scripts ("How to test the Stage 6 functions", item 8) and replace `accuracy-report-rescored.json` and `verification-field-report-v3.json` in `backend`.

## Production

`docker-compose.prod.yml` runs the stack behind a TLS proxy with migrations as a separate step, health checks, restart policies and no development mounts. Fill in `.env.production.example`, run `scripts/check_production.py`, then follow `docs/DEPLOYMENT.md`. It has not been run on a real server (the demo is localhost), so test it on a spare machine before relying on it.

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

## Sending real email (Gmail or Microsoft)

Mail is sent through the Gmail API or Microsoft Graph, as the one account an administrator connects. Until then `MAIL_BACKEND=log` writes every message to the container log: `docker compose logs api` for verification, reset and login-approval emails, and `docker compose logs worker` for assignment and reminder emails. Every message sent for real also logs a line with the recipient and the provider's message id (`sent '...' e-mail to ... (provider message id ...)`), which you can match against the Sent folder of the connected account.

**Gmail**

1. In Google Cloud Console create a project and enable the Gmail API.
2. Configure the OAuth consent screen. While the app is in Testing, add the sending account as a test user. Google may expire refresh tokens of apps left in Testing after about a week, so publish the app (or reconnect) for lasting use.
3. Create an OAuth client ID of type Web application and add the redirect URI `http://localhost:8001/api/v1/integrations/gmail/callback`.
4. Put the values in `.env`: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_REDIRECT_URI` (the same URI as in step 3). The app asks only for permission to send mail (`gmail.send`).

**Microsoft**

1. In the Azure portal (Microsoft Entra ID), register an application and add a Web redirect URI `http://localhost:8001/api/v1/integrations/microsoft/callback`.
2. Under Certificates and secrets create a client secret and copy its value at once.
3. Under API permissions add the delegated Microsoft Graph permissions `Mail.Send`, `offline_access` and `User.Read`.
4. Put the values in `.env`: `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET`, `MICROSOFT_TENANT_ID` (shown on the app's Overview page) and `MICROSOFT_REDIRECT_URI`.

**Then, for either**

1. Generate the key that encrypts the stored tokens and set `TOKEN_ENCRYPTION_KEY`:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Keep it safe: with a different key the stored tokens cannot be read and the account must be connected again.
2. Set `MAIL_BACKEND=gmail` (or `microsoft`), then `docker compose down` and `docker compose up -d`.
3. As an administrator, `GET /admin/integrations` should show the provider as configured. Call `POST /admin/integrations/gmail/connect` (or `microsoft`); it returns an `authorization_url`. Open it in a browser signed in as the sending account and approve. The redirect lands on `/api/v1/integrations/{provider}/callback`, which saves the encrypted tokens.
4. Check it: `POST /admin/integrations/test-email` sends a test message to your own address through the configured provider and says exactly what happened (`ok: true` only when the provider accepted it; otherwise `message` gives the reason, for example no connected account, a rejected authorisation, or a missing `TOKEN_ENCRYPTION_KEY`). Then run a meeting that produces a verified task for an employee with an email address and watch `docker compose logs worker`. A failed delivery is retried up to `EMAIL_MAX_ATTEMPTS` times. If the browser step in item 3 fails, the page now shows the reason in plain words.

Notes: use your real front-end address and the matching redirect URIs when you leave localhost. `.env` is git-ignored; never commit it or paste a secret into a chat or document. Keep exactly one `MAIL_BACKEND` line in `.env`: when a name appears twice, the later line wins. Gmail sending is tested; the Microsoft setup uses the same code path but has not been run against a real account. If a mail seems missing, check the Sent folder of the connected account (and spam) before assuming a fault: a send that Google accepted is logged with its message id.

## Register, verify and reset with email codes

Verification and password-reset emails carry a six-digit code, so everything works without a front end. A code is valid for `OTP_TTL_MINUTES` (10), works once, and is cancelled after `OTP_MAX_ATTEMPTS` (5) wrong tries. Only a keyed hash of it is kept (in Redis). There are no emailed links for these two flows: the code is the only way.

1. `POST /auth/register` with an email from the employee directory and a password of at least 10 characters with a lowercase letter, an uppercase letter and a digit. A verification code is emailed (subject "Your MeetFlow verification code", starting "Welcome to MeetFlow"); there is no separate welcome email.
2. `POST /auth/verify-email` with `{"email": "...", "code": "123456"}`. Keep the code in quotes so a leading zero survives; spaces or a dash in it are fine.
3. `POST /auth/login`. Until the address is verified it answers 403.
4. Lost or expired code: `POST /auth/resend-verification` with the email. It sends a fresh code to any active account, verified or not, and the previous code stops working. It answers the same whether or not the account exists; when no account matches, the reason is written to the server log only.
5. Password reset: `POST /auth/forgot-password` with the email, then `POST /auth/reset-password` with `{"email": "...", "code": "123456", "new_password": "..."}`. This signs the person out everywhere.

A wrong email, a wrong, expired or already used code, and an unknown email all give the same 400 answer ("That email and code don't match, or the code has expired. Check the email address, then request a new code if needed."), so the endpoints do not reveal which accounts exist. If a code seems to fail straight away, check the email address for a typo first, and use the code from the newest email: each register or resend voids the earlier code.

## Login approval by email link

Optional, off by default. With `LOGIN_EMAIL_APPROVAL=true`, a correct password is not enough: the person must also press Approve on a link sent to their email. Set `PUBLIC_BASE_URL` (default `http://localhost:8001`) to the address the emailed link should open; until there is a front end that is this API.

1. `POST /auth/login` with `{"email", "password"}`. A wrong password still answers 401 and an unverified address 403. A correct password answers **202** with a `login_id` and emails the link (the email shows the IP address and device that asked). With approval off, the same call returns the tokens directly (200).
2. The person opens the link in the email. It shows an Approve button, and pressing it approves the login. A button is used on purpose: mail scanners open links automatically, and a link that approved on open could be approved by a scanner.
3. `POST /auth/login/claim` with `{"login_id": "..."}` returns the normal access and refresh tokens. It answers **409** until the link has been approved, **410** when the request expired or was already claimed, and 200 with tokens otherwise.

Notes:

- The link and the login request expire after `LOGIN_APPROVAL_TTL_MINUTES` (10), and each works once. Opening or approving the same link again answers 400. The pending login is kept in Redis, not in the database.
- A front end shows "check your email" after step 1 and calls `/auth/login/claim` every few seconds by itself, so the person only types their credentials and presses Approve. The claim endpoint has its own limit of 60 requests per minute per IP, separate from the 10 per minute on the other auth endpoints.
- Refreshing a session (`POST /auth/refresh`) does not need approval. Sign in with Google or Microsoft skips the approval step, because the provider has already verified the person.
- If the approval email cannot be sent, login answers 503. If mail is broken, nobody can log in while this is on, so set `LOGIN_EMAIL_APPROVAL=false` to get back in. This is also why the first administrator should be able to log in before it is turned on.
- With `MAIL_BACKEND=log` the link is written to `docker compose logs api`.

**Authorising in Swagger (`/docs`)**

- Approval on: call `POST /auth/login`, press Approve in the email, call `POST /auth/login/claim`, then click Authorize and paste the `access_token` into the **HTTPBearer** box (only the token, without the word Bearer). The page remembers it after a refresh.
- Approval off: the Authorize dialog also has a password form (email in the "username" box). It calls `POST /auth/token`, which does the same as `/auth/login` but takes a form, and answers 403 while approval is on. Leave `client_id` and `client_secret` empty.
- The access token lasts `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` (30). Renew it with `POST /auth/refresh` and the `refresh_token` (valid 14 days, replaced on each use). For local testing a longer value such as 1440 in your own `.env` saves repeated logins.

## Sign in with Google or Microsoft

People can register and sign in with a Google or Microsoft account instead of a password. It uses the same Google and Microsoft apps as the mail setup, with separate sign-in redirect URIs. The flow uses OAuth Authorization Code with PKCE (`S256`), a browser-bound nonce cookie, and server-side single-use state with a ten-minute expiry. The provider callback exchanges the code server-side; the front end receives a short-lived one-time exchange code rather than access/refresh tokens in the URL. The ordinary email-and-password registration, verification and password-reset flows remain available.

**Rules**

- An existing user is matched by email address and signed in. A new user is created on first sign-in under the same rules as registration: the address must belong to an active person in the employee directory (while `REGISTRATION_REQUIRES_DIRECTORY_MATCH=true`), and the role is always `EMPLOYEE`. The address counts as verified.
- Google must report the address as verified. Microsoft sign-in works only when `MICROSOFT_TENANT_ID` is set to your own tenant, because Microsoft does not vouch for addresses on accounts from other tenants. The Microsoft app registration should accept only accounts in your organisation.
- `OAUTH_LOGIN_ALLOWED_DOMAINS` (for example `acme.com`) limits which email domains may sign in this way.
- Accounts created this way have no usable password. The person can set one with "forgot password".
- Email approval of logins does not apply to OAuth sign-in; the provider has already verified the person. If the account has TOTP enabled, however, OAuth exchange returns an MFA challenge and the user must complete it before receiving a session.

**Setup**

1. Google: in the Cloud console, open your OAuth client and add the redirect URI `http://localhost:8001/api/v1/auth/oauth/google/callback`. Basic sign-in scopes (`openid`, `email`, `profile`) need no extra approval. While the app is in Testing, only listed test users can sign in.
2. Microsoft: in the app registration, under Authentication add the Web redirect URI `http://localhost:8001/api/v1/auth/oauth/microsoft/callback`. Under API permissions make sure the delegated `openid`, `email`, `profile` and `User.Read` permissions are present.
3. In `.env` set `GOOGLE_LOGIN_REDIRECT_URI` and `MICROSOFT_LOGIN_REDIRECT_URI` to those two addresses exactly, and optionally `OAUTH_LOGIN_ALLOWED_DOMAINS`. Then run `docker compose up -d`.

**How the front end uses it**

1. A "Sign in with Google" button sends the browser to `GET /api/v1/auth/oauth/google/start` (or `microsoft`).
2. After sign-in the browser lands on `FRONTEND_BASE_URL/auth/callback?code=...`. The code works once and expires after two minutes.
3. That page calls `POST /api/v1/auth/oauth/exchange` with `{"code": "..."}` and receives the normal access and refresh tokens, so tokens never appear in a URL.
4. If sign-in fails, the browser shows a short explanation page instead. OAuth state is consumed once. A sign-in already in progress during deployment of the PKCE changes may need to be restarted.

**Testing without a front end**

1. Open `http://localhost:8001/api/v1/auth/oauth/google/start` in a browser and sign in with a directory account.
2. The browser is sent to `http://localhost:3000/auth/callback?code=...`. That page will not load without a front end, but the address bar holds the code. Copy it.
3. In Swagger, call `POST /auth/oauth/exchange` with that code within two minutes. You get tokens; click Authorize and call `GET /auth/me` to confirm who you are.
4. Try the failure cases: an account whose address is not in the directory (403), reusing the same code (400), and opening the callback URL in a different browser (400).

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
| `WHISPER_MODEL`, `WHISPER_DEVICE`, `WHISPER_COMPUTE_TYPE` | `base`, `cpu`, `int8` | Speech model and where it runs (GPU: `large-v3-turbo`, `cuda`, `float16` or `int8_float16`) |
| `PYANNOTE_MODEL`, `PYANNOTE_AUTH_TOKEN` | community-1, none | Speaker model and the Hugging Face token it needs (accept the model's terms on huggingface.co first) |
| `HF_TOKEN` | none | Optional Hugging Face token that makes model downloads faster; the same token value works |
| `SPEAKER_VOICE_THRESHOLD`, `SPEAKER_VOICE_MARGIN` | 0.80, 0.05 | How close a voice must be to a stored profile, and how far ahead of the runner-up |
| `GOOGLE_LOGIN_REDIRECT_URI`, `MICROSOFT_LOGIN_REDIRECT_URI`, `OAUTH_LOGIN_ALLOWED_DOMAINS` | empty | Google/Microsoft sign-in callbacks and optional email-domain allow-list; production callbacks must use HTTPS |
| `TOTP_LOGIN_CHALLENGE_TTL_SECONDS`, `TOTP_LOGIN_CHALLENGE_MAX_ATTEMPTS` | 300, 5 | MFA challenge lifetime and maximum verification attempts |
| `OTP_TTL_MINUTES`, `OTP_MAX_ATTEMPTS` | 10, 5 | Emailed codes for verification and password reset: how long a code lasts, and how many wrong tries cancel it |
| `LOGIN_EMAIL_APPROVAL`, `LOGIN_APPROVAL_TTL_MINUTES`, `PUBLIC_BASE_URL` | `false`, 10, `http://localhost:8001` | Every password login must be approved by pressing Approve on an emailed link; how long that link lasts; the address the link opens |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | 30 | Access token lifetime (use a long value such as 1440 locally for Swagger testing) |
| `DEFAULT_TIMEZONE` | `Asia/Kolkata` | Fallback organisation timezone for scheduled digests and task-reminder/escalation calculations |
| `ROOMS_ENABLED` | `false` | Turns on the native meeting rooms (see `docs/ROOMS.md`) |
| `COMPOSE_FILE` | none | On Windows with a GPU: `docker-compose.yml;docker-compose.gpu.yml` (`:` instead of `;` on Linux and macOS) |
| `RATE_LIMIT_ENABLED`, `RATE_LIMIT_DEFAULT_PER_MINUTE`, `RATE_LIMIT_HEAVY_PER_MINUTE`, `RATE_LIMIT_UPLOAD_PER_MINUTE` | `true`, 300, 30, 20 | Rate limit on every endpoint, per signed-in user or per address; 429 with `Retry-After` when exceeded (see `docs/DEPLOYMENT.md`) |
| `MAIL_BACKEND` | `log` | `log` writes mail to the container log; `gmail` or `microsoft` sends for real |
| `EMAIL_MAX_ATTEMPTS` | 6 | Delivery attempts per assignment email |
| `REMINDER_MAX_LAG_HOURS` | 12 | A reminder later than this is skipped |
| `TOKEN_ENCRYPTION_KEY` | empty | Fernet key for stored OAuth tokens, chat webhook URLs, external integration credentials and TOTP secrets; keep it stable |
| `AUDIO_ENCRYPTION_KEY` | empty | Dedicated Fernet key for encrypted application-managed audio and voice samples; required for protected audio writes |
| `DAILY_DIGEST_ENABLED`, `DAILY_DIGEST_SEND_HOUR`, `DAILY_DIGEST_MAX_ATTEMPTS` | `true`, `9`, `3` | Daily employee digest switch, organisation-local send hour and retry budget |
| `CHAT_WEBHOOK_MAX_ATTEMPTS`, `CHAT_WEBHOOK_BATCH_SIZE` | `5`, `50` | Slack/Teams outbox retry budget and worker batch size |
| `TASK_EXPORT_MAX_ATTEMPTS`, `TASK_EXPORT_BATCH_SIZE` | `3`, `20` | Planner/Jira export retry budget and worker batch size |
| `GOOGLE_CALENDAR_REDIRECT_URI`, `MICROSOFT_CALENDAR_REDIRECT_URI` | empty | Separate Google and Microsoft Calendar OAuth callback URLs; they reuse the existing provider client IDs/secrets |

Real transcription and diarization need a build with `INSTALL_ML=true`. See `.env.example` for every setting.

## Using the API: end-to-end flow

1. Log in with `POST /auth/login`. If TOTP is enabled, complete the returned MFA challenge with `POST /auth/login/2fa` before receiving tokens. With `LOGIN_EMAIL_APPROVAL=true`, password login then requires pressing Approve in the emailed link and calling `POST /auth/login/claim`. Authorise in `/docs` by pasting the `access_token` into the HTTPBearer box (valid 30 minutes; renew with `POST /auth/refresh`), or, while approval is off and TOTP is not pending, with the Authorize password form.
2. `POST /employees` for everyone who will attend, be named or receive tasks (needs an email address).
3. `POST /meetings` with participants and `recording_consent_confirmed: true`.
4. `POST /meetings/{id}/upload-audio` (or stream over the WebSocket).
5. `POST /meetings/{id}/process` with body `{}`, then poll `GET /meetings/{id}/status` until `COMPLETED`. After a failure call it again to resume; `from_stage` and `force` redo a stage.
6. Review `/transcript`, `/speakers`, `/decisions`, `/tasks`, `/mom`, `/download?format=pdf`.
7. Verified tasks are emailed automatically. Settle flagged tasks with `POST /tasks/{id}/resolve`.
8. With `MAIL_BACKEND=log`, assignment and reminder emails appear in `docker compose logs worker`.

## Run the full test suite

Run this from the `backend/` folder on Windows cmd (or any terminal with Docker Compose):

```cmd
docker compose -f docker-compose.test.yml run --rm --build tests
```

The test Compose file starts dedicated PostgreSQL and Redis test services (`db-test` and `redis-test`); the suite does not use the development database. The suite includes unit tests and PostgreSQL-backed API/integration tests. The LLM, speech and mail providers are mocked in tests, so the suite verifies application behaviour and integration plumbing, not live provider quality or third-party account permissions. Compose may print an orphan-container warning when the normal development stack is already running; that warning alone does not mean the tests failed.

When you want to remove the disposable test services and volumes afterwards:

```cmd
docker compose -f docker-compose.test.yml down -v
```

For test design and fixture details, see [`backend/docs/TESTING.md`](backend/docs/TESTING.md).

## What Stage 6 added

**Independent verification.** After analysis, a separate LLM call checks each candidate task, decision and open question against the transcript, field by field (scope, assignee, assigner, assignment kind, acceptance, deadline, priority, evidence). Quotes must be exact substrings of the cited segments, checked in code. Verdicts are `VERIFIED`, `NEEDS_REVIEW` or `NOT_CLAIMED`. A task is auto-assigned only when `ai_verification_details.assignment_ready` is true; otherwise it goes to `NEEDS_CLARIFICATION`. Managers can edit and approve flagged tasks; the original AI verdicts are preserved next to the manager's resolution. A narrow code-level scope guard also rejects invented quantities and unsupported procurement actions. Details: `docs/STAGE6_FIELD_LEVEL_VERIFICATION.md`.

**Dispatch gated twice.** Task extraction downgrades unverified tasks, and `assignment_service.dispatch_assignment` independently refuses unverified AI tasks. Manager approval is recorded in `email_logs.manual_approved` and survives retries.

**Long meetings.** Transcripts are split into overlapping, segment-aligned windows. Evidence indices are remapped to the original transcript before results are merged.

**Company vocabulary and Hindi-English speech.** `company_vocabulary` (up to 100 terms, set through `PUT /admin/settings`) is passed to the analysis prompts and to Whisper. Prompts preserve code-switching, and vocabulary hints can never count as evidence.

**ASR confidence.** Whisper confidence is stored per segment, averaged over a task's evidence, and fed into task scoring. Below 0.70 a task cannot be HIGH. This is a heuristic, not a calibrated probability.

**Voice profiles with consent.** `POST /employees/me/voice-profile/consent` opts in; `DELETE /employees/me/voice-profile` revokes and deletes the embedding. Enrolment happens after a clear self-introduction matched to a consenting participant, never from a voice-only guess; Stage 8 adds enrolment from a recorded sample (below).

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

## What Stage 8 added

The plan changed during Stage 8: Zoom, Meet and Teams integration and transcript import were dropped. The application hosts its own meetings and creates the transcripts itself.

**Native meeting rooms.** The backend is the control plane for LiveKit rooms: join tokens, guest invites, a recording notice with stored acceptance times, lock, mute, remove, co-hosts, a waiting room, chat, live captions, breakout rooms, attendance, one-click instant meetings and a health check. When a meeting ends, the recorded microphones are mixed into one recording and handed to the normal pipeline. Full contract, setup and the test bot: `docs/ROOMS.md`. Turn on with `ROOMS_ENABLED=true` and `docker compose --profile rooms up -d --build`, then check `GET /admin/rooms/health`.

**Per-person tracks.** For recordings that already exist one file per person (for example Zoom's per-participant files), `POST /meetings/{id}/upload-tracks` takes many files at once. Each is tied to an employee by an explicit `speaker_names` entry or by the file name; a name is never guessed, so an unclear one is reported as `AMBIGUOUS` or `UNMATCHED` and must be fixed with `PATCH /meetings/{id}/tracks/{track_id}` before processing (or pass `allow_unresolved_tracks`). Each track is transcribed separately, so the speaker is known and no diarization is needed. The same audio cannot be attached twice, extensions must match the real file type, and uploads are all-or-nothing. A track can start late with `offsets`.

**Voice enrolment from a sample.** After an employee consents (`POST /employees/me/voice-profile/consent`), they upload a short recording of only themselves with `POST /employees/me/voice-profile/sample` (admins can do it for an employee who has consented, at `/employees/{id}/voice-profile/sample`). The worker computes the voice vector with the same pyannote model used on meetings and stores it; the recording is kept, one per employee, so the vector can be rebuilt with `POST /employees/me/voice-profile/rebuild`. Revoking consent deletes both. Progress and failure reasons appear at `GET /employees/me/voice-profile`. A stored vector is used for matching only if the current speech model made it; after changing `PYANNOTE_MODEL` the status shows `needs_rebuild` and the pipeline ignores the old vector until it is rebuilt (or replaced after the person's next self-introduction).

**Do not process.** `PUT /meetings/{id}/do-not-process` refuses uploads, live recording and processing for that meeting, can delete the stored audio, and is audited. The pipeline checks it too, so a job queued a moment earlier stops.

**Migrations.** `st8donotprocess`, `st8tracks`, `st8rooms` and `st8roomsfix20261128`. The last one is a repair: it creates any room tables and columns missing from a database that ran an earlier copy of `st8rooms`, and it does nothing on a database that already has them. Keep it.

## Real transcription on a GPU

Set these in `.env`, then run `docker compose up -d --build` (several GB the first time):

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

- Check the card is visible with `docker compose exec worker nvidia-smi`. On a 6 GB card use `int8_float16`.
- The Whisper and pyannote models download on the first run, so the first meeting is slow. The progress figure stays at 20 for the whole transcribing stage.
- `requirements-ml.txt` pins `av>=14,<19`. PyAV 19 removed an argument that faster-whisper still passes, which fails transcription with `TypeError ... 'metadata_errors'`. Lift the pin when faster-whisper supports PyAV 19.
- Per-person tracks need no diarization. A single mixed recording needs `DIARIZATION_PROVIDER=pyannote` and, to name speakers, introductions or enrolled voice profiles.
- With real Whisper, tones and beeps contain no speech and fail with "no speech found". Use real or text-to-speech recordings; `scripts/make_test_tracks.py` makes tones and is only for `WHISPER_PROVIDER=mock`.

## How to test the Stage 8 functions

Make short speech files first. On Windows, in PowerShell (use `$s.GetInstalledVoices() | % { $_.VoiceInfo.Name }` to list voice names):

```powershell
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice("Microsoft David Desktop")
$s.SetOutputToWaveFile((Join-Path (Get-Location) "priya_sample.wav"))
$s.Speak("Hello, this is a short voice sample for testing. I am recording this so the system can learn how my voice sounds. The weather today is clear, the project is on schedule, and I will send the testing plan by Friday.")
$s.Dispose()
```

Use a different voice and file name per person. Computer voices test the plumbing; do at least one run with real people before trusting accuracy.

1. **Tracks.** Create a meeting, `POST /meetings/{id}/consent`, then `upload-tracks` with two differently named files (`Priya Nair.wav`, `Rahul Verma.wav`). `GET /meetings/{id}/tracks` should show `MATCHED`. Also try an unknown file name (`UNMATCHED`, and `/process` refused until fixed), the same file twice (409), and a late joiner with `offsets`. Then `/process` and read `/transcript`: each line should carry the employee of its track.
2. **Voice enrolment.** As an employee user: consent, upload the sample, and poll `GET /employees/me/voice-profile` until `ENROLLED` with `sample_stored: true`. Call `/rebuild` and confirm it returns to `ENROLLED`. Revoke consent and confirm both the vector and the recording are gone.
3. **Mixed recording.** With two enrolled voices, add both as participants, upload one recording with both speaking via `upload-audio`, process, then check `/speakers`. Matched lines show `speaker_match_method` of `voice`.
4. **Do not process.** `PUT /meetings/{id}/do-not-process` with `{"do_not_process": true}`: uploads and `/process` must be refused. Turn it off and confirm they work.
5. **Rooms.** Enable rooms, check `/admin/rooms/health`, then run `scripts/room_bot.py` with two speech WAVs (16-bit mono PCM; convert with `ffmpeg -i in.m4a -ar 16000 -ac 1 -c:a pcm_s16le out.wav`). After the meeting ends, watch `/meetings/{id}/status` and read the transcript and minutes.
6. **Analysis.** Put your Gemini key in `.env` (see "Gemini key setup") so tasks, decisions and minutes are real, not the demo output.

## What the email work added

Done and tested against a real Gmail account on 2 December 2026.

- **Codes only.** Email verification and password reset use the six-digit code alone. The older emailed-link tokens, the `AUTH_EMAIL_LINKS`, `VERIFICATION_TOKEN_EXPIRE_HOURS` and `PASSWORD_RESET_EXPIRE_MINUTES` settings, and the `user_tokens` table are gone (migration `dropusertokens20261202`). Old lines for those settings in a `.env` are ignored.
- **Resend works for verified accounts too**, and every mail sent logs its recipient and provider message id; a skipped resend logs the reason.
- **Login approval by email link** (`LOGIN_EMAIL_APPROVAL`): `POST /auth/login` returns 202, the person presses Approve in the email, `POST /auth/login/claim` returns the tokens. The state lives in Redis (`app/services/login_approval_service.py`; helpers and page text in `login_approval_logic.py`). `/auth/login/claim` has its own limit of 60 requests per minute.
- **Swagger authorisation.** `POST /auth/token` backs the Authorize password form, the login survives a page refresh, and an HTTPBearer box takes a pasted token.
- **Clearer code error.** A wrong email, a wrong code and an expired code give one message that names both possibilities, without revealing which accounts exist.

**How to test the email functions** (after `docker compose up -d --build`; the migration runs on start, or `docker compose exec api alembic upgrade head`):

1. Codes, with approval off. Register an unverified user and look for `sent 'Your MeetFlow verification code' e-mail to ...` in `docker compose logs api`; the message is in the inbox, spam, or the Sent folder of the connected account. Verify with `{email, code}` (a wrong code answers 400), call `resend-verification` on a verified account and on an unverified one, then run `forgot-password` and `reset-password`.
2. Swagger. Authorize with the password form, call `GET /auth/me`, refresh the page and confirm you are still authorised.
3. Approval. Set `LOGIN_EMAIL_APPROVAL=true` and `PUBLIC_BASE_URL` in `.env`, then `docker compose up -d api`. `POST /auth/login` answers 202; `POST /auth/login/claim` answers 409 before approval; open the link and press Approve; claim again for tokens; paste the `access_token` into HTTPBearer and call `GET /auth/me`.
4. Failure cases: a second claim answers 410, reopening an approved link answers 400, and the Authorize password form answers 403 while approval is on.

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

## Stage 10: Privacy and security (complete)

Stage 10 is implemented across five workstreams. The implementation guides contain the full endpoint contracts, configuration instructions and operational details:

- [`docs/STAGE10_1_ACCOUNT_PRIVACY.md`](backend/docs/STAGE10_1_ACCOUNT_PRIVACY.md)
- [`docs/STAGE10_2_TOTP_2FA.md`](backend/docs/STAGE10_2_TOTP_2FA.md)
- [`docs/STAGE10_3_ENCRYPTED_AUDIO.md`](backend/docs/STAGE10_3_ENCRYPTED_AUDIO.md)
- [`docs/STAGE10_4_PII_REDACTION.md`](backend/docs/STAGE10_4_PII_REDACTION.md)
- [`docs/STAGE10_5_SSO_HARDENING.md`](backend/docs/STAGE10_5_SSO_HARDENING.md)

### 10.1 Account data export and privacy-preserving deletion

- `GET /api/v1/auth/account/export` returns a JSON export containing the authenticated account profile, linked employee-directory record (if any), meetings and tasks directly created by that account, and audit history. Password hashes and authentication tokens are not exported. The export does not package original audio files or every organisation record in which the employee appears.
- `DELETE /api/v1/auth/account` requires an authenticated session, a login within the preceding ten minutes, and the exact confirmation body `{"confirmation":"DELETE MY ACCOUNT"}`.
- Deletion follows retention policy **B: anonymise the login account and preserve organisational records**. The login email is replaced by a unique non-routable address, the password is replaced with an unusable random credential, the account is disabled and soft-deleted, and its employee link is detached. Refresh tokens, live-session rows and personal notifications are removed; a deletion audit event is recorded.
- Meetings, recordings, transcripts, tasks, task history, the employee directory record and organisation-level integrations are retained. Historical references keep pointing to the stable anonymised user UUID. This does not erase a person's identity from audio, transcripts or the employee directory; organisations still need an appropriate retention schedule and legal-hold policy.

### 10.2 Authenticator-app two-factor authentication

MeetFlow supports RFC 6238 TOTP (six digits, 30-second periods, one adjacent time-step of clock tolerance) for password and Google/Microsoft sign-ins. A successfully used TOTP time-step cannot be replayed.

Authenticated management endpoints are under `/api/v1/auth`:

1. `GET /2fa/status` reports whether TOTP is enabled and how many recovery codes remain.
2. `POST /2fa/setup` accepts the current password and creates a pending enrollment with a Base32 secret and `otpauth://` provisioning URI. Pending setup expires after ten minutes; a client can render the URI as a QR code.
3. `POST /2fa/enable` verifies the first authenticator code and returns ten recovery codes. They are shown once; only their hashes are stored.
4. `POST /2fa/disable` requires the current password plus a TOTP or unused recovery code.
5. `POST /2fa/recovery-codes/regenerate` requires the current password plus a TOTP or unused recovery code, invalidates the previous set, and returns ten replacements.

When TOTP is enabled, password login or OAuth exchange returns HTTP `202` with an MFA challenge. `POST /login/2fa` accepts the challenge ID and a TOTP or unused recovery code. Challenges expire after five minutes and allow five attempts. Password login with email approval enabled completes TOTP before the email-approval step; OAuth continues to skip optional email approval but still requires TOTP. Enabling/disabling TOTP invalidates previously issued access sessions and revokes refresh sessions.

`TOKEN_ENCRYPTION_KEY` must be configured and kept stable because TOTP secrets are Fernet-encrypted with the same persistent key used for stored integration credentials. OAuth-only accounts need to establish a password through the existing password-reset flow before enrolling, because enrollment re-authenticates with the current password. The API returns a provisioning URI, not a QR image.

### 10.3 Encrypted audio storage

Application-managed audio is encrypted at rest using authenticated AES-256-GCM in 1 MiB frames. An authenticated footer verifies the byte count, frame count and plaintext SHA-256 digest. PostgreSQL continues to store the same logical storage key; the encrypted file is stored as `<logical-key>.enc`.

Protected storage prefixes are:

- `audio/`: uploaded meeting recordings;
- `tracks/`: separate speaker tracks;
- `live/`: resumable live recordings;
- `processed/`: normalised/processed WAV files; and
- `voice_samples/`: retained employee voice-enrolment samples.

During transcription and diarisation, audio is decrypted into a task-scoped temporary working directory, which is removed when the pipeline finishes or fails. Missing encryption configuration fails closed for new protected-media writes. Legacy plaintext files remain readable for compatibility until migrated.

Generate and persist a dedicated Fernet key as `AUDIO_ENCRYPTION_KEY` (separate from `TOKEN_ENCRYPTION_KEY`):

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Back up this key separately from the database and storage volume. Do not regenerate it during routine deployments; losing it makes encrypted audio unrecoverable. Before migrating existing files, back up `STORAGE_PATH` and stop writers:

```bash
docker compose stop api worker scheduler
docker compose run --rm --no-deps api python scripts/encrypt_existing_audio.py
docker compose up -d api worker scheduler
```

The migration encrypts files under the protected prefixes, removes a plaintext original only after its encrypted replacement has been written successfully, and leaves database rows/logical keys unchanged. Do not run it concurrently with uploads, live recording, voice enrolment or meeting processing. LiveKit egress still writes temporary per-microphone captures to the separate `ROOM_RECORDINGS_DIR` volume before the mixed recording is ingested; protect that temporary volume with host/disk encryption and restrictive filesystem permissions.

### 10.4 PII detection and transcript redaction

Transcript segments retain the raw ASR source and correction history in the database, while effective redacted text is used for normal API presentation and downstream analysis. The added fields are `redacted_text`, `pii_findings` (category and character offsets, not the matched value) and `redaction_version`. The standard transcript API keeps its existing field names for client compatibility but serialises redacted values, and includes `pii_detected` and `redaction_types` metadata.

The deterministic pattern-based detectors cover email addresses, Indian mobile numbers and international numbers with a `+` prefix, PAN-shaped identifiers, labelled Aadhaar/Aadhar/UIDAI/UID numbers, Luhn-valid payment-card numbers and valid IPv4 addresses. This is not general-purpose DLP or named-entity recognition: it does not reliably identify personal names, postal addresses, health information, unlabelled government identifiers or every phone-number format.

Redaction is applied to uploaded and per-speaker transcripts, existing transcript rows (migration backfill), live captions before broadcast, transcript API fields and correction history, transcript search/snippets, LLM analysis and MoM revision input, task/decision evidence, new MoM snapshots/documents, and nested historical response data during API serialisation. Corrections recalculate the redacted representation; raw source text is not overwritten.

The migration adds redaction columns and backfills existing transcript rows in batches of 500. It does **not** rewrite previously generated PDF, DOCX or HTML files. If old minutes contain PII, rerun analysis/minutes generation with `POST /api/v1/meetings/{meeting_id}/process` and `{"from_stage":"ANALYZING","force":true}`, review and approve the new version, and do not redistribute the old file. Raw transcript text remains in the database, so database access controls and backups must be protected accordingly.

### 10.5 SSO hardening and session security

Google and Microsoft sign-in use OAuth Authorization Code with PKCE (`S256`). The verifier is stored server-side in Redis and sent only during provider token exchange. OAuth `state` is signed, tied to a browser-only nonce cookie, stored server-side for ten minutes, and consumed with Redis `GETDEL` before exchanging the provider code. This makes state single-use, including under concurrent callback attempts. Google and Microsoft have separate nonce cookies so simultaneous sign-ins in separate tabs do not overwrite each other; cookies are HttpOnly, SameSite=Lax, route-scoped and Secure in HTTPS/production deployments. OAuth callbacks are rate-limited and provider HTTP clients do not follow redirects.

Google sign-in requires a provider-verified email. Microsoft sign-in remains restricted to the configured organisation tenant; shared tenant aliases such as `common`, `organizations` and `consumers` are rejected. In production, enabled SSO providers require a client ID, client secret and absolute HTTPS callback URL. Production JWT signing is restricted to HMAC SHA-2 (`HS256`, `HS384` or `HS512`).

Password reset increments the account token version and revokes refresh tokens, immediately invalidating previously issued access JWTs. Disabling TOTP also revokes refresh sessions as well as incrementing the token version. No database migration is required for Stage 10.5. Existing users, passwords, OAuth connections, meetings, recordings, transcripts and tasks are not rewritten. OAuth attempts already in progress during deployment may need to be restarted once because pre-deployment pending state has no PKCE verifier.

### Stage 10 configuration and regression testing

| Setting | Purpose |
| --- | --- |
| `TOKEN_ENCRYPTION_KEY` | Persistent Fernet key for encrypted OAuth/integration credentials and TOTP secrets. Do not rotate without a re-encryption plan. |
| `AUDIO_ENCRYPTION_KEY` | Dedicated persistent Fernet key for application-managed audio at rest. Back it up separately. |
| `TOTP_LOGIN_CHALLENGE_TTL_SECONDS`, `TOTP_LOGIN_CHALLENGE_MAX_ATTEMPTS` | MFA challenge lifetime (default 300 seconds) and attempt limit (default 5). |
| `GOOGLE_LOGIN_REDIRECT_URI`, `MICROSOFT_LOGIN_REDIRECT_URI` | OAuth callback URLs; production callbacks must use HTTPS. |
| `MICROSOFT_TENANT_ID` | Specific Microsoft organisation tenant used to validate Microsoft sign-in. |
| `JWT_ALGORITHM` | Production signing algorithm; restricted to `HS256`, `HS384` or `HS512`. |

Run the full regression suite from `backend/` after applying security changes:

```bash
docker compose -f docker-compose.test.yml run --rm --build tests
```

## Stage 11: Daily-work integrations (implemented)

Stage 11 is implemented in the backend. It adds minutes approval and AI-assisted revision, daily work digests, task escalation, Slack and Microsoft Teams notifications, Microsoft Planner and Jira task export, and Google Calendar and Microsoft Outlook Calendar integration. These are backend/API capabilities; administration is currently through the API. See the `backend/docs/STAGE11_*.md` guides for setup and usage details.

## Backend completion

The backend feature implementation is complete: Stages 1–11 are implemented, including Stage 10 privacy/security and Stage 11 daily-work integrations. No further backend feature stages are planned. The repository is now in maintenance and deployment mode rather than an active feature-development roadmap.

A separate front end may be built against the documented API, but it is outside this backend repository's implementation scope.

## Operational notes and known limits

**Evaluation and measurement notes**

- Grow the labelled accuracy and verification datasets and hold cases out from prompt tuning. The current datasets are small and synthetic; reported scores are diagnostics, not production accuracy guarantees.
- Test transcript chunking on genuinely long recordings, not only with small configured chunk sizes.
- Use a stronger or paid model and a held-out dataset for any final accuracy report where model quality is being evaluated.

**Deployment and operations**

- Audio/log/token retention policies, scheduled database backups with a tested restore, and alerts for stuck jobs, failing mail or stale backups remain operational follow-ups. `backend/docs/DEPLOYMENT.md` includes deployment guidance and a manual `pg_dump` command.
- Test the production Compose/TLS setup on a separate machine before relying on it; the main demonstrated workflow is a localhost setup.
- Complete live-provider acceptance checks in the actual organisation tenants: Microsoft Graph mail, Slack/Teams webhooks, Planner, Jira and both calendar providers require real credentials, permissions and destination resources.

**Known product boundaries**

- There is no web front end in this repository. The API and Swagger docs are the current interface; a separate front-end project is needed for employee and administrator screens. Assignment and acknowledgement links use `FRONTEND_BASE_URL`; the login approval link opens the API.
- Calendar sync is explicitly one-way and manager-triggered. It targets one primary calendar per connection, checks conflicts only on that connected account's primary calendar, and does not import external changes.
- Planner/Jira exports are one-way snapshots, not continuous bidirectional sync. Employee assignment requires explicit external-user mappings.
- PDF text in Indian scripts may need additional fonts. Guests joining meeting rooms from the public internet need a public address or a relay (TURN).
- Backend feature development is complete. Remaining responsibilities are environment-specific deployment, operations and any separately scoped front-end implementation.

## Project layout (inside `backend/`)

- `app/api/v1` thin HTTP routes
- `app/services` business rules, verification, pipeline
- `app/integrations` replaceable adapters (LLM, speech, diarization, mail, chat, project-management and calendar providers)
- `app/workers` Celery tasks and schedule
- `app/utils/global_rate_limit.py` rate limiting on every endpoint
- `docker-compose.yml` development, `docker-compose.prod.yml` production (with `deploy/Caddyfile`), `demo.cmd` one-command demo
- `app/models` database tables; `migrations/` holds the Alembic history
- `app/evaluation` datasets and scoring code
- `app/tests` unit tests; `app/tests/integration` database-backed tests (run with `docker compose -f docker-compose.test.yml run --rm --build tests`)
- `scripts/` superuser creation, `seed_demo.py`, `demo_run.py` and `demo_report.py` (the demo), `check_production.py`, evaluation tools, `room_bot.py` (runs a meeting without a front end) and `make_test_tracks.py` (tone files; mock Whisper only)
- `docs/` architecture, `TESTING.md`, `DEPLOYMENT.md`, Stage 6 verification notes, `ROOMS.md` (meeting rooms), integration guide, Postman collection

The earlier `STAGE6_*.md` files in this folder are patch notes from the Stage 6 iterations and can be kept as history.
