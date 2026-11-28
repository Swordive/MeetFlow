"""Builds docs/postman/*.json (Postman collection v2.1 + a local environment).

    python scripts/build_postman_collection.py

Import both files into Postman, pick the "Meeting Intelligence (local)" environment, run "1. Auth > Login" first:
its test script stores the tokens, and later requests capture meeting_id, task_id and segment_id as you go.
"""
import json
import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "postman"
BASE = "{{base_url}}"


def req(name, method, path, body=None, query=None, auth=True, test=None, desc=None, raw_body=None):
    url = {"raw": f"{BASE}/api/v1{path}", "host": [BASE], "path": ["api", "v1", *[p for p in path.strip("/").split("/") if p]]}
    if query:
        url["query"] = [{"key": k, "value": v} for k, v in query.items()]
        url["raw"] += "?" + "&".join(f"{k}={v}" for k, v in query.items())
    item = {"name": name, "request": {"method": method, "header": [], "url": url}}
    if desc:
        item["request"]["description"] = desc
    if body is not None:
        item["request"]["header"].append({"key": "Content-Type", "value": "application/json"})
        item["request"]["body"] = {"mode": "raw", "raw": json.dumps(body, indent=2)}
    if raw_body:
        item["request"]["body"] = raw_body
    if not auth:
        item["request"]["auth"] = {"type": "noauth"}
    if test:
        item["event"] = [{"listen": "test", "script": {"type": "text/javascript", "exec": test.strip().split("\n")}}]
    return item


def folder(name, items, desc=None):
    return {"name": name, "item": items, **({"description": desc} if desc else {})}


def save(var, expr):
    return f'const j = pm.response.json();\nif (pm.response.code < 300) {{ pm.collectionVariables.set("{var}", {expr}); }}'


collection = {
    "info": {"name": "Meeting Intelligence API", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
             "description": "Works against a local stack (docker compose up). Run Auth > Login first. Every error has the same shape: "
                            "{detail, error:{code,message,status,request_id}}; quote request_id (also the X-Request-ID header) in bug reports."},
    "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{access_token}}", "type": "string"}]},
    "variable": [{"key": k, "value": ""} for k in ("access_token", "refresh_token", "employee_id", "meeting_id", "task_id", "segment_id", "ack_token", "track_id", "lk_token", "invite_token", "identity", "breakout_id", "session_token")],
    "item": [
        folder("1. Auth", [
            req("Login", "POST", "/auth/login", {"email": "{{email}}", "password": "{{password}}"}, auth=False,
                test='const j = pm.response.json();\nif (pm.response.code === 200) {\n  pm.collectionVariables.set("access_token", j.access_token);\n  pm.collectionVariables.set("refresh_token", j.refresh_token);\n}'),
            req("Refresh token", "POST", "/auth/refresh", {"refresh_token": "{{refresh_token}}"}, auth=False,
                test='const j = pm.response.json();\nif (pm.response.code === 200) {\n  pm.collectionVariables.set("access_token", j.access_token);\n  pm.collectionVariables.set("refresh_token", j.refresh_token);\n}',
                desc="Refresh tokens rotate: always store the new one. Re-using an old one revokes the whole session."),
            req("Who am I", "GET", "/auth/me"),
        ]),
        folder("2. Meeting flow", [
            req("List meetings", "GET", "/meetings", query={"page": "1", "page_size": "20"}, test=save("meeting_id", "j.items.length ? j.items[0].id : pm.collectionVariables.get('meeting_id')")),
            req("Create meeting", "POST", "/meetings", {"title": "Weekly sync", "recording_consent_confirmed": True, "participant_employee_ids": [], "guest_names": []},
                test=save("meeting_id", "j.id")),
            req("Upload audio", "POST", "/meetings/{{meeting_id}}/upload-audio",
                raw_body={"mode": "formdata", "formdata": [{"key": "file", "type": "file", "src": []}]}, desc="Pick an mp3/wav/m4a... file in the Body tab."),
            req("Do not process: switch ON", "PUT", "/meetings/{{meeting_id}}/do-not-process",
                {"do_not_process": True, "reason": "Confidential discussion", "delete_audio": False},
                desc="Blocks upload, live recording and processing for this meeting. delete_audio=true also removes the stored recording."),
            req("Do not process: switch OFF", "PUT", "/meetings/{{meeting_id}}/do-not-process", {"do_not_process": False}),
            req("Process (full pipeline)", "POST", "/meetings/{{meeting_id}}/process", {}),
            req("Process (re-run analysis only)", "POST", "/meetings/{{meeting_id}}/process", {"from_stage": "ANALYZING", "force": True},
                desc="Use after fixing transcript lines; the demo meeting from seed_demo.py starts here."),
            req("Status (poll)", "GET", "/meetings/{{meeting_id}}/status", desc="Or open the WebSocket /meetings/{id}/events instead of polling."),
            req("Transcript", "GET", "/meetings/{{meeting_id}}/transcript", test=save("segment_id", "j.items.length ? j.items[0].id : ''")),
            req("Speakers", "GET", "/meetings/{{meeting_id}}/speakers"),
            req("Decisions", "GET", "/meetings/{{meeting_id}}/decisions"),
            req("Tasks of this meeting", "GET", "/meetings/{{meeting_id}}/tasks", test=save("task_id", "j.length ? j[0].id : ''")),
            req("Minutes (data)", "GET", "/meetings/{{meeting_id}}/mom"),
            req("Download minutes (PDF)", "GET", "/meetings/{{meeting_id}}/download", query={"format": "PDF"}),
        ]),
        folder("2b. Per-person tracks", [
            req("Upload tracks (one file per person)", "POST", "/meetings/{{meeting_id}}/upload-tracks",
                raw_body={"mode": "formdata", "formdata": [{"key": "files", "type": "file", "src": []}, {"key": "files", "type": "file", "src": []},
                                                            {"key": "speaker_names", "type": "text", "value": "", "disabled": True},
                                                            {"key": "offsets", "type": "text", "value": "", "disabled": True}]},
                desc="Pick one audio file per person (Zoom's per-participant files work). Names are read from the file names unless speaker_names is given."),
            req("List tracks", "GET", "/meetings/{{meeting_id}}/tracks", test=save("track_id", "j.length ? j[0].id : ''")),
            req("Fix who a track belongs to", "PATCH", "/meetings/{{meeting_id}}/tracks/{{track_id}}", {"employee_id": "{{employee_id}}"}),
            req("Set where a track starts", "PATCH", "/meetings/{{meeting_id}}/tracks/{{track_id}}", {"offset_seconds": 12.5}),
            req("Delete a track", "DELETE", "/meetings/{{meeting_id}}/tracks/{{track_id}}"),
        ]),
        folder("2c. Meeting room (native)", [
            req("Room state", "GET", "/meetings/{{meeting_id}}/room"),
            req("Start (host)", "POST", "/meetings/{{meeting_id}}/room/start", {"accept_recording_notice": True}),
            req("Join (get a LiveKit token)", "POST", "/meetings/{{meeting_id}}/room/join", {"accept_recording_notice": True},
                test=save("lk_token", "j.token"), desc="Pass url and token to the LiveKit client SDK, or paste them into meet.livekit.io (custom server)."),
            req("Lock", "POST", "/meetings/{{meeting_id}}/room/lock", {"locked": True}),
            req("Unlock", "POST", "/meetings/{{meeting_id}}/room/lock", {"locked": False}),
            req("Create guest invite", "POST", "/meetings/{{meeting_id}}/room/invites", test=save("invite_token", "j.token")),
            req("Mute a participant", "POST", "/meetings/{{meeting_id}}/room/participants/{{identity}}/mute"),
            req("Remove a participant", "POST", "/meetings/{{meeting_id}}/room/participants/{{identity}}/remove"),
            req("Make co-host", "PUT", "/meetings/{{meeting_id}}/room/participants/{{identity}}/role", {"role": "COHOST"}),
            req("Mute everyone (except hosts)", "POST", "/meetings/{{meeting_id}}/room/mute-all"),
            req("Recordings status (debugging)", "GET", "/meetings/{{meeting_id}}/room/recordings"),
            req("Attendance report", "GET", "/meetings/{{meeting_id}}/room/attendance"),
            req("Attendance report (CSV)", "GET", "/meetings/{{meeting_id}}/room/attendance", query={"format": "csv"}),
            req("Calendar file (.ics)", "GET", "/meetings/{{meeting_id}}/calendar.ics", query={"minutes": "60"}),
            req("Instant meeting (create + start + join)", "POST", "/meetings/instant",
                {"title": "Quick sync", "participant_employee_ids": [], "guest_names": [], "accept_recording_notice": True},
                test=save("meeting_id", "j.meeting_id"), desc="Managers only. Returns the meeting id and the host's join token."),
            req("Room health (admin)", "GET", "/admin/rooms/health", desc="Checks the meeting server, key, recordings folder, ffmpeg, webhooks and stuck recordings."),
            req("Waiting room: set mode", "PUT", "/meetings/{{meeting_id}}/room/waiting-room", {"mode": "GUESTS"}),
            req("Waiting room: who is waiting", "GET", "/meetings/{{meeting_id}}/room/waiting", test=save("identity", "j.length ? j[0].identity : ''")),
            req("Waiting room: admit one", "POST", "/meetings/{{meeting_id}}/room/waiting/{{identity}}/admit"),
            req("Waiting room: deny one", "POST", "/meetings/{{meeting_id}}/room/waiting/{{identity}}/deny"),
            req("Waiting room: admit all", "POST", "/meetings/{{meeting_id}}/room/waiting/admit-all"),
            req("Chat: send", "POST", "/meetings/{{meeting_id}}/room/chat", {"text": "Hello everyone"}),
            req("Chat: send privately", "POST", "/meetings/{{meeting_id}}/room/chat", {"text": "Quick question", "to_identity": "{{identity}}"}),
            req("Chat: read", "GET", "/meetings/{{meeting_id}}/room/chat", query={"limit": "100"}),
            req("Chat: export (host)", "GET", "/meetings/{{meeting_id}}/room/chat/export"),
            req("Live captions: on", "PUT", "/meetings/{{meeting_id}}/room/captions", {"enabled": True}),
            req("Live captions: off", "PUT", "/meetings/{{meeting_id}}/room/captions", {"enabled": False}),
            req("Breakouts: open (auto-assign)", "POST", "/meetings/{{meeting_id}}/room/breakouts", {"count": 2, "names": ["Design", "Build"], "assign": "AUTO"},
                test=save("breakout_id", "j.length ? j[0].id : ''")),
            req("Breakouts: list (host)", "GET", "/meetings/{{meeting_id}}/room/breakouts"),
            req("Breakouts: which one am I in", "GET", "/meetings/{{meeting_id}}/room/breakouts/mine"),
            req("Breakouts: join (get a token)", "POST", "/meetings/{{meeting_id}}/room/breakouts/{{breakout_id}}/join"),
            req("Breakouts: move someone", "PUT", "/meetings/{{meeting_id}}/room/breakouts/{{breakout_id}}/members", {"identity": "{{identity}}"}),
            req("Breakouts: close (30 s warning)", "POST", "/meetings/{{meeting_id}}/room/breakouts/close", {"countdown_seconds": 30}),
            req("End meeting", "POST", "/meetings/{{meeting_id}}/room/end"),
            req("Guest: preview invite", "GET", "/public/rooms/invite", query={"token": "{{invite_token}}"}, auth=False),
            req("Guest: join", "POST", "/public/rooms/join", {"token": "{{invite_token}}", "display_name": "Visiting Guest", "accept_recording_notice": True}, auth=False,
                test=save("session_token", "j.session_token"), desc="200 with a token, or 202 WAITING when the host uses a waiting room. Keep session_token."),
            req("Guest: am I let in yet", "GET", "/public/rooms/wait", query={"ticket": "{{session_token}}"}, auth=False),
            req("Guest: send chat", "POST", "/public/rooms/chat", {"ticket": "{{session_token}}", "text": "Hi from a guest"}, auth=False),
            req("Guest: read chat", "GET", "/public/rooms/chat", query={"ticket": "{{session_token}}"}, auth=False),
            req("Guest: my breakout", "GET", "/public/rooms/breakouts/mine", query={"ticket": "{{session_token}}"}, auth=False),
            req("Guest: join my breakout", "POST", "/public/rooms/breakouts/join", {"ticket": "{{session_token}}", "breakout_id": "{{breakout_id}}"}, auth=False),
        ]),
        folder("3. Transcript corrections", [
            req("Correct a line", "PATCH", "/meetings/{{meeting_id}}/transcript/{{segment_id}}",
                {"corrected_text": "Corrected wording of this line.", "note": "Speech recogniser misheard a name"}),
            req("Line history", "GET", "/meetings/{{meeting_id}}/transcript/{{segment_id}}/history"),
            req("Revert the correction", "DELETE", "/meetings/{{meeting_id}}/transcript/{{segment_id}}/correction"),
        ]),
        folder("4. Tasks", [
            req("List my tasks", "GET", "/tasks", query={"mine": "true"}, test=save("task_id", "j.items.length ? j.items[0].id : pm.collectionVariables.get('task_id')")),
            req("List overdue", "GET", "/tasks", query={"overdue": "true"}),
            req("Get task", "GET", "/tasks/{{task_id}}"),
            req("Acknowledge", "POST", "/tasks/{{task_id}}/acknowledge"),
            req("Change status", "PATCH", "/tasks/{{task_id}}/status", {"status": "IN_PROGRESS"}),
            req("Add progress note", "POST", "/tasks/{{task_id}}/updates", {"note": "Supplier confirmed the order."}),
            req("History", "GET", "/tasks/{{task_id}}/history"),
            req("Resolve flagged task (manager)", "POST", "/tasks/{{task_id}}/resolve", {"assignee_id": "{{employee_id}}", "deadline_date": "2026-12-31"}),
        ]),
        folder("5. Search and questions", [
            req("Search everything", "GET", "/search", query={"q": "matte finish", "limit": "5"}),
            req("Search tasks and decisions only", "GET", "/search", query={"q": "supplier", "types": "tasks,decisions"}),
            req("Ask: overdue tasks", "GET", "/search/ask", query={"question": "show me overdue tasks"}),
            req("Ask: tasks for a person", "GET", "/search/ask", query={"question": "tasks assigned to Rahul due this week"},
                desc="With two Rahuls in the demo data this returns ambiguous_assignee instead of guessing."),
            req("Ask: decisions", "GET", "/search/ask", query={"question": "decisions from last week about the supplier"}),
            req("Employee assignment history", "GET", "/employees/{{employee_id}}/assignments"),
        ]),
        folder("6. Dashboard and attention", [
            req("My dashboard", "GET", "/dashboard"),
            req("Analytics (manager+)", "GET", "/dashboard/analytics", query={"days": "30"}),
            req("Needs attention", "GET", "/attention", query={"limit": "50"}),
            req("Notifications", "GET", "/notifications", query={"unread_only": "true"}),
        ]),
        folder("7. One-click acknowledge (no login)", [
            req("Preview the link", "GET", "/public/acknowledge", query={"token": "{{ack_token}}"}, auth=False,
                desc="Paste the token from the e-mail link (?token=...). Changes nothing."),
            req("Acknowledge", "POST", "/public/acknowledge", {"token": "{{ack_token}}"}, auth=False),
        ]),
        folder("8. Admin", [
            req("Settings", "GET", "/admin/settings"),
            req("Audit log", "GET", "/admin/audit-logs", query={"action": "transcript."}),
            req("E-mail history", "GET", "/notifications/email-history"),
        ]),
    ],
}
environment = {"name": "Meeting Intelligence (local)", "_postman_variable_scope": "environment", "values": [
    {"key": "base_url", "value": "http://localhost:8001", "enabled": True},
    {"key": "email", "value": "anita.rao@demo.example.com", "enabled": True},
    {"key": "password", "value": "", "enabled": True, "type": "secret"},
]}

OUT.mkdir(parents=True, exist_ok=True)
(OUT / "MeetingIntelligence.postman_collection.json").write_text(json.dumps(collection, indent=2))
(OUT / "MeetingIntelligence.local.postman_environment.json").write_text(json.dumps(environment, indent=2))
print(f"wrote {sum(len(f['item']) for f in collection['item'])} requests to {OUT}")
