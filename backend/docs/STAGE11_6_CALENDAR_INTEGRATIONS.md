# Stage 11.6 — Google Calendar and Microsoft Outlook Calendar

Stage 11.6 adds administrator-managed calendar OAuth connections and explicit, one-way event synchronisation from MeetFlow into Google Calendar or the connected Microsoft 365/Outlook calendar.

## Behaviour and source of truth

- MeetFlow remains the source of truth. Calendar edits made outside MeetFlow are **not** imported into MeetFlow.
- A manager explicitly creates or refreshes each calendar event with an API request. Sync runs synchronously in the API request; it is not a Celery background job. Changes to a meeting or task in MeetFlow are not pushed until a manager requests another sync.
- Meeting sync creates/updates a timed event and invites directory participants with an email address, including the organiser.
- Task-deadline sync creates/updates an all-day event on the confirmed deadline date and invites the assigned employee when the directory contains an email address.
- Calendar conflicts are checked against the connected account's primary calendar only. Participant calendars are not queried. The first request returns `status: CONFLICT` and busy time windows without creating/updating the event. A manager may review them and retry with `allow_conflicts: true`.
- The external calendar event is cancelled with `DELETE /api/v1/calendar/syncs/{link_id}`. This does not delete the MeetFlow meeting/task.
- Only one primary calendar is targeted per connection in this version. Additional shared/secondary calendar selection and inbound sync are not included.

## OAuth setup

The calendar grant is stored separately from the existing mail OAuth grant. Connecting Calendar does not replace or broaden a Gmail `gmail.send` or Microsoft `Mail.Send` token record.

### Google Calendar

1. In Google Cloud Console, enable the Google Calendar API on the same project used for MeetFlow's Google OAuth app.
2. Add this exact redirect URI to the OAuth client:
   `http://localhost:8001/api/v1/integrations/calendar/google/callback`
3. Use the existing `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and set:
   `GOOGLE_CALENDAR_REDIRECT_URI=http://localhost:8001/api/v1/integrations/calendar/google/callback`
4. MeetFlow requests `openid`, `email`, `profile`, and `https://www.googleapis.com/auth/calendar.events.owned`. The grant is for events on calendars owned by the connected account.

### Microsoft Outlook Calendar

1. In Microsoft Entra, use the existing application registration and add this exact Web redirect URI:
   `http://localhost:8001/api/v1/integrations/calendar/microsoft/callback`
2. Add delegated Microsoft Graph permissions `Calendars.ReadWrite` and `User.Read`; `offline_access`, `openid`, `profile`, and `email` are also requested for refresh tokens and account identity.
3. Set `MICROSOFT_CALENDAR_REDIRECT_URI=http://localhost:8001/api/v1/integrations/calendar/microsoft/callback`. The existing `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` and optional `MICROSOFT_TENANT_ID` are reused.

For a non-local deployment, register the actual HTTPS callback URL and put that same URL in the environment. The Google and Microsoft calendar redirect URI settings are independent of the mail redirect URI settings.

### Token encryption

`TOKEN_ENCRYPTION_KEY` must be set to a valid Fernet key. The calendar access and refresh tokens are encrypted before storage. Generate a key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep the key stable. Changing it makes existing calendar tokens unreadable and requires administrators to reconnect the calendar accounts.

## API endpoints

All paths below are relative to `/api/v1`.

### Administrator connection management

- `GET /admin/calendar-integrations` — list connected calendar accounts; tokens are never returned.
- `POST /admin/calendar-integrations/google/connect` — start Google OAuth and return `authorization_url`.
- `POST /admin/calendar-integrations/microsoft/connect` — start Microsoft OAuth and return `authorization_url`.
- `DELETE /admin/calendar-integrations/{connection_id}` — disconnect the account and clear stored tokens. Existing sync history is retained.

Open the returned `authorization_url` in a browser signed in to the desired calendar account. The provider returns to `/integrations/calendar/{provider}/callback`.

### Manager sync operations

Meeting event:

```http
POST /api/v1/calendar/meetings/{meeting_id}/sync
Content-Type: application/json

{
  "connection_id": "<calendar-connection-uuid>",
  "allow_conflicts": false
}
```

Task deadline (all-day event):

```http
POST /api/v1/calendar/tasks/{task_id}/deadline-sync
Content-Type: application/json

{
  "connection_id": "<calendar-connection-uuid>"
}
```

List sync state:

- `GET /calendar/meetings/{meeting_id}/syncs`
- `GET /calendar/tasks/{task_id}/syncs`

Cancel an external event while preserving the MeetFlow source record:

- `DELETE /calendar/syncs/{link_id}`

Managers can sync only meetings/tasks they are authorised to manage. Administrators can manage all. Employees cannot initiate calendar syncs or manage calendar connections.

## Idempotency and conflict controls

- One event link is stored per calendar connection and MeetFlow source record.
- Google event IDs are deterministic per connection/source. Microsoft event creation uses a deterministic `transactionId`.
- Re-sync updates the previously linked event instead of creating a second event. If the linked external event was deleted, the provider-specific create path is used again.
- A database row lock serialises syncs for a given calendar connection.
- Conflict detection fails closed if the provider cannot return availability or pagination exceeds the safety cap; the event is not written when conflict checking is incomplete. The check is limited to the connected account calendar, not every invitee calendar.
- Every create/update/cancel/conflict action is recorded in the audit log. The link row retains the last source snapshot, external ID/URL, etag, status and last error.
- Provider-side invitations are sent to the attendees included in the event payload.

## Migration

Revision: `calendarintegrations20261202` (parent `taskexports20261202`). The migration creates `calendar_connections` and `calendar_event_links`. No existing meeting, task or mail OAuth rows are altered.
