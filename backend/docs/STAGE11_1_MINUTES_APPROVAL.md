# Stage 11.1: Minutes approval

Implemented as an API workflow. This repository does not yet include a web front end.

## Behaviour

- Every generated MoM version starts in `PENDING`.
- Approval belongs to the user who created the meeting or the user account linked to the named meeting organiser. The organiser may be an `EMPLOYEE` account; they do not need to be a manager.
- `ADMIN` and `SUPER_ADMIN` users may approve or reject any visible meeting. When an administrator acts without being the creator or organiser, `admin_override` is recorded as `true`.
- A rejection requires a non-empty note. Only a `PENDING` version can be approved or rejected. Approval/rejection is final for that version; a later generated version starts its own review.
- Review actions are written to the append-only audit log. The other eligible reviewer is notified in-app when a version is submitted or reviewed.
- `GET /meetings/{id}/mom` and `GET /meetings/{id}/download` are distribution surfaces. They are available to the creator/organiser/admin while a version is pending or rejected, and to other users who can see the meeting only after the latest version is approved. A blocked request returns HTTP `409`.

This gate applies to the MoM content and generated files. Existing task-assignment emails remain a separate workflow and are not delayed by MoM approval; they are dispatched during task extraction, before the MoM generation stage.

## API

All routes are under `/api/v1` and require authentication.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/meetings/{id}/mom/approval` | Read latest version, status and review metadata without exposing the minutes |
| `POST` | `/meetings/{id}/mom/approve` | Approve latest pending version; optional body `{"note": "Reviewed."}` |
| `POST` | `/meetings/{id}/mom/reject` | Reject latest pending version; body `{"note": "Correct the decision summary."}` is required |
| `GET` | `/meetings/{id}/mom` | Read structured minutes and document metadata, subject to the distribution gate |
| `GET` | `/meetings/{id}/download?format=PDF` | Download the latest version in `PDF`, `DOCX` or `HTML`, subject to the gate |

The `/mom` response now includes an `approval` object with `version`, `status`, `submitted_at`, `reviewed_at`, `reviewer_user_id`, `review_note` and `admin_override`.

## Version integrity

`meeting_mom_approvals` has one row per `(meeting_id, version)`. New pipeline runs save the structured minutes snapshot alongside that row before committing the generated files. The API serves that snapshot after approval, so later task/decision edits do not silently change the structured content that was approved.

Migration `momapproval20261202` backfills existing generated versions as `PENDING`. Those legacy rows do not have a historical structured snapshot because earlier versions did not save one. Their stored PDF/DOCX/HTML file is therefore the canonical review copy; `/mom` returns a `legacy_snapshot_unavailable` marker rather than presenting a reconstructed, potentially different preview.

A rejected version remains rejected. The AI-assisted “revise and resubmit” endpoint creates a new immutable version rather than editing the rejected files in place. The new version receives its own approval row and must be reviewed independently.

## Verification

- Schema-level coverage: `pytest -q app/tests/test_schema.py`
- Database-backed coverage: `pytest -q app/tests/integration/test_mom_approval.py`
- Full suite: `pytest -q`

The integration tests use the same PostgreSQL and Redis test services described in `docs/TESTING.md`.


## AI-assisted revisions

See [STAGE11_1_REVISION_WORKFLOW.md](STAGE11_1_REVISION_WORKFLOW.md) for the reject → evidence-grounded revision → new pending version → reapproval workflow.
