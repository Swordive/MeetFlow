# Stage 10.3: Encrypted audio storage

MeetFlow now encrypts application-managed audio files at rest with authenticated AES-256-GCM encryption, written and read in 1 MiB frames so large recordings are not loaded into memory as one object. A final authenticated footer verifies the complete byte count, frame count and plaintext SHA-256 digest. The logical storage key saved in PostgreSQL does not change; encrypted files are stored as `<logical-key>.enc`.

## Protected media

- Uploaded meeting recordings (`audio/`)
- Separate speaker tracks (`tracks/`)
- Resumable live recordings (`live/`)
- Normalised/processed WAV files (`processed/`)
- Employee voice-enrolment samples (`voice_samples/`)

Non-audio artefacts such as generated minutes, documents, exports and temporary analysis chunks keep their existing storage behaviour. During transcription/diarisation, audio is decrypted into a task-scoped temporary working directory and that directory is removed when the pipeline finishes or fails.

LiveKit's egress process still writes its active per-microphone capture files to the separately mounted `ROOM_RECORDINGS_DIR` volume. These are temporary inputs to the room mixer and are removed after successful ingestion. Protect that volume with host/disk encryption and restrictive filesystem permissions; application-level encryption is applied to the durable mixed recording stored under `STORAGE_PATH/audio/`.

## Configure the key

Create a dedicated key once:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Put the generated 44-character result in `backend/.env`:

```env
AUDIO_ENCRYPTION_KEY=<generated-key>
```

Keep this key backed up separately from the database and audio volume. Do not commit it, share it, or regenerate it during routine deployments. It is separate from `TOKEN_ENCRYPTION_KEY`, so rotating OAuth/TOTP token encryption does not affect stored recordings. Losing the audio key makes encrypted recordings unrecoverable.

Audio encryption is mandatory for the protected media paths. If the key is missing, new media writes fail closed instead of silently writing plaintext.

## Migrate existing recordings

Legacy plaintext media remain readable for compatibility, but should be migrated. Back up `STORAGE_PATH` first, then stop services that can write audio:

```bash
docker compose stop api worker scheduler
```

Run the one-time migration using the existing storage volume and `.env`:

```bash
docker compose run --rm --no-deps api python scripts/encrypt_existing_audio.py
```

The script encrypts files under the five protected prefixes, removes each plaintext original only after its encrypted replacement has been written successfully, and leaves database rows/logical keys unchanged. It is safe to rerun. Then restart:

```bash
docker compose up -d api worker scheduler
```

Do not run the migration concurrently with uploads, live recording, voice enrolment or meeting processing. For Docker deployments, make sure the `api` service mounts the same persistent `STORAGE_PATH` used by the worker before running it.

## Key and storage operations

- Back up the audio key separately and restrict who can read it.
- Back up the encrypted storage volume and database together.
- To move to a new key, decrypt/re-encrypt the media as a controlled maintenance operation; changing the key in `.env` alone makes existing media unreadable.
- The one-time migration changes only existing plaintext files. It does not upload, delete, or alter meeting/task records.

## Tests

The unit tests cover encrypted upload/readback, live append/resume/finalisation, tamper detection, oversized upload cleanup, legacy plaintext migration and non-audio storage compatibility. Run the project regression suite from `backend/`:

```bash
docker compose -f docker-compose.test.yml run --rm --build tests
```
