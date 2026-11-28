# Homingo frontend

React + Vite single-page application integrated with the latest Homingo FastAPI backend in `../backend`. The frontend uses the backend's `/api/v1` endpoints and bearer-token authentication with refresh-token rotation.

## Run locally

1. Start the backend first. From `backend/`, configure `.env`, then run the Docker Compose setup described in `backend/README.md`. The API is exposed at `http://localhost:8001`.
2. In another terminal:

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

3. Open `http://localhost:3000` and sign in with an existing registered, verified Homingo account. The Vite dev server proxies `/api` to `http://localhost:8001`; set `VITE_API_PROXY` in `.env` if your API uses another address.

## Build

```bash
npm run build
```

The production build is written to `dist/`. Set `VITE_API_URL` to the deployed API base URL (including `/api/v1`) before building and add the deployed frontend origin to backend `CORS_ORIGINS`.

## Integrated screens

| Screen | Backend integration |
|---|---|
| Sign in / session restore / sign out | `POST /auth/login`, `GET /auth/me`, `POST /auth/refresh`, `POST /auth/logout` |
| Dashboard | `GET /dashboard` |
| Meetings | `GET /meetings` |
| Create meeting + upload recording | `POST /meetings`, `POST /meetings/{id}/upload-audio` |
| Meeting detail + processing | `GET /meetings/{id}`, `GET /meetings/{id}/status`, `POST /meetings/{id}/process` |
| Tasks + status changes | `GET /tasks`, `PATCH /tasks/{id}/status` |
| Notifications + mark read | `GET /notifications`, `PATCH /notifications/{id}/read` |
| Organisation settings (admin only) | `GET /admin/settings` |

The latest backend folder from `Homingo-main` is retained as the source of truth. Frontend integration is implemented against its actual API prefix, schemas and route contracts. Features not yet represented by a screen remain available through the FastAPI API documentation at `/docs` in development.
