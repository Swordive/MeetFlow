# Stage 6 scope guard and evidence-semantics fix

This follow-up addresses the latest Gemini field-verification report. It targets the false acceptance where a task claiming to purchase 500 units was marked supported using a transcript that only asked Rahul to contact a supplier and confirm delivery.

## Changes

1. **Deterministic scope guard:** unmentioned numeric quantities and unsupported procurement actions are marked `NEEDS_REVIEW`, even if the LLM says the scope is supported. This prevents the demonstrated purchase-500-units false acceptance from reaching `assignment_ready`. It is intentionally narrow and conservative; it does not replace semantic verification.
2. **Evidence semantics clarified:** the `evidence` field checks whether the supplied segments are relevant context for adjudicating a claim. Relevant evidence can support or contradict the claim. The scope/content/identity fields decide whether the claim is true.
3. **Evidence integrity separated:** `evidence_integrity` now independently checks whether evidence quotes are exact substrings of the cited transcript segments. A genuine contradictory quotation can therefore be integrity-verified while the claim's content remains `NEEDS_REVIEW`.
4. Added regression tests for invented quantities, procurement expansion, and exact-but-contradictory evidence.

## Apply

Extract this ZIP directly into the existing backend directory, preserving paths and allowing overwrites. It contains no `.env`, Compose configuration, or database migration.

Rebuild the API and restart the worker/scheduler so all processes use the updated verifier:

```cmd
docker compose up --build -d api
docker compose up -d --force-recreate worker scheduler
```

## Test

```cmd
docker compose exec api pytest -q app/tests/test_analysis_verification.py app/tests/test_verification_evaluation.py app/tests/test_employee_matching.py app/tests/test_meeting_analysis.py app/tests/test_evaluation_scoring.py
docker compose exec api pytest -q
```

Then rerun the 13-case diagnostic benchmark:

```cmd
docker compose exec api python scripts/evaluate_verification.py --output /app/verification-field-report-v3.json
docker compose cp api:/app/verification-field-report-v3.json .\verification-field-report-v3.json
```

The benchmark is small and synthetic. Inspect false positives/negatives; do not treat its scores as production accuracy.

## Local validation

59 focused tests passed in the local validation environment. The full suite could not be collected there because `asyncpg` was unavailable; run the full suite inside Docker.

## Stage 7: product APIs

Search and questions (`/search`, `/search/ask`), dashboards and analytics (`/dashboard`, `/dashboard/analytics`), a ranked
"needs attention" queue (`/attention`), editable transcript corrections that keep the original, one-click acknowledge links
(`/public/acknowledge`), live meeting status over WebSocket (`/meetings/{id}/events`), a consistent error format with request IDs,
and demo data (`scripts/seed_demo.py`). See `docs/INTEGRATION_GUIDE.md` and `docs/postman/`.
