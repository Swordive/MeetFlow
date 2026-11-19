# Stage 6 evaluation label and metric fix

This small follow-up patch addresses two issues found in the Gemini 3.1 Flash Lite report.

1. The Hinglish transcript explicitly contains a second commitment: Kabir says he will share the results by tomorrow afternoon. The labelled dataset now includes `Share boot test results` as a separate confirmed task candidate. This is a corrected human label, not a change to model output.
2. Automatic-assignment eligibility now counts unmatched eligible predictions as false positives and unmatched eligible gold labels as false negatives. This prevents a 100% matched-pair score from masking an extra auto-assignable candidate.
3. A regression test asserts that aggregate decision F1 is recomputed from micro counts. For 5 matched, 0 invented and 1 missed decisions, F1 must be 0.9091, not 0.8.

No API routes, database models, migrations, Docker files, environment files, meeting records, or production services are changed.
4. `scripts/rescore_accuracy_report.py` recalculates metrics from a previous report's `raw_results` using the corrected labels, without making any additional Gemini/API calls. The original `generated_at` remains unchanged and a separate `rescored_at` timestamp is added.
