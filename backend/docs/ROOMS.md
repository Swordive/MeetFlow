# Native meeting rooms

The backend can host meetings itself, the way Zoom's servers do. **LiveKit** (open source, self-hosted) carries the audio and
video; this backend is the control plane: who may enter, the recording notice, host controls, recording, and handing the
finished meeting to the analysis pipeline. The front end only needs the LiveKit client SDK and the endpoints below.

```
front end ──(our API)──► join token ──► LiveKit server ◄── recording service (egress)
                                              │ webhooks                 │ captures each microphone to a temporary file
                                              ▼                          ▼
                                       our backend  ◄──── files in the shared recordings volume
                                              │ room ends: the captures are combined into ONE recording of the whole meeting
                                              ▼
                      one meeting recording ─► transcription ─► speaker separation ─► speaker naming ─► minutes, decisions, tasks, e-mails
                                               (exactly the pipeline an uploaded recording goes through)
```

## Turn it on
1. In `.env`: `ROOMS_ENABLED=true` (and, outside development, your own `LIVEKIT_API_SECRET`, 32+ characters).
2. `docker compose --profile rooms up -d --build`  (adds the `livekit` and `egress` containers; nothing else changes).
3. Check `docker compose logs livekit egress` shows both started, then follow "Try it without a front end" below.

Ports: 7880 (signalling and LiveKit's HTTP API), 7881/tcp and 7882/udp (media). For other devices on your network set
`LIVEKIT_NODE_IP` to this computer's LAN address and `LIVEKIT_URL=ws://<that address>:7880`, then restart. Guests on the
internet need a public address or a relay (TURN); that is a deployment step, not covered here.

## The contract for the front end
| Step | Call | Notes |
| --- | --- | --- |
| Show the lobby | `GET /meetings/{id}/room` | `room_state` NONE/OPEN/ENDED, `locked`, `recording`, `recording_notice`, `participants` (with `present`), `can_manage` |
| Host starts | `POST /meetings/{id}/room/start` `{"accept_recording_notice": true}` | needed for a recorded meeting; the host's acceptance is the organiser's consent |
| Anyone joins | `POST /meetings/{id}/room/join` `{"accept_recording_notice": true}` | returns `url`, `token`, `identity`, `role`; pass `url` and `token` to `room.connect(url, token)` in the LiveKit SDK. Hosts and managers start the room if needed. 409 until the notice is accepted or while the host has not started |
| Guest link | `POST /meetings/{id}/room/invites` (host) | returns `invite_url` = `FRONTEND_BASE_URL/join?invite=<token>` |
| Guest lobby | `GET /public/rooms/invite?token=` | no login: title, state, locked, recording notice |
| Guest joins | `POST /public/rooms/join` `{"token","display_name","accept_recording_notice"}` | no login; returns the same `url`/`token`. Guests are never matched to employees, whatever name they type |
| Lock | `POST /meetings/{id}/room/lock` `{"locked": true}` | people inside stay; hosts and managers can still enter |
| Mute / remove | `POST .../participants/{identity}/mute` and `/remove` | removed employees cannot re-join this meeting |
| Co-host | `PUT .../participants/{identity}/role` `{"role": "COHOST"}` | enforced here; show controls by `role` |
| End | `POST /meetings/{id}/room/end` | ends for everyone, then recordings are collected and analysed |

Extras:

| Need | Call |
| --- | --- |
| One-click meeting | `POST /meetings/instant` `{"title","participant_employee_ids","accept_recording_notice"}` (managers): creates the meeting, opens the room, returns `meeting_id` and the host's `join` token |
| Mute everyone | `POST /meetings/{id}/room/mute-all` (except hosts and co-hosts; people can unmute themselves) |
| Join muted | `join` responses carry `start_muted` (from `ROOM_START_MUTED`): a hint for the client to start with the microphone off |
| Attendance | `GET /meetings/{id}/room/attendance` (or `?format=csv`): first arrival, last departure, minutes actually present across all stays, notice acceptance time |
| Calendar entry | `GET /meetings/{id}/calendar.ics?minutes=60`: a file for Google, Outlook or Apple Calendar with the join link `FRONTEND_BASE_URL/meetings/{id}` |
| "Meeting started" | invited employees with accounts get a notification when the host opens the room (`GET /notifications`) |
| Forgotten rooms | a room still open after `ROOM_MAX_HOURS` (default 8) is ended automatically and its recording is collected |
| Recording status | `GET /meetings/{id}/room/recordings`: each microphone capture with its status and error |
| Health check | `GET /admin/rooms/health` (administrators): meeting server, key, recordings folder, ffmpeg, webhooks, stuck recordings, with what to fix |

Roles: `HOST` (creator or organiser), `COHOST` (promoted by the host, or an administrator), `PARTICIPANT`, `GUEST`. Hosts and co-hosts can
lock, mute, remove, invite and end; only the host (or an administrator) promotes. Tokens carry no admin rights: every control goes
through this API, which checks the role.

After the call: watch `/meetings/{id}/events` (WebSocket). Besides the usual status events it now sends `room.started`,
`room.ended` and `room.finalized` (with `recording_ready` and `processing_started`). The minutes, decisions and tasks then appear as for any meeting.

## Waiting room, chat, live captions and breakout rooms

**Waiting room.** `PUT /meetings/{id}/room/waiting-room` with `{"mode": "OFF" | "GUESTS" | "EVERYONE"}` (hosts and co-hosts). With `GUESTS`
people without an account wait; with `EVERYONE` everyone except hosts and co-hosts waits. A person who has to wait gets **HTTP 202**
`{"admission": "WAITING", ...}` instead of a token:
* employees call `POST /room/join` again every few seconds until they get a token (or a 403 if refused);
* guests poll `GET /public/rooms/wait?ticket=<session_token>` (the `session_token` came back with the 202).

Hosts see `waiting_count` in `GET /room`, the list in `GET /room/waiting`, and a `room.waiting` event (with a count only) on the
events socket. They answer with `POST /room/waiting/{identity}/admit`, `.../deny` or `/waiting/admit-all`. Switching the mode to `OFF`
lets everyone in. A denied employee cannot get a token; a denied guest could use the invite again, so lock the room to keep them out.

**Chat.** `POST /meetings/{id}/room/chat` `{"text", "to_identity"?}` sends to the room (or privately to one person). It is delivered live
over LiveKit's data channel (**topic `chat`**, JSON `{type:"chat", id, from, name, text, at, to}`) and stored, so `GET /room/chat?after=<ISO time>`
returns what you may see (public messages and your own private ones). Guests use `POST`/`GET /public/rooms/chat` with their `ticket`.
`GET /room/chat/export` gives the public chat as a text file (hosts; private messages are never included). A do-not-process meeting
relays messages but keeps no history. Text is plain: escape it when displaying. The front end can also listen for the data channel
messages directly and use the API only to send and to load history.

**Live captions.** `PUT /meetings/{id}/room/captions` `{"enabled": true}` (hosts and co-hosts). With captions on, a separate **captions
agent** (the `captions` service, started with the `rooms` profile) joins the room as a participant called "Live captions", listens to each
microphone, transcribes phrase by phrase with the same Whisper setup as the rest of the backend, and sends the text to the room over the
data channel (**topic `captions`**, JSON `{type:"caption", from, name, text, at}`). Clients display these as they arrive. Captions are
not stored; the real transcript still comes from the analysis after the meeting. Notes: the agent needs the LiveKit client package
(`INSTALL_ML=true` build); with `WHISPER_PROVIDER=mock` it sends canned lines so you can see the feature without a speech model; real
captions compete with the analysis for the same CPU/GPU, so use a small model on a shared machine.

**Breakout rooms.** `POST /meetings/{id}/room/breakouts` `{"count": 3, "names": [...], "assign": "AUTO" | "MANUAL" | "NONE", "assignments": {identity: roomNumber}}`
(hosts and co-hosts) creates separate LiveKit rooms. AUTO deals present participants evenly; hosts and co-hosts stay in the main room and may visit any.
Each assigned person gets a data message in the main room (**topic `breakout`**, `{type:"breakout_assigned", breakout_id, name}`); the client then
calls `POST /room/breakouts/{id}/join` (guests: `POST /public/rooms/breakouts/join`) for a token, disconnects from the main room and connects with it.
`GET /room/breakouts/mine` says where you belong; `PUT /room/breakouts/{id}/members` moves someone. `POST /room/breakouts/close` `{"countdown_seconds": 30}`
tells everyone in the breakouts (`{type:"breakout_closing", seconds}`), then closes the rooms; clients return with `POST /room/join`. Ending the meeting
closes all breakouts at once. Breakout rooms are **not recorded** and time spent in them is not counted in the attendance report.

## What gets recorded, and consent
* The meeting is stored as **one recording** with everyone's voice in it, like any uploaded recording. The analysis then does the
  usual work on it: transcription, separating the speakers, naming them (self-introductions, enrolled voice profiles, the
  participant list), and extracting decisions and tasks.
* To produce that recording, each person's **microphone** (not camera, screen share or shared-screen sound) is captured to a
  temporary file in the shared `recordings` volume while the call runs. When the room closes the captures are laid onto one
  timeline and mixed into the single recording, and the temporary files are deleted. They are not used to label speakers.
* The recording notice text comes from `ROOM_RECORDING_NOTICE`; each person's acceptance time is stored (`notice_accepted_at`).
* A meeting marked **do-not-process** still works as a call but nothing is recorded. Switching it on during a call stops recording and discards what was captured.
* Guests are anonymous participants; the analysis names them only if they introduce themselves or are matched like anyone else.

## Try it without a front end
* **LiveKit's own web client:** open https://meet.livekit.io, choose the custom server option, paste `ws://localhost:7880` and a token
  from `POST .../room/join` (it must be a browser on the same computer, or set `LIVEKIT_NODE_IP`). Speak; end the meeting with the API.
* **The test bot** publishes WAV files as participants, so a whole meeting can run unattended:
  ```
  pip install livekit httpx
  python scripts/room_bot.py --api http://localhost:8001 --meeting <meeting id> \
     --persona anita.rao@demo.example.com:<password>:talk1.wav --persona rahul.verma@demo.example.com:<password>:talk2.wav:5
  ```
  WAVs must be 16-bit mono PCM (convert with `ffmpeg -i in.m4a -ar 16000 -ac 1 -c:a pcm_s16le talk1.wav`). The number after the
  last colon delays that person's start by that many seconds. The bot ends the meeting when everyone has finished.
  With `WHISPER_PROVIDER=mock` the transcript is canned whatever was said; with real Whisper it is the real speech.

## If something does not work
Start with `GET /admin/rooms/health`: it checks the usual suspects below and says which one is broken.

| Symptom | Likely cause |
| --- | --- |
| `503 Meeting rooms are not enabled` | `ROOMS_ENABLED` is not `true` (restart api and worker after changing `.env`) |
| `502 The meeting server is not reachable` | the `rooms` profile is not running, or `LIVEKIT_API_URL` is wrong (inside Docker it is `http://livekit:7880`) |
| Joins, but no audio or video | the media address: set `LIVEKIT_NODE_IP` and `LIVEKIT_URL` to the address the browser can reach, restart `livekit` |
| Webhooks 401 | the key and secret differ between `.env` and the `livekit` container: both read `LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET` |
| Nobody recorded: `room_recordings.status = FAILED` | `docker compose logs egress`; the egress container must reach `ws://localhost:7880` and write to `/recordings` |
| `nothing-recorded` after the call | no microphone was published, or the capture files were not found in the shared volume |
| Recording exists but the speakers are wrong | that is the speaker-separation stage working on a mixed recording: real pyannote (not the mock) and, for naming, introductions or enrolled voices |
| Captions never appear | the `captions` service is not running (`docker compose --profile rooms up -d`), the image was built without `INSTALL_ML=true` (no LiveKit client), or captions are off for the meeting |
| Waiting person never gets in | employees must call `join` again, guests must poll `GET /public/rooms/wait`; neither happens by itself |
| Meeting ended but no analysis | `ROOM_AUTO_PROCESS=false`, the meeting is do-not-process, or consent was not given; start it with `POST /meetings/{id}/process` |

Not built: a public TURN/relay setup, per-person permissions (for example "cannot share screen"), and recording of breakout rooms.
