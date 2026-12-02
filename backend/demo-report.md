# MeetFlow: demo and measured accuracy report

Generated 2026-12-02 10:37 UTC. Every figure below was produced by a run; the source and date of each is named next to it.

## 1. Live demo run

A scripted 16-line meeting was processed end to end through the real API, worker and database (openai, model gemini-3.1-flash-lite, 2026-12-02).

- Processing time: **15.2 s**
- Result: **7 decisions, 2 tasks** (1 held for clarification)
- Minutes produced as: DOCX, HTML, PDF

### Checked against what the script says: 8 of 8

| Result | Expectation |
| --- | --- |
| PASS | Rahul Verma is assigned the PCB order |
| PASS | Priya Nair is identified as owner of the OTA crash fix |
| PASS | Packaging samples (nobody took it) is not auto-assigned |
| PASS | The ambiguous 'Rahul' was never guessed (no task for Rahul Mehta) |
| PASS | Matte finish is recorded as a confirmed decision |
| PASS | Battery supplier is NOT a confirmed decision |
| PASS | Shipping date is NOT a confirmed decision (disagreement) |
| PASS | Battery supplier / certification question is not turned into an assigned task |

The meeting was written to contain two clear assignments, one task nobody took, an ambiguous first name (two employees are called Rahul), one confirmed decision, one idea that was explicitly not decided, and one disagreement. These checks are simple text comparisons; a FAIL means look at the item, not that the system is broken.

### Tasks produced

| Task | Status | Owner | Due | Verification |
| --- | --- | --- | --- | --- |
| Fix OTA update crash | NEEDS_CLARIFICATION | Priya Nair | before the end of next week | VERIFIED |
| Send revised PCB order to supplier | ASSIGNED | Rahul Verma | 2026-12-03 | VERIFIED |

## 2. Extraction accuracy on labelled transcripts

3 human-labelled transcripts, gemini-3.1-flash-lite (google_gemini), run 2026-11-18, rescored 2026-11-18 with corrected labels.

| What was extracted | Labelled | Found | Missed | Invented | Precision | Recall | F1 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Task candidates | 6 | 6 | 0 | 0 | 100% | 100% | 100% |
| Decisions | 6 | 5 | 1 | 0 | 100% | 83% | 91% |
| Open questions | 2 | 2 | 0 | 0 | 100% | 100% | 100% |

## 3. Verification: does the second check catch unsupported tasks?

A separate model call checks each candidate against the transcript and may reject it. Tested on 13 adversarial cases (some supported by the transcript, some deliberately not), gemini-3.1-flash-lite, run 2026-11-19.

- Item level: 6 supported items accepted, 7 unsupported items rejected, 0 wrongly accepted, 0 wrongly rejected (accuracy 100%).
- Field level (owner, deadline, scope, evidence and more): 75 checks, 0 wrongly accepted, 0 wrongly rejected (accuracy 100%).

## Read these numbers with care

- The labelled sets are tiny (3 transcripts, 13 verification cases) and synthetic. They show the method works; they are not a production accuracy figure.
- The task score of 100% followed a label correction (one real commitment had been left out of the labels) and a prompt update. The first run scored 80% recall.
- The verification score rose across three runs while a scope check was added in response to a failure in the same set, so it is tuned on its own test set. Held-out cases are needed before quoting it as general accuracy.
- The LLM only proposes. The backend decides: a task is emailed only if verification passes and the owner is matched to the employee directory; anything else is held for a person to resolve.
