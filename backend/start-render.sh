#!/bin/sh
# Start command for Render: migrations, background worker with scheduler, then the API.
set -e
export DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#*://}"
alembic upgrade head
celery -A app.workers.celery_app.celery_app worker -B --loglevel=INFO --concurrency=1 -Q default,pipeline,email --schedule=/tmp/beat &
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
