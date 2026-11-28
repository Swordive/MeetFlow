# Front-end integration guide

Base URL (local): `http://localhost:8001`. All endpoints are under `/api/v1`. Interactive docs: `/docs`. A ready
Postman collection is in `docs/postman/` (import both files; run **Auth > Login** first).

## 1. Conventions

**Auth.** `POST /auth/login` returns `access_token` (30 min) and `refresh_token` (14 days). Send
`Authorization: Bearer <access_token>`. When a call returns 401, call `POST /auth/refresh` once with the refresh token,
store **both** new tokens (refresh tokens rotate; re-using an old one ends the session) and retry.

**Roles.** `EMPLOYEE < MANAGER < ADMIN < SUPER_ADMIN`. The server filters every list by role (employees see what
concerns them, managers their team, admins everything), so the same URL returns different rows for different people.
Hide buttons by role, but never rely on that for security.

**Errors.** Every error has the same shape, so one handler is enough:

```json
{ "detail": "Task not found.",
  "error": { "code": "not_found", "message": "Task not found.", "status": 404, "request_id": "9f1c...", "details": [] } }
```

`code` is stable (`unauthorized`, `forbidden`, `not_found`, `conflict`, `validation_error`, `rate_limited`,
`internal_error`, ...). Show `message` to people. For 422, `error.details` lists each field
(`{"field": "title", "in": "body", "message": "...", "type": "missing"}`). Every response carries `X-Request-ID`
(you may send your own, 8-64 chars of `A-Z a-z 0-9 . _ -`); put it in bug reports so the server log line can be found.
The browser can read the header (it is exposed through CORS).

**Pagination.** Lists return `{items, total, page, page_size}`; query with `page` (from 1) and `page_size` (max 200).

**Dates.** Timestamps are ISO-8601 UTC. Task deadlines are plain dates. `is_overdue` is computed by the server; never store it.

## 2. The meeting flow

1. `POST /meetings` with `recording_consent_confirmed: true` and `participant_employee_ids`.
2. `POST /meetings/{id}/upload-audio` (multipart field `file`), or stream live over the WebSocket `/meetings/{id}/live`.
3. `POST /meetings/{id}/process` with `{}`. It returns 202 at once; the work happens in the background.
4. Follow progress with the **events socket** (below) or poll `GET /meetings/{id}/status` every 2-3 s until
   `COMPLETED` or `FAILED` (`failure_reason` says why; calling `/process` again resumes at the failed stage).
5. Show `/transcript`, `/speakers`, `/decisions`, `/tasks`, `/mom`, and `/download?format=pdf|docx|html`.

**Hosting the meeting itself.** The backend can run the call (LiveKit underneath): `docs/ROOMS.md` has the whole contract for
the front end: start, join with a token, guest links, host controls, recording consent, and what happens after the meeting ends.

**Per-person audio (tracks), optional.** The normal input is one recording of the whole meeting. If you happen to have one file per person
(for example Zoom's local per-participant recordings) you can upload those instead:
`POST /meetings/{id}/upload-tracks` (multipart, field `files` repeated; optional `speaker_names` and `offsets` as JSON lists with
one entry per file). Each file is tied to an employee by name, read from the file name or from `speaker_names`; an unclear name
comes back as `AMBIGUOUS` or `UNMATCHED` with `unresolved > 0`, and `/process` refuses (409) until each is fixed with
`PATCH /meetings/{id}/tracks/{track_id}` (or you pass `allow_unresolved_tracks: true` to process them as unidentified speakers).
Every file is transcribed separately, moved onto the meeting clock by its `offset_seconds`, and merged, so the speaker is known
from the track and diarization is skipped. Tracks take precedence over a mixed recording. `warnings` in the upload reply says
when a track's length does not fit the others or the full recording. Zoom's local recording with "record a separate audio file
for each participant" produces exactly these files. Tracks can be changed or deleted only before a transcript exists; after
that fix speakers with `PATCH /meetings/{id}/speakers`.

**Privacy switch.** `PUT /meetings/{id}/do-not-process` with `{"do_not_process": true, "reason": "...", "delete_audio": false}`
(managers) makes the server refuse upload, live recording and processing for that meeting with a 409 whose message
carries the reason; a job queued a moment earlier also stops. `delete_audio: true` removes the stored recording at the
same time (it cannot be undone). `{"do_not_process": false}` lifts it. `MeetingRead` has `do_not_process` and
`do_not_process_reason`, so show a lock badge and disable the upload and process buttons. You can also create a meeting
already marked (`do_not_process: true` in `POST /meetings`). Changes are blocked with 409 while the meeting is processing.

Statuses: `UPLOADED, QUEUED, TRANSCRIBING, DIARIZING, ANALYZING, EXTRACTING_TASKS, GENERATING_MOM, COMPLETED, FAILED`.
`progress_percent` is a rough guide, not a time estimate.

### Live status socket

`ws://localhost:8001/api/v1/meetings/{id}/events`

```
client -> {"type":"auth","token":"<access token>"}          first message, within 10 s
server -> {"type":"auth_ok"}
server -> {"type":"snapshot","status":"ANALYZING","progress_percent":65,...}   same fields as /status
server -> {"type":"meeting.status","status":"EXTRACTING_TASKS","progress_percent":80,"meeting_id":"...","at":"..."}
server -> {"type":"meeting.completed", ...}  or  {"type":"meeting.failed","failed_stage":"ANALYZING","failure_reason":"..."}
server -> {"type":"ping"}                                    about every 25 s
```

The token is sent as a message, not in the URL, so it never reaches access logs. Browsers cannot set headers on a
WebSocket, which is why. If the socket drops, reconnect: you get a fresh snapshot. If the server answers
`{"type":"error","code":503}` live updates are unavailable; fall back to polling `/status`.

## 3. Reviewing what the AI produced

Tasks and decisions carry `ai_verification_status` and `ai_verification_details` (per-field verdicts, exact quotes,
`assignment_ready`). Show quotes next to the item; they are checked in code to be exact transcript text.

* **A task is e-mailed automatically only when verification passed.** Otherwise it is `NEEDS_CLARIFICATION`
  with a `clarification_reason`; a manager settles it with `POST /tasks/{id}/resolve`.
* **Wrong item?** `POST /meetings/{id}/analysis-feedback` records "this is wrong" or a corrected value.
* **Wrong transcript line?** `PATCH /meetings/{id}/transcript/{segment_id}` with `{"corrected_text": "...", "note": "..."}`.
  The original ASR text is kept in `original_text`; `text` is what to display; `DELETE .../correction` reverts;
  `GET .../history` shows who changed it and the previous wording. If the reply says `reanalysis_recommended: true`,
  tasks and decisions were extracted from the older wording: offer a button that calls
  `POST /meetings/{id}/process` with `{"from_stage":"ANALYZING","force":true}`. Corrections are blocked (409)
  while the meeting is processing.
* **Unidentified speakers?** `PATCH /meetings/{id}/speakers` maps a label to an employee (or merges two labels).

## 4. Dashboards, search and the attention queue

| Need | Call |
| --- | --- |
| Home screen for any user | `GET /dashboard` (own open/overdue/due soon/awaiting acknowledgement, upcoming tasks, recent meetings) |
| "What should I do next?" | `GET /attention` (ranked; `severity` 3 urgent, 2 important, 1 routine; `suggested_action` is plain text; `task_id`/`meeting_id` link to the item) |
| Manager/admin charts | `GET /dashboard/analytics?days=30` (managers: their team; admins: everything plus e-mail delivery stats) |
| Search box | `GET /search?q=...` (grouped hits: meetings, transcript lines with `start_time`, decisions, tasks; each has a `snippet`) |
| "Ask" box | `GET /search/ask?question=...` |
| Someone's history | `GET /employees/{id}/assignments` (every task ever assigned, including ones later reassigned) and `GET /tasks/{id}/history` |

`/search/ask` is deterministic (database filters, no AI). It returns `understood`, a list of plain-English statements
of how the question was read: show it under the answer so people can see what was actually searched. If a first name
matches several people (the demo data has two Rahuls) the reply has `ambiguous_assignee` and **no results**; show the
candidates and let the user choose, then use `GET /tasks?assignee_id=...`. Examples: `overdue tasks`,
`my pending tasks next week`, `tasks assigned to Priya due this week`, `decisions from last month about the supplier`,
`disagreements about the release date`.

## 5. One-click acknowledge from the e-mail

Assignment e-mails contain `FRONTEND_BASE_URL/acknowledge?token=<signed token>`. Build that page like this:

1. On load, `GET /public/acknowledge?token=...` (no login, **changes nothing**, so e-mail link scanners are harmless).
   It returns the task title, deadline, and `outcome`: `can_acknowledge` or `already_acknowledged`.
2. Show a confirm button. On click, `POST /public/acknowledge` with `{"token": "..."}` -> `outcome: "acknowledged"`.
   Repeating it is safe.
3. Handle: `410` (link expired: send the person to log in), `409` (task reassigned, cancelled, or not ready), `400` (invalid link), `429` (slow down).

The token is bound to one task and the person it was assigned to, expires after `ACK_LINK_TTL_DAYS` (default 14), and
stops working if the task is reassigned. It can do nothing except acknowledge that one task.

## 6. Demo data

`docker compose exec api python scripts/seed_demo.py` loads a demo organisation (logins printed once; all addresses
end in `@demo.example.com`, a reserved domain, so nothing can be e-mailed) and a scripted meeting with a ready transcript. Then log in as
`anita.rao@demo.example.com` and `POST /meetings/{id}/process` with `{"from_stage":"ANALYZING"}`.
It expects: 2 clear assignments, 1 ambiguous owner ("Rahul": two exist), 1 suggestion, 1 confirmed decision,
1 disagreement and open questions. Rerun the script safely; it skips what exists.

## 7. Things to know

* CORS allows the origins in `CORS_ORIGINS` (comma-separated). Add your dev server's origin there.
* Uploads are limited by `MAX_UPLOAD_MB`; large files should show upload progress and handle 413/422/409 (duplicate recording).
* `/docs` and `/redoc` are disabled when `APP_ENV=production`.
