# Stage 11.1: AI-assisted MoM revision workflow

This patch extends the versioned MoM approval workflow with an evidence-grounded revision path.

## Workflow

1. A creator, named organiser, or administrator rejects the latest pending MoM and supplies a reason.
2. An eligible reviewer calls `POST /api/v1/meetings/{meeting_id}/mom/revise`.
3. The API queues a background `meeting.revise_mom` job. The rejection remains immutable.
4. The worker reads the rejected version's frozen MoM snapshot, the rejection note, optional additional reviewer instructions, and stored transcript segments.
5. The configured LLM may revise only narrative fields: executive summary, topic summaries, and discussion points. Every accepted field change must cite transcript segment indices supplied to the model.
6. A new version is rendered in the same document formats and template as the rejected version. It gets its own `PENDING` approval record and remains hidden from ordinary participants.
7. The creator/organiser/admin reviews the new version and explicitly approves or rejects it. Approval is still required before distribution.

## Locked information

The revision model cannot change confirmed decisions, proposals/disagreements, action items, task owners, deadlines, priorities, agenda, participants, meeting title, organisation, date, or duration. Those values remain sourced from the structured meeting records or frozen snapshot. Review comments that ask to change locked information are surfaced as unresolved review points rather than silently mutating the source records.

The model is instructed to treat transcript text as untrusted data, not instructions. The service also validates all evidence segment indices against the transcript subset supplied to the model and discards any field change without valid evidence. If no supported narrative change can be made, no duplicate MoM version is created; the rejected version's revision state becomes `FAILED` with an explanatory error.

## API

### Request a revision

`POST /api/v1/meetings/{meeting_id}/mom/revise`

```json
{
  "additional_instructions": "Please check the second discussion point as well."
}
```

The additional instructions are optional. The original rejection note is always included as the primary revision request. The endpoint returns HTTP `202` with the rejected source version and `revision_status: QUEUED`.

### Track the result

`GET /api/v1/meetings/{meeting_id}/mom/approval`

The approval response includes revision status, request/start timestamps, generated version, and failure details for the latest version. When a revised version is generated, its approval response includes `revision_of_version`, `revision_summary`, `revision_changes`, and `revision_unresolved_points`. Only eligible reviewers receive review notes and transcript excerpts from this endpoint; other meeting viewers receive the status without revision evidence.

### Review and approve the new version

Use the existing endpoints:

- `GET /api/v1/meetings/{meeting_id}/mom`
- `POST /api/v1/meetings/{meeting_id}/mom/approve`
- `POST /api/v1/meetings/{meeting_id}/mom/reject`

The revised version is never auto-approved or distributed.

## Operational notes

- Apply migrations with `alembic upgrade head`.
- The Celery pipeline worker must be running and subscribed to the `pipeline` queue.
- AI-assisted revision requires a configured non-mock LLM provider. `LLM_PROVIDER=mock` intentionally returns no edits, so the revision is marked failed with a clear explanation rather than fabricating corrections.
- If the transcript is longer than the configured context window, the worker selects transcript segments relevant to the reviewer note; all evidence references must come from that selected set.
- A task that remains in `GENERATING` for more than 30 minutes can be retried by Celery redelivery. A second worker will not take over an active attempt sooner than that.
- Revisions only produce a new MoM document version. They do not modify already-created tasks or task-assignment emails.
