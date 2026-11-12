# Meeting Intelligence: backend

AI-powered meeting-to-task automation. This repository is built in stages; the current state is **Stage 2** (architecture and database, plus authentication, roles, employees, departments and projects).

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
