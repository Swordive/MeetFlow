# Stage 6 analysis prompt and adversarial verification update

## What changed

- The meeting-analysis prompt now explicitly performs a coverage pass before emitting structured output.
- It preserves a disagreement even when a later decision resolves the topic.
- It distinguishes group proposals (`PROPOSED`) from practical suggestions (`SUGGESTION`).
- It instructs the model to represent ownerless actionable suggestions as `NO_OWNER` action candidates and separately record missing ownership as an open question.
- It reinforces tentative/noncommittal acceptance handling and the meaning of `accepted_by_assignee`.
- The second-pass verifier now states that an exact quote is necessary but not sufficient: it must semantically support every material part of the claim, including scope, owner, deadline, acceptance, decision kind, and unresolved status.

## Adversarial benchmark

`app/evaluation/data/verification_cases.json` contains labelled positive and negative examples for task scope, wrong owner, fabricated deadline, tentative acceptance, decision status, disagreement/consensus, and resolved questions.

Run against the configured real provider:

```cmd
docker compose exec api python scripts/evaluate_verification.py --output /app/verification-report.json
docker compose cp api:/app/verification-report.json .\verification-report.json
```

The report measures verifier precision, recall, specificity, F1, and accuracy. `VERIFIED` is treated as a positive prediction; `NEEDS_REVIEW` is treated as a negative prediction. Inspect every false positive and false negative. This small synthetic suite is a diagnostic test, not a production benchmark.

## Tests

```cmd
docker compose exec api pytest -q app/tests/test_meeting_analysis.py app/tests/test_analysis_verification.py app/tests/test_verification_evaluation.py
```

No database migration is included. Existing meetings and task records are unaffected. Re-running analysis on an existing meeting is not required; use the evaluation scripts or create a fresh test meeting to observe the revised prompts.

## Field-level verification update

The verifier now returns per-field outcomes rather than only one whole-item verdict. Task fields include scope, assignee, assigned_by (when claimed), assignment kind, acceptance, deadline (when claimed), priority (when claimed), evidence relevance and deterministic evidence integrity. Decision and open-question items also receive separate content/kind or question/unresolved-state verdicts.

`ai_verification_details.assignment_ready` is the assignment-critical gate. A verified commitment may still be assignment-ready when an optional metadata field (for example, priority) needs review; unsafe optional values are reset or left unset. A tentative or unaccepted request is never assignment-ready even if its classification is correctly verified. Manager overrides are recorded separately and do not overwrite original AI verdicts.

See `docs/STAGE6_FIELD_LEVEL_VERIFICATION.md` for statuses, persistence, manager override behaviour, migration and test commands.
