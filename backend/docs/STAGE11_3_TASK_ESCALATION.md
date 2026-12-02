# Stage 11.3: Task escalation

## Behaviour

MeetFlow checks active assigned tasks every 15 minutes and escalates two conditions. The job is deterministic: it does not use an LLM and never changes a task, its deadline, assignee or status.

### Unacknowledged tasks

A task still in `ASSIGNED` with no `acknowledged_at` timestamp is escalated after the configured number of hours from the current `TaskAssignment.assigned_at` (default: 24 hours). The assignee receives a reminder; the assignee's direct manager and the employee who assigned the task are also notified when available. If neither manager nor assigner is available, active administrators are used as a fallback.

### Overdue tasks

Overdue age is measured from the organisation-local reminder anchor (default 09:00 on the deadline date), using the organisation timezone. The default follow-up stages are:

- **72 hours overdue:** notify the direct manager and task assigner (deduplicated by e-mail). The existing Stage 5 reminder already sends the assignee and direct manager a first overdue notice at +24 hours; this is a follow-up rather than another initial reminder.
- **168 hours (7 days) overdue:** notify the assignee's management chain (up to four levels) and active `ADMIN`/`SUPER_ADMIN` accounts.

Any still-active task (`ASSIGNED`, `ACKNOWLEDGED`, `IN_PROGRESS`) can be escalated for overdue status. Completed, cancelled, soft-deleted, unassigned and `NEEDS_CLARIFICATION` tasks are excluded. An overdue task with no assigned employee or current assignment history is skipped.

Reassignment starts a new escalation cycle. Editing a deadline starts a new overdue cycle for that assignment. A task becoming acknowledged, completed or cancelled stops the corresponding future stages.

## Delivery and idempotency

Each `(task, assignment/deadline cycle, escalation stage, recipient)` has a unique row in `task_escalation_logs`. The row is claimed before sending. Successful sends are not intentionally repeated; failed deliveries can retry after a 30-minute backoff, up to the organisation's configured total-attempt limit. A claim left pending by a crashed worker can be reclaimed after 30 minutes. E-mail uses the configured `MAIL_BACKEND`; recipients linked to MeetFlow accounts also receive an in-app `TASK_ESCALATED` notification.

The existing `GET /tasks/{task_id}/history` response now includes an `escalations` array containing the stage, recipient name/role, delivery status, attempts and timestamps. It uses the same task visibility rules as task history; raw recipient e-mail addresses and transport errors are not exposed.

## Configuration

Administrators can read/update these fields through `GET/PUT /api/v1/admin/settings`:

- `task_escalation_enabled` (default `true`)
- `unacknowledged_escalation_hours` (default `24`; allowed `1..720`)
- `overdue_escalation_hours` (default `[72, 168]`; unique values from 24 hours to 90 days, sorted by the API)
- `task_escalation_max_attempts` (default `3`; allowed `1..10`)

The task scan runs every 15 minutes on the `email` queue. Worker startup should list `escalation.scan` in its registered tasks. Watch it with `docker compose logs --tail=200 -f worker`.

## Verification

Tests cover time-zone anchoring, unacknowledged thresholds, acknowledgement exclusion, overdue stages, deadline/reassignment cycle keys, manager/admin routing, no escalation of completed tasks, retry backoff, idempotency, in-app notifications and task-history visibility.
