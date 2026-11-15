# Architecture and data model (Stage 1)

## Layers
- `api/v1` thin HTTP routers: validation, authorisation, hand-off to services or jobs.
- `services` business logic and deterministic validation (Stage 2+).
- `integrations` replaceable adapters: LLM, speech recognition, Gmail, Microsoft Graph, storage.
- `workers` Celery tasks. Every long operation (audio, ASR, diarization, LLM, documents, e-mail, reminders) runs here, never in a request handler.
- `models` SQLAlchemy 2.0 entities; Alembic owns schema changes.

Principle: **the LLM extracts, the backend decides.** Raw LLM output is validated (Pydantic) and checked against the employee directory before anything is created or any e-mail is sent.

## Entity relationships
**Organisation:** `departments` 1-N `employees` (self-referencing `manager_id`). `projects` N-M `employees` via `project_members`. `users` (login accounts, with a role) optionally link 1-1 to an `employee`. `speaker_profiles` is 1-1 with an employee and holds an optional voice embedding plus consent. `organisation_settings` is a single row (timezone, confidence thresholds, reminder schedule, MoM formats, retention).

**Meetings:** `meetings` belong to an organiser (employee), project and department, and carry pipeline `status`, `failed_stage`, `failure_reason` and recording-consent fields. Children: `meeting_participants`, `audio_files` (sha256 for duplicate detection), `transcript_segments`, `meeting_topics`, `meeting_decisions`, `meeting_documents` (generated PDF/DOCX/HTML MoM files).

**Transcript:** each segment stores `original_text` (raw ASR, never modified) and `corrected_text` (AI/human corrections) separately, plus `speaker_label`, an optional matched `employee_id`, match confidence and a manual-override flag.

**Decisions:** `meeting_decisions.kind` distinguishes CONFIRMED, PROPOSED, SUGGESTION, HYPOTHETICAL, DISAGREEMENT and UNRESOLVED. `decision_evidence` links each to its transcript segments.

**Tasks:** `tasks` link to their `meeting` and to the current assignee. `task_assignments` is assignee history (a partial unique index allows only one current row per task). `task_updates` is append-only history. `task_evidence` links a task to the exact transcript segments behind it, so every task is traceable. Overdue is derived from deadline and status, so a task never loses its real state. `idempotency_key` prevents duplicate task creation.

**Delivery:** `email_logs` (unique `idempotency_key`, attempts, provider message id, error), `reminder_logs` (unique per task and schedule key, so no duplicate reminders), `notifications` (in-app), `oauth_connections` (tokens stored encrypted), `audit_logs` (append-only).

Conventions: UUID primary keys; `created_at`/`updated_at` everywhere; soft delete (`deleted_at`) on users, employees, departments, projects, meetings and tasks; enums stored as VARCHAR so adding values needs no `ALTER TYPE`; FK and filter columns indexed.

## Additions beyond the spec's table list
`meeting_documents`, `decision_evidence`, `organisation_settings`, and (Stage 2) `refresh_tokens` and `user_tokens`, and (Stage 3) `live_sessions`, plus `transcript_segments.speaker_match_method` and `audio_files.processed_storage_key`. Needed for the MoM reference, decision traceability and `/admin/settings`.

## Development checklist
- [x] Stage 1: structure, config, async DB layer, 24 tables, Alembic wiring, Celery/Redis wiring, Docker Compose, health endpoints, logging, schema tests
- [ ] Stage 1: generate and commit the initial migration (needs a running Postgres)
- [x] Stage 2: auth (JWT, rotating refresh tokens, reset, verification), RBAC, user admin, employees/departments/projects, CSV import (needs migration `auth tokens`; integration tests come in Stage 7)
- [x] Stage 3: meetings with role-based visibility, audio upload (magic-byte and ffprobe validation, size limit, duplicate detection), live WebSocket recording with resume, transcription (faster-whisper / OpenAI / mock), diarization (pyannote / none / mock), speaker-to-employee matching, manual speaker correction, Celery pipeline with resumable stages (needs migration `meetings pipeline`)
- [ ] Stage 4: LLM provider layer, structured analysis, MoM documents, task extraction and validation
- [x] Stage 5: automatic assignment e-mails (Gmail, Microsoft Graph, log provider) with idempotent delivery and retries, task state machine and task APIs (acknowledge, status, progress, reassign, resolve, history), reminders with configurable schedule, notifications, admin settings, audit log and OAuth connections (no migration needed)
- [ ] Stage 6: task APIs, history/search, dashboards and analytics
- [ ] Stage 7: unit, integration and end-to-end tests, Docker verification, final docs

## Processing pipeline (Stage 3)
`POST /meetings/{id}/process` atomically moves the meeting to QUEUED and enqueues one Celery job (queue `pipeline`). The job validates and converts the audio once (16 kHz mono WAV), then runs the stages in `pipeline_service.STAGES`: TRANSCRIBING (stores raw ASR text in `original_text`, never edited afterwards), DIARIZING (assigns speakers by temporal overlap, then maps them to participants using introductions and consented voice profiles). Stage 4 appends ANALYZING, GENERATING_MOM and EXTRACTING_TASKS to the same list; until then a meeting ends as COMPLETED after diarization.

Failure handling: a stage failure sets `status=FAILED`, `failed_stage` and `failure_reason` and notifies the creator. That row is the dead-letter record: nothing is lost, and `/process` resumes from the failed stage. Transient provider errors retry with backoff inside the stage; permanent ones (corrupt audio, no speech) fail immediately.

Identity rules: voice similarity must pass a threshold and beat the runner-up by a margin; introductions must match exactly one participant; if the two disagree, or two speakers map to one person, nobody is assigned. Candidates are limited to the meeting's participant list.

## Analysis, tasks and minutes (Stage 4)
- **The model extracts, code decides.** The LLM returns JSON that is validated against `schemas/analysis.py`; an invalid reply is sent back with the exact errors (up to `LLM_MAX_RETRIES`), and if it never validates the stage fails and nothing is stored.
- **Evidence by segment number, not id.** The model cites the bracketed transcript numbers it was shown; the backend drops any number that does not exist and discards a decision or task left with no evidence, so references cannot be invented.
- **Dates are never interpreted by the model.** It reports the wording ("by Friday"); `deadline_logic.py` resolves it against the meeting date and timezone. Ambiguous wording keeps the original text, sets `deadline_needs_clarification`, and downgrades the task.
- **Bands.** HIGH needs: an explicit assignment, a verified employee, a clear deadline (or none), no conflicts, and a combined score above the threshold. MEDIUM becomes `NEEDS_CLARIFICATION` with a reason. LOW (no owner, hypothetical, too uncertain) is not a task; it is kept as a pending issue with its evidence. Checks can only downgrade.
- **Execution order.** Task extraction runs before minutes generation so the minutes can list the tasks. A failure in one stage never forces an earlier one to repeat, and each stage skips work that already exists unless `force` is set.
- **Idempotency.** A task's key is derived from meeting, normalised title and assignee, so reprocessing never duplicates a task. Tasks are never auto-deleted.
- **Untrusted transcript.** Spoken text is fenced in the prompt, cannot close the fence, and the model is told not to follow instructions found in it. The model has no tools: it can only return the JSON structure, which is then validated.

## Assignments, tracking and reminders (Stage 5)
- **Never e-mail an invented address.** The recipient is read from the employee directory at send time. If the assignee is inactive or has no address, the task is flagged `NEEDS_CLARIFICATION` instead.
- **Exactly-once sending.** An `email_logs` row with a unique idempotency key (`task`, `assignee`, `assignment number`) is created before sending and locked while sending. 'Sent' is committed immediately after the provider accepts the message and before the task becomes ASSIGNED, so a crash can only repeat the finishing step, never the e-mail. A failed attempt keeps the task `PENDING_VERIFICATION` and the same row is retried (delays double each time); after the limit the creator is notified.
- **Safety nets.** Jobs are submitted best-effort; `email.dispatch_pending` (every 2 minutes) finds verified tasks that were never sent and failed deliveries due for retry, so a lost job or a Redis outage only delays delivery.
- **State machine.** `task_state_logic.py`: assignees may acknowledge, start, complete or dispute; managers may also cancel, reopen and clear flagged tasks; ASSIGNED is entered only by a successful send; OVERDUE is derived from the deadline.
- **Visibility.** Employees see their own tasks; managers see tasks they created or assigned, their own and their direct reports'; administrators see all. Anything else returns 404, not 403, so existence is not revealed.
- **Reminders.** `reminder_logs` has a unique (task, slot) key claimed before sending. Changing a deadline clears the task's reminder history so reminders follow the new date.
- **OAuth.** Tokens are encrypted with `TOKEN_ENCRYPTION_KEY` (Fernet), refreshed under a row lock, and a revoked authorisation deactivates the connection. The OAuth callback is authorised by a 10-minute signed `state` issued to a logged-in administrator.
