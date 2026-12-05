# MeetFlow frontend

MeetFlow's frontend is a React 18 + Vite single-page application. It talks to the FastAPI backend through `/api/v1` and uses the backend's bearer-token/session endpoints. The interface keeps the existing MeetFlow design system: Inter for all UI text (headings use heavier weight and tighter spacing), JetBrains Mono metadata, a near-black surface palette and the yellow accent.

## Requirements

- Node.js 18 or newer (Node 20 LTS is a good default).
- npm (included with Node.js).
- The MeetFlow FastAPI backend running locally for authenticated data and live-room features.

## Initialise and run locally

1. Start the backend first in a separate terminal. The repository's setup guide is the top-level `../README.md`; its quick start is run from the `backend/` directory. In summary:

   ```bash
   cd backend
   cp .env.example .env
   # Set JWT_SECRET_KEY in .env before starting the API.
   docker compose build
   docker compose up -d
   ```

   On Windows PowerShell, use `Copy-Item .env.example .env` for the copy step. The default API address is `http://localhost:8001`. Create the first administrator using `docker compose run --rm api python scripts/create_superuser.py you@company.com` from `backend/`.
2. Open a second terminal in the project and run:

   ```bash
   cd frontend
   ```

3. Create the local environment file. macOS/Linux:

   ```bash
   cp .env.example .env
   ```

   Windows PowerShell:

   ```powershell
   Copy-Item .env.example .env
   ```

4. Install the frontend dependencies:

   ```bash
   npm install
   ```

5. Start Vite:

   ```bash
   npm run dev
   ```

6. Open **http://localhost:3000** and sign in with an existing registered and verified MeetFlow account.

The Vite development server proxies `/api` to `VITE_API_PROXY` (default `http://localhost:8001`). When the API is running on another address, update `VITE_API_PROXY` in `frontend/.env`, then restart Vite. Do not add `/api/v1` to `VITE_API_PROXY`; the frontend API client adds that prefix itself. For native LiveKit rooms, set `ROOMS_ENABLED=true` in `backend/.env` and start the optional services from `backend/` with `docker compose --profile rooms up -d --build`. Direct browser-microphone recording on a meeting detail page uses the backend live-audio WebSocket and does not require the LiveKit profile.

## Useful commands

```bash
npm run dev       # local development server at port 3000
npm run build     # production build in frontend/dist
npm run preview   # preview the production build at port 3000
```

For a deployed frontend, set `VITE_API_URL` to the full API base URL including `/api/v1` before running `npm run build`. Add the deployed frontend origin to the backend's `CORS_ORIGINS`. `VITE_API_PROXY` is for the local Vite development server; it is not a production reverse proxy.

## Frontend screens and backend coverage

| Area | Frontend route / surface | Main backend integration |
|---|---|---|
| Authentication | `/login`, `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/auth/callback` | Login, registration, e-mail verification, password reset, OAuth exchange, MFA challenge, token refresh/logout |
| Dashboard | `/` | Dashboard metrics, upcoming meetings and assigned task information |
| Meetings | `/meetings`, `/meetings/:id` | Meeting CRUD, participant management, recording consent, do-not-process privacy control, uploaded audio, direct browser-microphone WebSocket capture, per-speaker track upload/mapping, live event updates with polling fallback, analysis status/process, transcript correction/history, speakers, decisions, tasks, MoM approval/rejection/AI revision and PDF/DOCX/HTML downloads |
| Live meetings | `/meetings/:id/room`, `/join` | Instant meeting creation, LiveKit join, room lock/end, participant roles/mute/remove, waiting room, guest invites, chat, captions, recordings, attendance reports/CSV, chat export and breakout rooms |
| Tasks | `/tasks`, `/tasks/:id`, `/acknowledge` | Task search and filters, create/edit, status transitions, acknowledgement, updates, clarification resolution, reassignment, assignment dispatch, task/assignment/escalation history, external export and calendar deadline sync |
| Search and work queues | `/search`, `/attention`, `/analytics` | Search/ask, attention queue and dashboard analytics |
| Notifications | `/notifications` | Notification listing, mark-read and manager-visible e-mail history |
| Management | `/manage` | Employee/departments/projects directory, CSV import, assignment history, project membership, account roles/activation, audit logs, AI feedback summaries, room health and connected integrations |
| Personal settings | `/settings` | Profile, account export/deletion, TOTP two-factor setup/disable/recovery codes, personal voice-profile consent/enrolment/rebuild/revocation and admin organisation settings |

Access to controls is role-aware. The backend remains authoritative and can still reject a request when the signed-in account does not have the required permission.

## Integrations and backend configuration

The management area provides UI for the integration routes the backend exposes:

- Mail: Gmail/Microsoft OAuth connection status and test email.
- Chat notifications: Slack and Microsoft Teams webhook destinations, event subscriptions, tests and delivery history.
- Calendars: Google and Microsoft connection status, meeting-event sync and task-deadline sync. Sync is one-way from MeetFlow; external calendar edits are not imported. Managers can copy a calendar connection ID from **Manage → Integrations → Calendars**.
- Task destinations: Jira Cloud and Microsoft Planner connection setup, test, enable/disable, task export and retry/history.

Provider credentials, OAuth client configuration, LiveKit settings, mail delivery configuration and encryption secrets remain backend environment settings. In particular, configure the backend's `TOKEN_ENCRYPTION_KEY` before storing integration credentials. The daily digest is controlled by backend environment settings (`DAILY_DIGEST_ENABLED` and `DAILY_DIGEST_SEND_HOUR`); the backend does not expose a frontend settings endpoint for changing its scheduler.

## Notes

- This folder contains frontend code only. The FastAPI backend is the source of truth for API behaviour, permissions, validation and data persistence.
- The frontend does not replace backend environment setup or third-party provider setup. A visible integration form cannot make an unconfigured OAuth provider or external service available by itself.
- For local API inspection, use the backend's FastAPI docs at `http://localhost:8001/docs`.
