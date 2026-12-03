# Deployment

Production runs from `docker-compose.prod.yml`. It is a standalone file, not an override of the development one, so no development convenience leaks in: no source mounts, no auto-reload, no published database or Redis ports, required secrets, restart on failure, log rotation, health checks.

## Services

| Service | What it does |
| --- | --- |
| `proxy` | Caddy. The only thing with published ports (80, 443). Gets and renews the TLS certificate for `DOMAIN` by itself, sets security headers, allows uploads up to 600 MB and passes the live-recording WebSocket through. |
| `api` | Uvicorn with `API_WORKERS` processes behind the proxy (`--proxy-headers`, so rate limiting and audit logs see the real client address). Healthy only when `/api/v1/health/ready` confirms PostgreSQL and Redis. |
| `migrate` | Runs `alembic upgrade head` once and exits. The API, worker and scheduler wait for it to succeed, so nothing starts on an old schema. |
| `worker`, `scheduler` | Celery on the three required queues (`default,pipeline,email`). Worker processes are recycled every 20 jobs and the worker gets two minutes to finish a running job on restart. The worker's health check pings it through the broker. |
| `db`, `redis` | PostgreSQL 16 and Redis 7 (append-only, password-protected), reachable only inside the compose network. |
| `livekit`, `captions`, `egress` | Meeting rooms, only with `--profile rooms` and `ROOMS_ENABLED=true` (see `ROOMS.md`). |

## First deployment

1. A server with Docker, a DNS name pointing at it, and ports 80 and 443 open.
2. `copy .env.production.example .env` and fill in every value marked REQUIRED. Use letters and digits only in passwords (`openssl rand -hex 24`): they are placed inside connection URLs.
3. Check the settings: `docker compose -f docker-compose.prod.yml run --rm api python scripts/check_production.py`. It lists everything that is still at a development value. The API also refuses to start in production with such a value, with the same list in its log.
4. Start: `docker compose -f docker-compose.prod.yml up -d --build`. On a GPU machine add `-f docker-compose.gpu.yml` (its worker command, one process, replaces the one here). For rooms add `--profile rooms`.
5. Create the first administrator: `docker compose -f docker-compose.prod.yml run --rm api python scripts/create_superuser.py you@company.com`.
6. Check `https://DOMAIN/health` (answers `ok`) and `https://DOMAIN/api/v1/health/ready` (database and Redis `ok`). `docker compose -f docker-compose.prod.yml ps` shows every service as `healthy`.

Interactive API docs (`/docs`) are switched off in production.

## Updating

```
docker compose -f docker-compose.prod.yml up -d --build
```

`migrate` runs first. Never edit a migration that has run anywhere; add a new one. Take a database backup before an update that contains a migration (backups are the next Stage 9 item; until then `docker compose -f docker-compose.prod.yml exec db pg_dump -U meeting meeting_intelligence > backup.sql`).

## Rate limiting

Every HTTP endpoint is limited per minute, counted in Redis, by the signed-in user (a hash of the token) or by client address when anonymous. A second, higher limit per address (`RATE_LIMIT_IP_MULTIPLIER` times the user limit) stops one address getting around the limit with many tokens.

| Kind of request | Setting | Default |
| --- | --- | --- |
| Audio and voice-sample uploads | `RATE_LIMIT_UPLOAD_PER_MINUTE` | 20 |
| Processing, search, downloads, exports, voice rebuild | `RATE_LIMIT_HEAVY_PER_MINUTE` | 30 |
| Everything else | `RATE_LIMIT_DEFAULT_PER_MINUTE` | 300 |
| Login, register, codes, password reset (an extra, stricter limit on top) | `AUTH_RATE_LIMIT_PER_MINUTE` | 10 |

- A refused request answers **429** in the normal error format (`error.code` is `rate_limited`) with `Retry-After`. Every limited response carries `X-RateLimit-Limit`, `X-RateLimit-Remaining` and `X-RateLimit-Reset` (seconds), so a front end can slow down before it is refused.
- Never limited: `/health`, `/api/v1/health/*`, the LiveKit webhook, and the docs.
- If Redis is unreachable the limiter lets requests through and logs an error (at most one a minute); it must not take the API down. The readiness check reports Redis as failing at the same time.
- `RATE_LIMIT_ENABLED=false` turns it off. Production start-up refuses that.
- It counts the request before authentication, so a flood of invalid tokens is limited too.
- The address used is the one the proxy reports. Keep the API unpublished (only `proxy` has ports) or a caller could send a forged `X-Forwarded-For`; if you put another proxy or load balancer in front, set `FORWARDED_ALLOW_IPS` to its address instead of `*`.

## Not done yet (rest of Stage 9)

Retention of old audio and logs, scheduled database backups and restore test, alerts, and the one-command demo with the measured-accuracy report.
