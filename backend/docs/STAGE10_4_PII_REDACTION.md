# Stage 10.4: PII detection and transcript redaction

## Behaviour

MeetFlow applies deterministic redaction to common structured identifiers before transcript text is presented or sent to analysis providers. Each transcript segment now stores:

- `original_text`: immutable raw ASR output.
- `corrected_text`: optional immutable-history correction value.
- `redacted_text`: the effective corrected-or-original text after redaction.
- `pii_findings`: category and character offsets only; never the matched value.
- `redaction_version`: version of the detector used to produce the stored redaction.

The standard transcript API preserves the `original_text`, `corrected_text` and `text` fields for client compatibility, but the values serialised by the API are redacted. It also returns `pii_detected` and `redaction_types`. Raw transcript text remains in the database and must be protected through database access controls and backups.

## Supported detectors

- Email addresses
- Indian mobile numbers and international numbers with a `+` country prefix
- PAN-shaped identifiers
- Aadhaar numbers when preceded by an Aadhaar/Aadhar/UIDAI/UID label
- Luhn-valid payment-card numbers
- Valid IPv4 addresses

The stage is pattern-based, not a general-purpose DLP or named-entity-recognition system. It does not reliably identify personal names, postal addresses, health information, unlabelled government identifiers, or every possible phone-number format. Review the supported patterns before relying on this for regulatory compliance.

## Where redaction is applied

- Uploaded and per-speaker track transcription
- Existing transcript rows, backfilled by migration
- Live captions before they are broadcast
- Transcript API fields and correction history
- Transcript search matching/snippets
- Transcript text supplied to LLM analysis and MoM revision
- Task/decision transcript evidence and new MoM snapshots/documents
- Nested historical MoM snapshots and task/decision response fields at API serialisation time

Correcting a transcript recalculates its redacted representation. The raw source is never overwritten. Redaction metadata is regenerated when a correction is reverted.

## Existing documents

The migration backfills transcript rows; it does not rewrite already-generated PDF, DOCX or HTML files stored under `documents/`. Such files are immutable historical artefacts and may contain identifiers captured before Stage 10.4. For a meeting whose previous minutes contain PII, rerun analysis and minutes generation with `POST /api/v1/meetings/{meeting_id}/process` and `{"from_stage":"ANALYZING","force":true}`. Review and approve the newly generated version before distributing it. Do not re-circulate the old file.

## Migration and tests

The migration adds the redaction columns and backfills existing transcript segments in batches of 500. It does not modify `original_text` or `corrected_text`.

Run the full project suite from `backend/`:

```bash
docker compose -f docker-compose.test.yml run --rm --build tests
```

Unit tests cover each detector, checksums, overlap handling, non-PII dates/numbers and recursive sanitisation. The integration test confirms API responses are redacted while the database source remains unchanged.
