# Stage 6: Field-level verification

## Goal

The second-pass verifier checks each material field independently. A task is not discarded merely because one detail is unsupported; its field-level diagnostics are persisted so a manager can correct or approve it.

## Verification statuses

- `VERIFIED`: the field is semantically supported by the supplied transcript evidence and has at least one exact, traceable quotation.
- `NEEDS_REVIEW`: the field is unsupported, contradicted, ambiguous, missing a verifier result, or has no exact quotation.
- `NOT_CLAIMED`: the model did not make a claim for this field, so it must not be inferred. Examples include an omitted deadline or the default `NORMAL` priority.

A genuine quotation is necessary for traceability but is not sufficient by itself. The verifier must judge whether the quote actually supports the field. Faithful paraphrases are allowed; verbatim wording is not required for the extracted claim itself. For `assigned_by` and `acceptance`, the verifier also returns `speaker_segment_indices`, which the backend checks against structured segment speaker metadata. Speaker names are metadata, not transcript quotations. For open questions, the question may be a paraphrase; its supporting quote must be the exact utterance that implies the missing information, not the generated question itself.

## Task fields

The verifier separately checks:

- `scope`: title and description / work requested
- `assignee`: named owner or explicit `NO_OWNER`
- `assigned_by`: named assigner, only when claimed; checked against structured speaker metadata for the assignment-instruction segment, not by requiring the person's name to be spoken aloud
- `assignment_kind`: `CONFIRMED`, `TENTATIVE`, `NO_OWNER`, or `HYPOTHETICAL`; judged independently from deadline correctness
- `acceptance`: whether the claimed assignee clearly committed; the acceptance segment's speaker metadata must match the claimed assignee
- `deadline`: only when a deadline is claimed
- `priority`: only when the model claims priority above the default `NORMAL`
- `evidence`: whether the cited segment set is relevant source context for adjudicating the claim. Relevant evidence may support OR contradict a claim; the content/scope/identity fields determine whether the claim itself is true.
- `evidence_integrity`: deterministic local traceability check. It verifies that the dedicated evidence quotations are exact substrings of the supplied transcript segments, independently of whether those quotations support or contradict the claim. Speaker metadata references are checked separately.

A narrow deterministic scope guard also rejects explicit numeric quantities absent from the transcript and procurement actions (`purchase`, `buy`, `order`, etc.) when the transcript only supports a different action such as contacting or confirming with a supplier. These high-confidence conflicts route the task to review; they are not a general lexical similarity test.

A task's `assignment_ready` flag is true only when scope, owner, assignment kind, acceptance, evidence and evidence integrity are supported, any claimed deadline is supported, and the candidate is a named, accepted `CONFIRMED` commitment. A tentative request or ownerless suggestion can be correctly verified as a candidate without being assignment-ready.

Unsupported optional metadata such as priority or assigner attribution is retained in diagnostics but must not contaminate an otherwise valid commitment: unsupported priority is reset to `NORMAL`, and unsupported/absent `assigned_by` is left unset. An unsupported scope, assignee, commitment/acceptance, evidence or claimed deadline blocks automatic assignment and moves the task to manager clarification.

## Decision and open-question fields

Decision rows separately verify `content`, `kind`, `evidence`, and deterministic `evidence_integrity`. Open questions separately verify `question`, `unresolved_status`, `evidence`, and `evidence_integrity`.

## API representation

Task responses expose `ai_verification_details`; decision responses expose `verification_details`. Each contains the overall outcome, `assignment_ready`, per-field statuses, supporting quotes, reasons, and the list of fields requiring review.

A task can therefore have `ai_verification_status: NEEDS_REVIEW` while `ai_verification_details.assignment_ready: true` if only optional metadata failed. The email dispatcher checks `assignment_ready` in addition to task state, confidence band, employee mapping and organisation settings.

## Manager overrides

Managers can edit a flagged task and use the existing resolve / approve endpoints. The original AI field verdicts are preserved. The system records a separate `manager_resolution` object with approver, timestamp, note and resolved fields, plus a history of prior approvals. The safety-net email worker also recovers manager-approved assignments if the original queue job is lost, including when automatic assignment is disabled.

## Database migration

Migration `st6fieldverify20261119` follows `st6verify20261118` and adds:

- `tasks.ai_verification_details` (`JSONB`, non-null, default `{}`)
- `meeting_decisions.verification_details` (`JSONB`, non-null, default `{}`)

Existing tasks and decisions are not re-analysed by this migration. New field-level details are populated when a meeting is analysed after this version is deployed.

## Tests and benchmark

Focused tests:

```cmd
docker compose exec api pytest -q app/tests/test_analysis_verification.py app/tests/test_meeting_analysis.py app/tests/test_verification_evaluation.py app/tests/test_evaluation_scoring.py app/tests/test_employee_matching.py app/tests/test_manager_verification_override.py
```

Adversarial benchmark:

```cmd
docker compose exec api python scripts/evaluate_verification.py --output /app/verification-field-report.json
docker compose cp api:/app/verification-field-report.json .\verification-field-report.json
```

The benchmark reports both item-level and field-level metrics. Its current 13 synthetic cases are diagnostic, not a production accuracy claim. Expand and hold out independent cases before reporting a general verification-accuracy figure.
