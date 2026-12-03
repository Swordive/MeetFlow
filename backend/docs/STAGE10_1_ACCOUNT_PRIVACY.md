# Stage 10.1: Account data export and deletion

## Endpoints

### Export

`GET /api/v1/auth/account/export` returns a JSON export for the authenticated account. It includes:

- account profile fields (never the password hash or tokens);
- the linked employee-directory record, if present;
- meetings and tasks directly created by the account; and
- audit history attributed to the account.

The response explicitly states its scope. It does not package original audio files or attempt to export every organisation record in which the employee appears.

### Delete

`DELETE /api/v1/auth/account` accepts:

```json
{"confirmation": "DELETE MY ACCOUNT"}
```

The request requires a valid access token and a login within the preceding 10 minutes. After re-authentication, the endpoint:

- replaces the login email with a unique, non-routable `deleted+<uuid>@deleted.invalid` address;
- replaces the password hash with a random unusable credential;
- disables the account, clears verification and last-login state, detaches its employee link, and sets `deleted_at`;
- deletes refresh tokens, live-session rows and personal notifications; and
- writes a privacy deletion audit event.

## Retention policy: option B

This is account anonymisation, not organisation-wide erasure. Meetings, recordings, transcripts, tasks, task history, the employee directory record and organisation-level integrations are preserved. Existing historical references to the account UUID continue to point to the anonymised account row, so audit/history relationships are not broken. The employee directory record is deliberately not anonymised or deleted because it is an organisation-owned record used for assignments and historical accountability.

A production deployment should still define its organisation-specific retention schedule and legal holds before enabling account deletion for real users. This implementation does not claim to remove a person's identity from meeting audio, transcripts, or the employee directory.


Stage 10.2 integration: account deletion also clears encrypted TOTP secrets, pending enrollment state, recovery-code hashes and the account token version.
