import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { API_BASE, api, tokens } from "../api/client";
import { formatDate, meetingStatus } from "../api/format";
import { useAuth } from "../context/AuthContext";
import RoundButton from "../components/ui/RoundButton";
import MeetingTabs from "../components/meeting/MeetingTabs";
import MeetingActions from "../components/meeting/MeetingActions";
import EmployeePicker from "../components/meeting/EmployeePicker";

export function Meetings() {
  const { user } = useAuth();
  const canCreate = user?.role !== "EMPLOYEE";
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projects, setProjects] = useState([]);
  const [quickStart, setQuickStart] = useState(false);
  const [instantTitle, setInstantTitle] = useState("");
  const [instantProject, setInstantProject] = useState("");
  const [instantParticipants, setInstantParticipants] = useState([]);
  const [instantGuests, setInstantGuests] = useState("");
  const [instantConsent, setInstantConsent] = useState(false);
  const [instantPrivate, setInstantPrivate] = useState(false);
  const [instantBusy, setInstantBusy] = useState(false);
  const [processingMeetingId, setProcessingMeetingId] = useState("");
  const nav = useNavigate();
  const load = useCallback(async () => {
    try { setPage(await api("/meetings", { params: { page: 1, page_size: 100, q: q || undefined, status: status || undefined, project_id: projectId || undefined } })); setError(""); }
    catch (e) { setError(e.message); }
  }, [q, status, projectId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!canCreate) return;
    Promise.all([
      api("/projects", { params: { page: 1, page_size: 200 } }).then((p) => setProjects(p.items || [])),
      api("/employees", { params: { page: 1, page_size: 200, status: "ACTIVE" } }).then((p) => setInstantParticipants(p.items || [])),
    ]).catch(() => {});
  }, [canCreate]);

  async function startProcessingFromList(meeting) {
    setProcessingMeetingId(meeting.id);
    setError("");
    try {
      await api(`/meetings/${meeting.id}/process`, { method: "POST", body: {} });
      nav(`/meetings/${meeting.id}`);
    } catch (err) {
      setError(err.message);
      await load();
    } finally {
      setProcessingMeetingId("");
    }
  }

  async function startInstant(e) {
    e.preventDefault(); setInstantBusy(true); setError("");
    try {
      const result = await api("/meetings/instant", { method: "POST", body: {
        title: instantTitle || "Instant meeting", participant_employee_ids: instantParticipants.filter((p) => p.selected).map((p) => p.id),
        guest_names: instantGuests.split(",").map((x) => x.trim()).filter(Boolean), project_id: instantProject || null,
        accept_recording_notice: instantPrivate ? false : instantConsent, do_not_process: instantPrivate,
      } });
      nav(`/meetings/${result.meeting_id}/room`, { state: { instantJoin: result.join } });
    } catch (e) { setError(e.message); }
    finally { setInstantBusy(false); }
  }

  return <div className="page"><header className="page-head page-head--row"><div className="page-heading"><span className="label">MEETING WORKSPACE</span><h1 className="display title">Meetings.</h1><p className="muted">Recordings, live rooms, minutes, decisions and attendance.</p></div>{canCreate && <div className="live__buttons"><button className="small-action" onClick={() => setQuickStart((v) => !v)}>Start instant room</button><RoundButton to="/meetings/new">New meeting</RoundButton></div>}</header>
    {quickStart && <form className="form-panel management-form" onSubmit={startInstant}>
      <span className="label">Instant meeting</span>
      <label className="field"><span className="label">Meeting title</span><input maxLength="300" value={instantTitle} onChange={(e) => setInstantTitle(e.target.value)} placeholder="Instant meeting" /></label>
      <label className="field"><span className="label">Project</span><select value={instantProject} onChange={(e) => setInstantProject(e.target.value)}><option value="">No project</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <EmployeePicker
        employees={instantParticipants}
        value={instantParticipants.filter((p) => p.selected).map((p) => p.id)}
        onChange={(ids) => setInstantParticipants((all) => all.map((p) => ({ ...p, selected: ids.includes(String(p.id)) })))}
        hint="Choose the employees who should be invited to the room."
      />
      <label className="field"><span className="label">Guest names (comma-separated)</span><input value={instantGuests} onChange={(e) => setInstantGuests(e.target.value)} placeholder="External attendees" /></label>
      <div className="privacy-option"><label className="check-field"><input type="checkbox" checked={instantPrivate} onChange={(e) => { setInstantPrivate(e.target.checked); if (e.target.checked) setInstantConsent(false); }} /> Do not process this meeting</label>{!instantPrivate && <label className="check-field"><input type="checkbox" checked={instantConsent} onChange={(e) => setInstantConsent(e.target.checked)} /> I accept the meeting recording notice and confirm participants have been informed</label>}<p className="muted">The room opens immediately. The meeting is recorded unless “Do not process” is selected.</p></div>
      <div className="action-row"><button className="small-action" disabled={instantBusy || (!instantPrivate && !instantConsent)}>{instantBusy ? "Starting…" : "Create and join room"}</button><button type="button" className="text-button" onClick={() => setQuickStart(false)}>Cancel</button></div>
    </form>}
    <div className="task-filters"><input placeholder="Search meetings" value={q} onChange={(e) => setQ(e.target.value)}/><select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All processing states</option>{["UPLOADED", "QUEUED", "TRANSCRIBING", "DIARIZING", "ANALYZING", "GENERATING_MOM", "EXTRACTING_TASKS", "COMPLETED", "FAILED"].map((s) => <option key={s}>{s}</option>)}</select><select value={projectId} onChange={(e) => setProjectId(e.target.value)}><option value="">All projects</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></div>
    {error && <p className="form-error">{error}</p>}
    <div className="rows">
      {page?.items?.map((m) => {
        const s = m.status === "UPLOADED" && !m.has_audio
          ? { label: "Awaiting recording", kind: "" }
          : m.status === "UPLOADED" && m.has_audio && !m.recording_consent_confirmed
            ? { label: "Consent required", kind: "" }
            : m.status === "UPLOADED" && m.has_audio && m.do_not_process
              ? { label: "Processing restricted", kind: "failed" }
              : meetingStatus(m.status);
        const canStart = canCreate && m.status === "UPLOADED" && m.has_audio && m.recording_consent_confirmed && !m.do_not_process;
        return (
          <div className="hairline-row meeting-list-row" key={m.id}>
            <Link className="meeting-list-link" to={`/meetings/${m.id}`}>
              <span>
                <strong>{m.title}</strong>
                <small>{formatDate(m.scheduled_start || m.created_at)} · {m.source}{m.do_not_process ? " · DO NOT PROCESS" : ""}</small>
                {m.status === "UPLOADED" && m.has_audio && !m.do_not_process && m.recording_consent_confirmed && <small className="meeting-list-next-step">Recording saved · AI processing has not started</small>}
                {m.status === "UPLOADED" && m.has_audio && !m.recording_consent_confirmed && <small className="meeting-list-next-step">Recording saved · Confirm participant consent in meeting details before processing</small>}
                {m.status === "UPLOADED" && m.do_not_process && <small className="meeting-failure-summary">Processing is disabled by this meeting's privacy setting.</small>}
                {m.status === "FAILED" && m.failure_reason && <small className="meeting-failure-summary">{m.failure_reason}</small>}
              </span>
            </Link>
            <div className="meeting-list-side">
              <span className={`status ${s.kind}`}>{s.label}</span>
              {canStart && (
                <button
                  type="button"
                  className="small-action"
                  disabled={processingMeetingId === m.id}
                  onClick={() => startProcessingFromList(m)}
                >
                  {processingMeetingId === m.id ? "Starting…" : "Start processing"}
                </button>
              )}
            </div>
          </div>
        );
      })}
      {page && page.items.length === 0 && <p className="empty">No meetings found.</p>}
    </div>
    {page && <p className="muted">{page.total} meetings found.</p>}
  </div>;
}

export function NewMeeting() {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [scheduled, setScheduled] = useState("");
  const [projectId, setProjectId] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [participants, setParticipants] = useState([]);
  const [guests, setGuests] = useState("");
  const [consent, setConsent] = useState(false);
  const [doNotProcess, setDoNotProcess] = useState(false);
  const [privacyReason, setPrivacyReason] = useState("");
  const [file, setFile] = useState(null);
  const [projects, setProjects] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const nav = useNavigate();

  useEffect(() => {
    Promise.all([
      api("/employees", { params: { page: 1, page_size: 200, status: "ACTIVE" } }).then((p) => setEmployees(p.items || [])),
      api("/projects", { params: { page: 1, page_size: 200 } }).then((p) => setProjects(p.items || [])),
      api("/departments", { params: { page: 1, page_size: 200 } }).then((p) => setDepartments(p.items || [])),
    ]).catch(() => {});
  }, []);

  async function submit(e) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const m = await api("/meetings", { method: "POST", body: {
        title, description: description || null, scheduled_start: scheduled ? new Date(scheduled).toISOString() : null,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata", project_id: projectId || null,
        department_id: departmentId || null, participant_employee_ids: participants,
        guest_names: guests.split(",").map((x) => x.trim()).filter(Boolean), recording_consent_confirmed: doNotProcess ? false : consent,
        do_not_process: doNotProcess, do_not_process_reason: doNotProcess ? privacyReason || null : null,
      } });
      if (file && !doNotProcess) { const fd = new FormData(); fd.append("file", file); await api(`/meetings/${m.id}/upload-audio`, { method: "POST", body: fd }); }
      nav(`/meetings/${m.id}`);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return <div className="page"><Link className="detail-back-link" to="/meetings">All meetings</Link><header className="page-head"><span className="label">MEETING SETUP</span><h1 className="display title">New meeting.</h1><p className="muted">Create the meeting record, set participants and privacy, then upload a recording or start a live room.</p></header>
    <form className="form-panel" onSubmit={submit}>
      <label className="field"><span className="label">Meeting title</span><input required maxLength="300" value={title} onChange={(e) => setTitle(e.target.value)}/></label>
      <label className="field"><span className="label">Description (optional)</span><textarea rows="3" value={description} onChange={(e) => setDescription(e.target.value)}/></label>
      <div className="form-grid"><label className="field"><span className="label">Scheduled start</span><input type="datetime-local" value={scheduled} onChange={(e) => setScheduled(e.target.value)}/></label><label className="field"><span className="label">Project</span><select value={projectId} onChange={(e) => setProjectId(e.target.value)}><option value="">No project</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label></div>
      <label className="field"><span className="label">Department</span><select value={departmentId} onChange={(e) => setDepartmentId(e.target.value)}><option value="">No department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <EmployeePicker
        employees={employees}
        value={participants}
        onChange={setParticipants}
        hint="Choose the employees who should be included. You can select more than one person."
      />
      <label className="field"><span className="label">Guest names (comma-separated)</span><input value={guests} onChange={(e) => setGuests(e.target.value)} placeholder="External attendees"/></label>
      <label className="field"><span className="label">Recording (MP3, WAV, M4A, MP4, OGG, FLAC, WEBM or AAC)</span><input type="file" accept="audio/*,video/mp4,.m4a,.webm" onChange={(e) => setFile(e.target.files?.[0] || null)}/></label>
      {!doNotProcess && <label className="check-field"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)}/> All participants have been informed and have consented to recording.</label>}
      <div className="privacy-option"><label className="check-field"><input type="checkbox" checked={doNotProcess} onChange={(e) => { setDoNotProcess(e.target.checked); if (e.target.checked) { setConsent(false); setFile(null); } }}/> Do not process this meeting</label><p className="muted">No recording upload, live recording or AI processing is allowed while this privacy switch is on.</p>{doNotProcess && <label className="field"><span className="label">Reason (optional)</span><input maxLength="500" value={privacyReason} onChange={(e) => setPrivacyReason(e.target.value)}/></label>}</div>
      {error && <p className="form-error">{error}</p>}<button className="round-btn" disabled={busy || (!doNotProcess && !!file && !consent) || (!doNotProcess && !file && !consent)}>{busy ? "Creating…" : "Create meeting"}</button>
    </form>
  </div>;
}

export function MeetingDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const [meeting, setMeeting] = useState(null);
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const canManage = user?.role !== "EMPLOYEE";
  const load = useCallback(async () => {
    const [meetingResult, statusResult] = await Promise.allSettled([
      api(`/meetings/${id}`),
      api(`/meetings/${id}/status`),
    ]);

    if (meetingResult.status === "rejected") {
      setError(meetingResult.reason?.message || "Unable to load this meeting.");
      setMeeting(null);
      return;
    }

    setMeeting(meetingResult.value);
    if (statusResult.status === "fulfilled") {
      setStatus(statusResult.value);
      setError("");
    } else {
      setStatus(null);
      setError("Meeting details loaded, but live processing status is temporarily unavailable.");
    }
  }, [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    let socket;
    let alive = true;
    try {
      const url = new URL(API_BASE, window.location.origin);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      url.pathname = `${url.pathname.replace(/\/+$/, "")}/meetings/${id}/events`;
      url.search = "";
      socket = new WebSocket(url.toString());
      socket.onopen = () => {
        const accessToken = tokens.get()?.access_token;
        if (!accessToken) { socket.close(); return; }
        socket.send(JSON.stringify({ type: "auth", token: accessToken }));
      };
      socket.onmessage = (event) => {
        if (!alive) return;
        try {
          const update = JSON.parse(event.data);
          if (update.type === "snapshot") setStatus(update);
          else if (["meeting.status", "meeting.completed", "meeting.failed"].includes(update.type)) {
            setStatus((current) => ({ ...(current || {}), ...update }));
            if (["meeting.completed", "meeting.failed"].includes(update.type)) load();
          }
        } catch { /* Ignore malformed event frames and retain the polling fallback. */ }
      };
    } catch { /* Some deployments may not expose WebSockets; polling remains available. */ }
    const poll = window.setInterval(load, 5000);
    return () => {
      alive = false;
      window.clearInterval(poll);
      try { socket?.close(); } catch { /* socket already closed */ }
    };
  }, [id, load]);
  async function process() {
    setBusy(true); setError("");
    try { await api(`/meetings/${id}/process`, { method: "POST", body: {} }); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  const active = ["QUEUED", "TRANSCRIBING", "DIARIZING", "ANALYZING", "GENERATING_MOM", "EXTRACTING_TASKS"].includes(meeting?.status);
  const processableStatus = ["UPLOADED", "FAILED"].includes(meeting?.status);
  const processBlockReason = meeting?.do_not_process
    ? "Processing is disabled by this meeting's privacy setting."
    : !meeting?.has_audio
      ? "No completed audio recording is available yet. Check the room recordings or upload audio."
      : !meeting?.recording_consent_confirmed
        ? "Confirm participant recording consent before processing."
        : !processableStatus && !active
          ? "This meeting is already processed."
          : "";
  return <div className="page"><Link className="detail-back-link" to="/meetings">All meetings</Link>{error && <p className="form-error">{error}</p>}{meeting && <>
    <header className="page-head"><span className="label">{meeting.source} · {meeting.status}</span><h1 className="display title meeting-title">{meeting.title}</h1><p className="muted">Created {formatDate(meeting.created_at)} · {meeting.scheduled_start ? `Scheduled ${formatDate(meeting.scheduled_start)}` : "Unscheduled"}{meeting.do_not_process ? " · PRIVACY RESTRICTED" : ""}</p></header>
    <div className="detail-grid meeting-detail-grid"><div><span className="label">Processing progress</span><h2>{status?.progress_percent ?? 0}%</h2><p className="muted">{status?.segment_count ?? 0} transcript segments · {status?.decision_count ?? 0} decisions · {status?.task_count ?? 0} tasks · {status?.needs_clarification_count ?? 0} need clarification</p></div><div><span className="label">Recording</span><p>{meeting.has_audio ? "Audio uploaded" : "No audio uploaded"}</p><p className="muted">Consent: {meeting.recording_consent_confirmed ? "Confirmed" : "Not confirmed"}</p>{meeting.failure_reason && <p className="form-error">{meeting.failure_reason}</p>}</div></div>
    <div className="action-row"><button className="round-btn" onClick={process} disabled={!canManage || busy || active || !processableStatus || !meeting.has_audio || meeting.do_not_process || !meeting.recording_consent_confirmed}>{busy ? "Starting…" : meeting.status === "FAILED" ? "Retry processing" : meeting.status === "UPLOADED" ? "Start processing" : "Already processed"}</button><button className="text-button" onClick={load}>Refresh status</button><Link className="text-button" to={`/meetings/${id}/room`}>Open meeting room</Link></div>
    {processBlockReason && meeting.status === "UPLOADED" && <p className="muted meeting-process-hint" role="status">{processBlockReason}</p>}
    {canManage && <MeetingActions meeting={meeting} onRefresh={load}/>}
    <MeetingTabs id={id} done={meeting.status === "COMPLETED"}/>
  </>}</div>;
}
