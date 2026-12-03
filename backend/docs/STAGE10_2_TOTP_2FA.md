# Stage 10.2: TOTP two-factor authentication

MeetFlow supports authenticator-app TOTP for password and Google/Microsoft sign-ins. Codes use RFC 6238 (SHA-1, six digits, 30-second period, one adjacent time-step of clock tolerance). A successfully used TOTP time-step cannot be replayed.

## Required configuration

Set `TOKEN_ENCRYPTION_KEY` before enabling TOTP. It must be a persistent Fernet key; generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the key outside source control and back it up securely. Losing or changing it makes enrolled TOTP secrets undecryptable. Do not rotate it without a migration/re-encryption plan.

## API flow

All endpoints are under `/api/v1/auth` and management endpoints require a bearer access token.

1. `GET /2fa/status` reports whether TOTP is enabled and how many recovery codes remain.
2. `POST /2fa/setup` with `{"password":"current-password"}` starts enrollment. The response contains a Base32 secret and an `otpauth://` provisioning URI. Show the URI as a QR code in the client if desired. The pending setup expires after ten minutes.
3. Add the account to an authenticator app, then `POST /2fa/enable` with `{"code":"123456"}`. The response contains ten recovery codes. Display them once and tell the user to save them securely.
4. `POST /2fa/disable` with the current password and a TOTP or unused recovery code disables 2FA.
5. `POST /2fa/recovery-codes/regenerate` with the current password and a TOTP or unused recovery code invalidates all old recovery codes and returns ten new ones.

When TOTP is enabled, a correct password (or completed Google/Microsoft OAuth exchange) returns HTTP `202` with `mfa_required`, `challenge_id` and `expires_in`. Send that challenge ID and a six-digit TOTP or unused recovery code to `POST /login/2fa`. Password login with email approval enabled performs the email-approval step only after TOTP has been accepted. OAuth sign-in requires TOTP but continues to skip the optional email-approval step, matching the existing OAuth behaviour.

Login challenges expire after five minutes and allow five attempts. Recovery codes are single-use; only SHA-256 hashes are stored. TOTP secrets are Fernet-encrypted in PostgreSQL. Enabling or disabling TOTP increments the account token version, invalidating previously issued access tokens; enabling also revokes existing refresh tokens. A new login must complete the required factors before receiving a fresh session.

## Notes

- Existing accounts remain unchanged until an owner explicitly enrolls.
- OAuth-only accounts have a generated unusable password; to enroll using the current API flow, the user must first establish a password through the existing password-reset flow.
- The backend returns a provisioning URI, not a QR image. The frontend can render the QR locally.
- Setup and disable operations require the current password as re-authentication.
