# Stage 6 evaluation refinement patch

This is an evaluation-only patch for an existing Stage 6 backend installation.

## Files included

- `app/evaluation/scoring.py` — explicit assignee aliases, separate action-candidate and automatic-assignment metrics, open-question scoring, raw-denominator micro aggregation, and mismatch details.
- `app/evaluation/data/accuracy_cases.json` — canonical employee names, explicit aliases, confirmed/tentative/no-owner labels, and separately labelled open questions.
- `app/tests/test_evaluation_scoring.py` — regression tests for the revised scoring behaviour and dataset labels.
- `scripts/evaluate_accuracy.py` — reports Gemini as `google_gemini` when using Google's OpenAI-compatible endpoint and documents evaluation caveats.
- `README.md` — documents the revised evaluation semantics.

## Apply

Extract this ZIP into the existing backend project root and allow these files to be overwritten. It does not include `.env`, Docker files, migrations, or database changes.

Then rebuild the API image so the updated `scripts/evaluate_accuracy.py` is copied into the container (the `app/` directory itself is bind-mounted in development):

```cmd
docker compose up --build -d api
```

No migration will be run beyond Alembic's normal no-op check at startup; this patch contains no migrations. Then run:

```cmd
docker compose exec api pytest -q app/tests/test_evaluation_scoring.py
```

Re-run the Gemini accuracy evaluation:

```cmd
docker compose exec api python scripts/evaluate_accuracy.py --output /app/accuracy-report.json
docker compose cp api:/app/accuracy-report.json .\accuracy-report.json
```

No database migration or container rebuild is needed. The evaluation script reads the configured LLM settings each time it runs.

## Scoring semantics

- `task_candidates` counts all labelled action-item candidates, including `CONFIRMED`, `TENTATIVE`, `NO_OWNER`, and `HYPOTHETICAL` candidates.
- `automatic_assignment_eligibility_accuracy` separately checks whether the model classified a candidate as confirmed with a named assignee. Production assignment additionally requires verification, employee matching, confidence thresholds, and conflict checks.
- Assignee aliases are explicit dataset labels. The scorer never treats arbitrary name substrings as identity matches.
- `open_questions` scores `unresolved_issues` independently from decision rows and action-item candidates.
- Verification counts are workflow coverage, not proof of semantic verification accuracy. That requires independently labelled adversarial supported/unsupported cases.
- Lexical text matching remains approximate. Review matched text and low-similarity pairs before making benchmark claims.
