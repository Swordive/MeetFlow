# Stage 11.2: Daily work digests

## Behaviour

MeetFlow sends one deterministic morning email per active employee-directory record with a non-empty email address. The email is sent using the configured `MAIL_BACKEND` (the same Gmail, Microsoft Graph or development log mailer used elsewhere). A daily digest is not generated with an LLM: every line is assembled from validated database records.

The digest contains:

- **Overdue tasks** assigned to the employee.
- **Tasks due today** and **tasks due in the next seven calendar days**.
- **Other open tasks**, plus tasks marked `NEEDS_CLARIFICATION` in their own section.
- **Meetings scheduled today** where the employee is a participant or organiser.
- **Confirmed, verified decisions from yesterday's completed meetings** where the employee was a participant or organiser. These are included only when the latest generated MoM version for that meeting is approved. Unverified, proposed, unresolved or unapproved material is not included.

Tasks are limited to 25 displayed items per section (the full active-task count is retained in the snapshot); meeting and decision sections are limited to 50 items. An employee with no digest content receives no empty email; the date is recorded as `SKIPPED`.

## Schedule and configuration

Celery Beat checks every 15 minutes. The service uses the single organisation timezone from `organisation_settings` (or `DEFAULT_TIMEZONE` when no organisation row exists) and sends once the configured local hour has been reached. The default is 09:00. If the scheduler is unavailable at 09:00, the next scan later that local day catches up.

Settings in `.env`:

- `DAILY_DIGEST_ENABLED=true`: organisation-wide switch; set `false` to disable delivery.
- `DAILY_DIGEST_SEND_HOUR=9`: local organisation hour, from 0 through 23.
- `DAILY_DIGEST_MAX_ATTEMPTS=3`: maximum delivery attempts for a recipient/date.

The existing worker must consume the `email` queue (the standard `docker-compose.yml` command already does). Watch delivery with `docker compose logs --tail=200 -f worker`.

## Idempotency and failure handling

`daily_digest_logs` has a unique `(employee_id, digest_date)` constraint. The row is claimed before delivery, the exact digest payload is stored before the mailer is called, and retries reuse that same snapshot. `SENT` and `SKIPPED` rows are final for that employee/date. Failed deliveries and stale claims may be retried on subsequent 15-minute scans up to the configured attempt limit. A retry cannot intentionally create a second send after a successful delivery has been recorded.

The log retains recipient, date, status, attempt count, subject, payload snapshot, sent time and last error. Deleting an employee hard-deletes their digest history through the foreign key; ordinary employee deactivation prevents future digests but does not delete past records.

## Data and privacy boundaries

- Only active employee-directory records with an email address are recipients; app login is not required.
- A recipient sees only their own assigned tasks and meetings where they are a participant or organiser.
- Decisions are restricted to confirmed and independently verified (or manually marked `NOT_REQUIRED`) records from yesterday, and only after the latest MoM version is approved.
- The digest is a snapshot, not a source of truth. Task and meeting links point back to MeetFlow for current status.
- No LLM call is made, and the digest job never changes tasks, decisions, meeting records or approval states.

## Verification

Database-backed tests cover personal scoping, overdue/due/upcoming/clarification task sections, today's meetings, approved versus pending MoM decisions, empty-digest suppression, idempotency, failed delivery retry and organisation-local send-hour gating.
