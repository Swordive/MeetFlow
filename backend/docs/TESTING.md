# Testing

Two kinds of tests live in `app/tests`.

- **Unit tests** (about 330) need nothing running. They check rules and helpers: deadlines, task states, scoring, templates, routing. `python -m pytest` runs them from the `backend` folder.
- **Integration tests** (`app/tests/integration`) run the real application against a real PostgreSQL and Redis. They are skipped unless `TEST_DATABASE_URL` is set, so the plain command above still works without any services.

## Run everything with Docker (recommended)

```cmd
docker compose -f docker-compose.test.yml run --rm --build tests
docker compose -f docker-compose.test.yml down -v
```

This starts a throwaway PostgreSQL (kept in memory) and Redis, builds the image, runs every test and exits with the result. It never touches your development database. Pass your own pytest arguments after the service name, for example `... run --rm tests python -m pytest -x -k delivery`.

## Run without Docker

With your own PostgreSQL and Redis running:

```
set TEST_DATABASE_URL=postgresql+asyncpg://meeting:meeting@localhost:5432/meeting_test
set TEST_REDIS_URL=redis://localhost:6379/15
python -m pytest
```

Create the empty database first (`CREATE DATABASE meeting_test`). On Linux or macOS use `export` instead of `set`.

**Safety rules the tests enforce.** The database name must end in `_test` and the Redis database must be a non-zero number, otherwise pytest exits at once. The tests drop and rebuild the whole schema at the start of a run and empty every table before each test.

## What the integration tests prove

| File | What it checks |
| --- | --- |
| `test_migrations.py` | The migrations build the schema from an empty database; there is one head; the models and the migrated schema agree (no forgotten migration). |
| `test_full_flow.py` | Upload and consent, then the real pipeline with the mock providers: transcript, speakers named from introductions, decisions, two verified tasks, minutes, assignment e-mails, acknowledge and complete. Also: reprocessing duplicates nothing, consent and do-not-process block processing, and a failed analysis stage is recorded and resumed. |
| `test_delivery.py` | Four workers racing on one task send one e-mail; a provider outage keeps the task pending and the retry sends once; an inactive assignee is flagged and never e-mailed; the recipient is read from the directory. |
| `test_auth_flow.py` | Register, e-mailed code, login; wrong, reused and over-tried codes; resend; password reset signs everyone out; refresh-token rotation and replay refusal; login rate limit. |
| `test_access_control.py` | Anonymous calls give 401, employees cannot use manager or admin functions, a meeting is hidden from people who were not in it, a deactivated user loses access at once. |
| `test_rate_limit.py` | Over the limit gives 429 with `Retry-After` and the request id; the remaining count goes down; health checks are never limited; each user has their own allowance; rotating tokens from one address hits the IP limit; a Redis outage lets requests through. The limiter is off for every other test. |
| `../test_celery_routing.py` (unit) | Every Celery task goes to a queue the worker in `docker-compose.yml` actually reads. |
| `../test_demo_scripts.py` (unit) | The demo's eight expectation checks accept a correct result and catch wrong ones (a guessed Rahul, a wrongly confirmed decision, a missing task); the report is built only from the files given and flags mock runs. |
| `../test_rate_limit_logic.py` (unit) | Which limit applies to which request, how callers are keyed, and the production settings check. |

## How the tests are built

- The API is called in-process with `httpx` against the real FastAPI app, so routing, authorisation, validation and error handling run for real.
- The pipeline is not sent to Celery. The API call that would queue it is recorded (`queued_jobs`), and the test then runs `run_pipeline` or `dispatch_assignment` itself, which is exactly what the worker does with that job. This makes a run deterministic and fast (under a minute for the whole suite).
- Mail goes to an in-memory recorder (`mailer`), never to a log or a provider.
- Whisper, diarization and the LLM are the built-in mocks. The tests therefore prove the plumbing, not AI accuracy; accuracy is measured by the evaluation scripts (see the README).

## Adding a test

Use the `client`, `sessions`, `mailer` and `queued_jobs` fixtures, and the builders in `app/tests/integration/helpers.py` (`make_employee`, `make_user`, `login_headers`, `make_wav`). `test_full_flow.py` has `setup_people`, `create_meeting_with_audio`, `process_meeting` and `run_email_jobs` for the usual set-up. A test that needs a new kind of data should create it through the API where it can, and directly in the database only for the starting state.
