import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, downloadFile } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import LiveAudioCapture from "./LiveAudioCapture";
import EmployeePicker from "./EmployeePicker";

const stamp = (v) => v ? new Date(v).toLocaleString("en-IN") : "—";
const toLocalInput = (v) => { if (!v) return ""; const d = new Date(v); const p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`; };
export default function MeetingActions({ meeting, onRefresh }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const id = meeting.id;
  const canManage = user?.role !== "EMPLOYEE";
  const isAdmin = ["ADMIN", "SUPER_ADMIN"].includes(user?.role);
  const [employees, setEmployees] = useState([]);
  const [selected, setSelected] = useState(meeting.participants?.map((p) => p.employee_id).filter(Boolean) || []);
  const [guests, setGuests] = useState(meeting.participants?.filter((p) => !p.employee_id).map((p) => p.display_name).filter(Boolean).join(", ") || "");
  const [tracks, setTracks] = useState([]);
  const [trackFiles, setTrackFiles] = useState([]);
  const [trackNames, setTrackNames] = useState("");
  const [trackOffsets, setTrackOffsets] = useState("");
  const [reason, setReason] = useState(meeting.do_not_process_reason || "");
  const [deleteAudio, setDeleteAudio] = useState(false);
  const [calendarConnections, setCalendarConnections] = useState([]);
  const [calendarLinks, setCalendarLinks] = useState([]);
  const [calendarId, setCalendarId] = useState("");
  const [manualCalendarId, setManualCalendarId] = useState("");
  const [conflict, setConflict] = useState(null);
  const [when, setWhen] = useState(toLocalInput(meeting.scheduled_start));
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    if (canManage) {
      api("/employees", { params: { page: 1, page_size: 200, status: "ACTIVE" } }).then((p) => setEmployees(p.items || [])).catch(() => {});
      api(`/meetings/${id}/tracks`).then(setTracks).catch(() => {});
      api(`/calendar/meetings/${id}/syncs`).then(setCalendarLinks).catch(() => {});
    }
    if (isAdmin) api("/admin/calendar-integrations").then((rows) => { const active = rows.filter((x) => x.is_active); setCalendarConnections(active); if (active[0]) setCalendarId(active[0].id); }).catch(() => {});
  }, [id, canManage, isAdmin]);

  async function run(key, fn, done) {
    setBusy(key); setError(""); setMessage("");
    try { const out = await fn(); setMessage(done || "Saved."); await onRefresh?.(); if (canManage) { api(`/meetings/${id}/tracks`).then(setTracks).catch(() => {}); api(`/calendar/meetings/${id}/syncs`).then(setCalendarLinks).catch(() => {}); } return out; }
    catch (e) { setError(e.message); return null; }
    finally { setBusy(""); }
  }

  async function saveParticipants(e) {
    e.preventDefault();
    await run("participants", () => api(`/meetings/${id}/participants`, { method: "PUT", body: { employee_ids: selected, guest_names: guests.split(",").map((x) => x.trim()).filter(Boolean) } }), "Participants updated.");
  }
  async function savePrivacy() {
    const enabled = !meeting.do_not_process;
    if (enabled && deleteAudio && !window.confirm("This permanently deletes the stored audio recording. Continue?")) return;
    await run("privacy", () => api(`/meetings/${id}/do-not-process`, { method: "PUT", body: { do_not_process: enabled, reason: reason || null, delete_audio: enabled && deleteAudio } }), enabled ? "Privacy restriction enabled." : "Privacy restriction disabled.");
    setDeleteAudio(false);
  }
  async function uploadTracks(e) {
    e.preventDefault(); if (!trackFiles.length) return;
    const fd = new FormData(); trackFiles.forEach((f) => fd.append("files", f));
    if (trackNames.trim()) fd.append("speaker_names", JSON.stringify(trackNames.split(/\r?\n|,/).map((x) => x.trim() || null)));
    if (trackOffsets.trim()) fd.append("offsets", JSON.stringify(trackOffsets.split(/\r?\n|,/).map((x) => Number(x.trim()) || 0)));
    const out = await run("tracks", () => api(`/meetings/${id}/upload-tracks`, { method: "POST", body: fd }), "Audio tracks uploaded.");
    if (out) { setTrackFiles([]); setTrackNames(""); setTrackOffsets(""); }
  }
  async function updateTrack(track, patch) {
    await run(`track-${track.id}`, () => api(`/meetings/${id}/tracks/${track.id}`, { method: "PATCH", body: patch }), "Track mapping updated.");
  }
  async function deleteTrack(track) {
    if (!window.confirm(`Delete track ${track.original_filename}?`)) return;
    await run(`track-delete-${track.id}`, () => api(`/meetings/${id}/tracks/${track.id}`, { method: "DELETE" }), "Track deleted.");
  }
  async function confirmRecordingConsent() {
    const accepted = window.confirm("Confirm that every participant has been informed about the recording and has agreed to it. Only continue when that is true.");
    if (!accepted) return;
    await run("consent", () => api(`/meetings/${id}/consent`, { method: "POST" }), "Recording consent confirmed.");
  }

  async function syncCalendar(allowConflicts = false) {
    const connectionId = calendarId || manualCalendarId;
    if (!connectionId) { setError("Choose or enter a calendar connection ID first."); return; }
    const out = await run("calendar", () => api(`/calendar/meetings/${id}/sync`, { method: "POST", body: { connection_id: connectionId, allow_conflicts: allowConflicts } }), "Calendar sync completed.");
    if (out?.status === "CONFLICT") setConflict(out); else setConflict(null);
  }
  async function reschedule(e) {
    e.preventDefault();
    if (!when) { setError("Choose a new date and time."); return; }
    await run("reschedule", () => api(`/meetings/${id}/schedule`, { method: "PATCH", body: { scheduled_start: new Date(when).toISOString() } }), "Meeting rescheduled. Invited employees have been notified.");
  }
  async function deleteMeeting() {
    if (!window.confirm("Delete this meeting and its related meeting data? This action cannot be undone.")) return;
    setBusy("delete"); setError("");
    try { await api(`/meetings/${id}`, { method: "DELETE" }); navigate("/meetings"); }
    catch (e) { setError(e.message); setBusy(""); }
  }

  return <section className="meeting-actions">
    {error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-note">{message}</p>}
    <section className="manage-panel consent-panel"><div><span className="label">Recording consent</span><p className="muted">{meeting.recording_consent_confirmed ? `Consent confirmed${meeting.recording_consent_at ? ` · ${stamp(meeting.recording_consent_at)}` : ""}.` : "Recording and processing require confirmation that all participants have been informed and agreed."}</p></div>{canManage && !meeting.recording_consent_confirmed && <button className="small-action" disabled={!!busy} onClick={confirmRecordingConsent}>Confirm participant consent</button>}</section>
    <div className="action-row"><button className="small-action" onClick={() => downloadFile(`/meetings/${id}/calendar.ics`, "meeting.ics").catch((e) => setError(e.message))}>Download calendar invite (.ics)</button>{canManage && <button className="small-action danger-action" onClick={deleteMeeting} disabled={!!busy}>Delete meeting</button>}</div>
    {canManage && <section className="manage-panel"><span className="label">Reschedule</span><form className="inline-form" onSubmit={reschedule}><label className="field"><span className="label">New date and time</span><input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} /></label><button className="small-action" disabled={busy === "reschedule"}>Reschedule meeting</button></form><p className="muted">Invited employees with an account get a notification with the new time. If you synced this meeting to an external calendar, sync it again afterwards.</p></section>}
    {canManage && <div className="two-panels">
      <section className="manage-panel"><span className="label">Participants</span><form className="inline-form" onSubmit={saveParticipants}><EmployeePicker employees={employees} value={selected} onChange={setSelected} hint="Select the people who should be included in this meeting." /><label className="field"><span className="label">Guest names (comma-separated)</span><input value={guests} onChange={(e) => setGuests(e.target.value)} placeholder="External attendees"/></label><button className="small-action" disabled={busy === "participants"}>Save participants</button></form><p className="muted">Current participants: {meeting.participants?.length || 0}. Participant changes affect future visibility and meeting invites.</p></section>
      <section className="manage-panel"><span className="label">Privacy control</span><p className="muted">When enabled, MeetFlow refuses uploads, live recording and processing for this meeting. Existing audio can optionally be deleted.</p><label className="field"><span className="label">Reason</span><input maxLength="500" value={reason} onChange={(e) => setReason(e.target.value)}/></label>{!meeting.do_not_process && <label className="check-field"><input type="checkbox" checked={deleteAudio} onChange={(e) => setDeleteAudio(e.target.checked)}/> Permanently delete stored recording too</label>}<button className={`small-action ${meeting.do_not_process ? "" : "danger-action"}`} onClick={savePrivacy} disabled={busy === "privacy"}>{meeting.do_not_process ? "Allow processing again" : "Enable do-not-process"}</button><p className="muted">Current state: {meeting.do_not_process ? "Restricted" : "Processing allowed"}</p></section>
    </div>}

    {canManage && <LiveAudioCapture meeting={meeting} onRefresh={onRefresh} />}

    {canManage && <section className="manage-panel"><span className="label">Separate audio tracks</span><p className="muted">Upload one recording per person. Use one speaker name and offset per file in the same order. Ambiguous or unmatched tracks must be mapped before processing.</p><form className="inline-form" onSubmit={uploadTracks}><label className="field"><span className="label">Audio files</span><input type="file" multiple accept="audio/*,.m4a,.webm" onChange={(e) => setTrackFiles(Array.from(e.target.files || []))}/></label><label className="field"><span className="label">Speaker names (one per line or comma-separated, optional)</span><textarea rows="2" value={trackNames} onChange={(e) => setTrackNames(e.target.value)} placeholder="Name for file 1\nName for file 2"/></label><label className="field"><span className="label">Start offsets in seconds (optional)</span><input value={trackOffsets} onChange={(e) => setTrackOffsets(e.target.value)} placeholder="0, 12.5"/></label><button className="small-action" disabled={busy === "tracks" || trackFiles.length === 0}>Upload tracks</button></form>
      <div className="rows">{tracks.map((t) => <div className="data-row track-row" key={t.id}><div><strong>{t.original_filename}</strong><small>{t.match_status} · {t.duration_seconds ? `${Math.round(t.duration_seconds)} sec` : "Duration unavailable"} · Offset {t.offset_seconds}s</small></div><div className="track-map"><select value={t.employee_id || ""} onChange={(e) => updateTrack(t, { employee_id: e.target.value || null })}><option value="">Unmatched speaker</option>{employees.map((e) => <option value={e.id} key={e.id}>{e.full_name}</option>)}</select><button className="text-button danger-link" onClick={() => deleteTrack(t)}>Remove</button></div></div>)}{tracks.length === 0 && <p className="muted">No separate tracks uploaded.</p>}</div>
    </section>}

    {canManage && <section className="manage-panel"><span className="label">Calendar sync</span><p className="muted">Publishes this meeting as a timed event and invites participants with directory email addresses. External calendar changes are not imported.</p>{isAdmin && calendarConnections.length > 0 ? <label className="field"><span className="label">Calendar account</span><select value={calendarId} onChange={(e) => setCalendarId(e.target.value)}>{calendarConnections.map((c) => <option key={c.id} value={c.id}>{c.provider} · {c.account_email}</option>)}</select></label> : <label className="field"><span className="label">Calendar connection ID (provided by your administrator)</span><input value={manualCalendarId} onChange={(e) => setManualCalendarId(e.target.value)} placeholder="Calendar connection UUID"/></label>}<div className="action-row"><button className="small-action" onClick={() => syncCalendar(false)} disabled={!!busy || (!calendarId && !manualCalendarId)}>Sync meeting</button></div>{conflict && <div className="conflict-panel"><p className="form-error">Calendar conflict found. Review the busy windows before overriding.</p>{conflict.conflicts?.map((c, i) => <small key={i}>{stamp(c.start)} – {stamp(c.end)}</small>)}<button className="small-action" onClick={() => syncCalendar(true)}>Allow conflicts and sync</button></div>}<div className="rows">{calendarLinks.map((link) => <div className="data-row" key={link.id}><div><strong>{link.provider} · {link.account_email}</strong><small>{link.status} · last synced {stamp(link.last_synced_at)}</small>{link.external_url && <a href={link.external_url} target="_blank" rel="noreferrer">Open calendar event ↗</a>}{link.last_error && <p className="form-error">{link.last_error}</p>}</div><button className="small-action danger-action" onClick={() => run(`calendar-cancel-${link.id}`, () => api(`/calendar/syncs/${link.id}`, { method: "DELETE" }), "External calendar event cancelled.")} disabled={!!busy}>Cancel event</button></div>)}{calendarLinks.length === 0 && <p className="muted">No calendar event has been linked.</p>}</div></section>}  </section>;
}
