# Architecture and data model (Stages 1–6)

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

**Tasks:** `tasks` link to their `meeting` and to the current assignee. `task_assignments` is assignee history (a partial unique index allows only one current row per task). `task_updates` is append-only history. `task_evidence` links a task to the exact transcript segments behind it, so every task is traceable. Stage 6 adds `ai_verification_status`, reason and verbatim quote fields, plus `asr_confidence`. Overdue is derived from deadline and status, so a task never loses its real state. `idempotency_key` prevents duplicate task creation.

**Analysis feedback:** `analysis_feedback` stores a user's WRONG flag or proposed CORRECTION against exactly one task or decision. One current record per user/target is retained; each submission is audit-logged. Corrections are feedback, not silent mutations of source transcript or task records.

**Delivery:** `email_logs` (unique `idempotency_key`, attempts, provider message id, error, and Stage 6 `manual_approved` for preserving explicit manager approval during retries), `reminder_logs` (unique per task and schedule key, so no duplicate reminders), `notifications` (in-app), `oauth_connections` (tokens stored encrypted), `audit_logs` (append-only).

Conventions: UUID primary keys; `created_at`/`updated_at` everywhere; soft delete (`deleted_at`) on users, employees, departments, projects, meetings and tasks; enums stored as VARCHAR so adding values needs no `ALTER TYPE`; FK and filter columns indexed.

## Additions beyond the spec's table list
`meeting_documents`, `decision_evidence`, `organisation_settings`, `analysis_feedback`, and (Stage 2) `refresh_tokens` and `user_tokens`, and (Stage 3) `live_sessions`, plus `transcript_segments.speaker_match_method`, `audio_files.processed_storage_key` and Stage 6 vocabulary/verification/approval fields. Needed for MoM references, decision traceability, `/admin/settings`, accuracy feedback and safe assignment.

## Development checklist
- [x] Stage 1: structure, configuration, async database layer, initial migration, Celery/Redis wiring, Docker Compose, health endpoints and logging
- [x] Stage 2: authentication, rotating refresh tokens, RBAC, user administration, employees/departments/projects and CSV import
- [x] Stage 3: meetings, consent-gated audio processing, live recording, transcription, diarization, speaker matching and resumable Celery pipeline
- [x] Stage 4: structured LLM analysis, evidence-index validation, date/identity checks, task extraction and MoM documents
- [x] Stage 5: assignment e-mails, idempotent delivery/retries, task lifecycle/history, reminders, notifications and OAuth mail integrations
- [~] Stage 6: second-pass evidence verification and fail-closed assignment gate, labelled evaluation harness, chunked analysis, vocabulary/Hinglish prompts, ASR-confidence scoring, consented voice enrolment and correction feedback. Real-provider accuracy measurement and database-backed integration validation remain outstanding.
- [ ] Stage 7: search/history and dashboard APIs, live client updates, consistent request errors, API examples/Postman collection and integration guide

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


## AI accuracy and trust (Stage 6)

- **Independent verification.** `analysis_verification.py` makes a separate LLM call for each bounded group of candidate tasks, decisions and open questions. The verifier must return exact quotes. Backend string checks require every quote to occur verbatim in one of the cited transcript segments. Missing or invalid outputs are `NEEDS_REVIEW`; provider failure fails the analysis stage closed.
- **Automatic dispatch is gated twice.** Task extraction downgrades unverified tasks to `NEEDS_CLARIFICATION`. `assignment_service.dispatch_assignment` independently blocks unverified AI-generated tasks, and the periodic safety net only discovers verified/`NOT_REQUIRED` tasks. A manager's explicit approval is recorded in `email_logs.manual_approved`; retry jobs preserve this flag and do not accidentally turn a manually approved task into an automatic assignment.
- **Legacy safety.** The Stage 6 migration marks pre-existing meeting-generated tasks that were still `PENDING_VERIFICATION` as `NEEDS_REVIEW`, because they have no recorded second-pass verification result.
- **Long meetings.** `meeting_analysis_service.chunk_segments` creates segment-aligned overlapping windows. Model-local evidence indices are remapped to original transcript segment indices before outputs are merged and persisted. Repeated overlap items are merged conservatively; conflicting owners/deadlines remain distinct for downstream validation.
- **Vocabulary and mixed speech.** `organisation_settings.company_vocabulary` stores up to 100 normalised hints. `MeetingMeta` passes the terms to analysis prompts; `build_speech_prompt` passes a capped list to Whisper adapters. Prompt instructions preserve Hindi-English code-switching and do not allow vocabulary hints to create evidence.
- **ASR confidence.** Whisper confidence is stored on each transcript segment, averaged over task evidence, and fed into deterministic task scoring. A low confidence value (<0.70) blocks HIGH classification. This is a heuristic signal, not a calibrated probability.
- **Voice profiles.** Employee endpoints provide explicit consent and revocation. Diarization can enrol an embedding only after a clear introduction identifies a consented participant; a voice-only guess is never used for enrolment. Revocation clears the embedding.
- **Feedback and evaluation.** `analysis_feedback` stores WRONG reports and proposed corrections. `scripts/evaluate_accuracy.py` runs the starter human-labelled JSON dataset and writes a report with missed/invented action-item candidates, owner/deadline accuracy, assignment-kind and acceptance accuracy, automatic-assignment eligibility, decision quality, open-question coverage and verification outcomes by item type. Candidate extraction is intentionally scored separately from automatic-assignment eligibility: tentative and ownerless candidates may be correctly extracted but must not be auto-assigned. Assignee aliases must be explicit in the labels; arbitrary substring identity matching is not used. Verification counts are workflow coverage, not semantic verifier accuracy. Text matching remains approximate and the current three-case dataset is only a starting point; benchmark claims require a larger independently labelled test set and a real model provider.

The focused unit tests cover parsing, verification, chunking, confidence logic, scoring and schemas. The deployment team must still run the new Alembic migration against PostgreSQL, exercise a real LLM/Whisper/pyannote configuration and run database-backed integration tests before treating Stage 6 as production-validated.
