#!/usr/bin/env sh
# One-time: generate the initial schema migration from the models, then COMMIT the result.
# Requires the db container to be running:  docker compose up -d db
set -eu
docker compose run --rm api alembic revision --autogenerate -m "initial schema"
echo "Review migrations/versions/*initial_schema.py, then run: docker compose run --rm api alembic upgrade head"
