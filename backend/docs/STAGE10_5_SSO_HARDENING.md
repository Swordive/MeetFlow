# Stage 10.5: SSO hardening and security review

This stage hardens Google and Microsoft sign-in and closes session invalidation gaps without changing the normal password/SSO login response for accounts that have not enabled TOTP.

## OAuth sign-in hardening

- Authorization Code flow now uses PKCE with `S256`; the verifier stays in Redis and is submitted only by the server during token exchange.
- OAuth `state` is signed, bound to a browser-only nonce cookie, stored server-side with a ten-minute TTL, and consumed with Redis `GETDEL` before provider-code exchange. A callback state is therefore single-use, including under concurrent callback attempts.
- Google and Microsoft sign-in use separate nonce cookies so concurrent sign-ins in separate tabs do not overwrite each other. Cookies are HttpOnly, SameSite=Lax, scoped to the OAuth route, and Secure in production/HTTPS deployments.
- OAuth callback is rate-limited. Provider token/user-info HTTP clients do not follow redirects.
- Google identity must report a verified email. Microsoft sign-in remains restricted to the configured organisation tenant; shared tenant aliases are rejected.

## Session invalidation

- Password reset increments the account token version as well as revoking refresh tokens. Previously issued access JWTs stop working immediately.
- Disabling TOTP now revokes all refresh-token sessions in addition to incrementing the token version, matching the existing MFA-enrolment behaviour.

## Production checks

When Google or Microsoft sign-in is enabled, the production startup validator requires the corresponding client ID, client secret and absolute HTTPS login callback URI. Microsoft sign-in additionally requires a specific tenant ID rather than `common`, `organizations` or `consumers`. Production JWT signing is restricted to HMAC SHA-2 (`HS256`, `HS384` or `HS512`).

## Compatibility

No database migration is required. Existing users, passwords, OAuth connections, meeting records, recordings, transcripts and tasks are not rewritten. Password-only login and the existing one-time OAuth exchange remain the same API contract. OAuth sign-in attempts already in progress during deployment may need to be restarted once because pending pre-deployment state values do not contain PKCE verifier records.

## Tests

The unit tests cover PKCE URL parameters and production SSO configuration. Database/Redis integration tests cover single-use OAuth state, server-side PKCE verifier use, one-time OAuth exchange, immediate access-token invalidation after password reset, and refresh-session revocation after TOTP disable. Run the full regression suite from `backend/`:

```bash
docker compose -f docker-compose.test.yml run --rm --build tests
```
