import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import { formatDate } from "../api/format";
import { useAuth } from "../context/AuthContext";

const STATUSES = ["ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "NEEDS_CLARIFICATION"];
const PRIORITIES = ["LOW", "NORMAL", "HIGH", "URGENT"];
const stamp = (v) => v ? new Date(v).toLocaleString("en-IN") : "—";

function Panel({ title, children, action }) {
  return <section className="manage-panel"><div className="list-head"><span className="label">{title}</span>{action}</div>{children}</section>;
}

export default function TaskDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const canManage = user?.role !== "EMPLOYEE";
  const isAdmin = ["ADMIN", "SUPER_ADMIN"].includes(user?.role);
  const [task, setTask] = useState(null);
  const [history, setHistory] = useState(null);
  const [exports, setExports] = useState([]);
  const [destinations, setDestinations] = useState([]);
  const [calendarLinks, setCalendarLinks] = useState([]);
  const [calendarConnections, setCalendarConnections] = useState([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [statusNote, setStatusNote] = useState("");
  const [progressNote, setProgressNote] = useState("");
  const [clarification, setClarification] = useState("");
  const [reassignId, setReassignId] = useState("");
  const [reassignReason, setReassignReason] = useState("");
  const [resolve, setResolve] = useState({ assignee_id: "", deadline_date: "", no_deadline: false, priority: "", note: "" });
  const [editing, setEditing] = useState(false);
  const [edit, setEdit] = useState({ title: "", description: "", priority: "NORMAL", category: "", deadline_date: "", reason: "" });
  const [employeeOptions, setEmployeeOptions] = useState([]);
  const [exportConnection, setExportConnection] = useState("");
  const [calendarConnection, setCalendarConnection] = useState("");
  const [manualCalendarConnection, setManualCalendarConnection] = useState("");
  const [calendarConflict, setCalendarConflict] = useState(null);

  const load = useCallback(async () => {
    setError("");
    try {
      const [t, h] = await Promise.all([api(`/tasks/${id}`), api(`/tasks/${id}/history`)]);
      setTask(t); setHistory(h);
      setEdit({ title: t.title || "", description: t.description || "", priority: t.priority, category: t.category || "", deadline_date: t.deadline_date || "", reason: "" });
      if (!reassignId && t.assignee_id) setReassignId(t.assignee_id);
    } catch (e) { setError(e.message); }
  }, [id]);

  const loadSideData = useCallback(async () => {
    const jobs = [
      api(`/task-exports/tasks/${id}`).then(setExports),
      api(`/calendar/tasks/${id}/syncs`).then(setCalendarLinks),
    ];
    if (canManage) {
      jobs.push(api("/task-exports/connections/available").then(setDestinations));
      if (isAdmin) jobs.push(api("/admin/calendar-integrations").then((rows) => { const active = rows.filter((x) => x.is_active); setCalendarConnections(active); setCalendarConnection((current) => current || active[0]?.id || ""); }));
      jobs.push(api("/employees", { params: { page: 1, page_size: 200, status: "ACTIVE" } }).then((p) => setEmployeeOptions(p.items || [])));
    }
    await Promise.all(jobs.map((p) => p.catch(() => {})));
  }, [id, canManage, isAdmin]);

  useEffect(() => { load(); loadSideData(); }, [load, loadSideData]);

  const action = async (key, fn, done = "Updated.") => {
    setBusy(key); setError(""); setMessage("");
    try { const result = await fn(); if (result?.task) setTask(result.task); else if (result && result.id) setTask(result); await load(); await loadSideData(); setMessage(done); return result; }
    catch (e) { setError(e.message); return null; }
    finally { setBusy(""); }
  };

  const transition = (status) => action(`status-${status}`, () => api(`/tasks/${id}/status`, { method: "PATCH", body: { status, note: status === "NEEDS_CLARIFICATION" ? statusNote : statusNote || null } }), `Task moved to ${status.replaceAll("_", " ").toLowerCase()}.`);

  async function saveEdit(e) {
    e.preventDefault();
    const body = { title: edit.title, description: edit.description || null, priority: edit.priority, category: edit.category || null, deadline_date: edit.deadline_date || null, clear_deadline: !edit.deadline_date, reason: edit.reason || null };
    const out = await action("edit", () => api(`/tasks/${id}`, { method: "PUT", body }), "Task details saved.");
    if (out) setEditing(false);
  }

  async function addProgress(e) {
    e.preventDefault();
    if (!progressNote.trim()) return;
    const out = await action("progress", () => api(`/tasks/${id}/updates`, { method: "POST", body: { note: progressNote.trim() } }), "Progress note added.");
    if (out) setProgressNote("");
  }

  async function reassign(e) {
    e.preventDefault();
    if (!reassignId) return;
    const out = await action("reassign", () => api(`/tasks/${id}/reassign`, { method: "POST", body: { employee_id: reassignId, reason: reassignReason || null } }), "Task reassigned.");
    if (out) setReassignReason("");
  }

  async function resolveTask(e) {
    e.preventDefault();
    const body = { assignee_id: resolve.assignee_id || null, deadline_date: resolve.deadline_date || null, no_deadline: resolve.no_deadline, priority: resolve.priority || null, note: resolve.note || null };
    const out = await action("resolve", () => api(`/tasks/${id}/resolve`, { method: "POST", body }), "Clarification resolved and assignment queued.");
    if (out) setResolve({ assignee_id: "", deadline_date: "", no_deadline: false, priority: "", note: "" });
  }

  async function exportTask() {
    if (!exportConnection) return;
    await action("export", () => api(`/task-exports/tasks/${id}`, { method: "POST", body: { connection_id: exportConnection } }), "Export queued.");
  }

  async function retryExport(exportId) {
    if (!window.confirm("Check the external destination first. Retry this export now?")) return;
    await action(`retry-${exportId}`, () => api(`/task-exports/${exportId}/retry`, { method: "POST" }), "Export retry queued.");
  }

  async function syncCalendar(allowConflicts = false) {
    const connectionId = calendarConnection || manualCalendarConnection.trim();
    if (!connectionId) return;
    const out = await action("calendar", () => api(`/calendar/tasks/${id}/deadline-sync`, { method: "POST", body: { connection_id: connectionId, allow_conflicts: allowConflicts } }), "Calendar sync complete.");
    if (out?.status === "CONFLICT") setCalendarConflict(out);
    else setCalendarConflict(null);
  }

  const isClosed = ["COMPLETED", "CANCELLED"].includes(task?.status);
  const overdueLabel = useMemo(() => task?.is_overdue ? "OVERDUE" : task?.status?.replaceAll("_", " "), [task]);

  if (!task) return <div className="page"><Link className="detail-back-link" to="/tasks">Tasks</Link>{error ? <p className="form-error">{error}</p> : <p className="muted">Loading task…</p>}</div>;

  return (
    <div className="page">
      <Link className="detail-back-link" to="/tasks">All tasks</Link>
      <header className="task-detail-head">
        <div className="page-heading">
          <span className="label">Task · {task.priority} priority</span>
          <h1 className="display title task-title">{task.title}</h1>
          <p className="muted">{task.assignee_name || "Unassigned"} · Due {task.deadline_date ? formatDate(task.deadline_date) : task.deadline_raw || "No deadline"} · <span className={task.is_overdue ? "form-error" : ""}>{overdueLabel}</span></p>
        </div>
        {canManage && <button className="small-action" onClick={() => setEditing((v) => !v)}>{editing ? "Close editor" : "Edit task"}</button>}
      </header>
      {error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-note">{message}</p>}

      <section className="detail-grid">
        <div><span className="label">Created</span><h2>{formatDate(task.created_at)}</h2><p className="muted">Updated {formatDate(task.updated_at)}</p></div>
        <div><span className="label">Assignment</span><h2>{task.assignee_name || task.assignee_name_raw || "Unassigned"}</h2><p className="muted">{task.acknowledged_at ? `Acknowledged ${stamp(task.acknowledged_at)}` : "Awaiting acknowledgement"}</p></div>
        <div><span className="label">AI confidence</span><h2>{task.confidence_band || "—"}</h2><p className="muted">{task.ai_verification_status?.replaceAll("_", " ") || "No verification metadata"}</p></div>
      </section>

      {task.description && <Panel title="Description"><p>{task.description}</p></Panel>}
      {task.clarification_reason && <Panel title="Clarification needed"><p>{task.clarification_reason}</p></Panel>}
      {task.evidence?.length > 0 && <Panel title="Source evidence"><div className="rows">{task.evidence.map((e, i) => <div className="data-row" key={e.id || i}><div><strong>{e.role || "Evidence"}</strong><p className="muted">{e.text}</p></div>{e.start_time != null && <small className="mono">{Math.floor(e.start_time / 60)}:{String(Math.floor(e.start_time % 60)).padStart(2, "0")}</small>}</div>)}</div></Panel>}

      {editing && canManage && <Panel title="Edit task"><form className="form-panel form-panel--inner" onSubmit={saveEdit}>
        <label className="field"><span className="label">Title</span><input required maxLength="300" value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })}/></label>
        <label className="field"><span className="label">Description</span><textarea rows="3" value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })}/></label>
        <div className="form-grid"><label className="field"><span className="label">Priority</span><select value={edit.priority} onChange={(e) => setEdit({ ...edit, priority: e.target.value })}>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></label><label className="field"><span className="label">Deadline</span><input type="date" value={edit.deadline_date} onChange={(e) => setEdit({ ...edit, deadline_date: e.target.value })}/></label></div>
        <label className="field"><span className="label">Category</span><input value={edit.category} onChange={(e) => setEdit({ ...edit, category: e.target.value })}/></label>
        <label className="field"><span className="label">Reason for change (added to history)</span><input maxLength="1000" value={edit.reason} onChange={(e) => setEdit({ ...edit, reason: e.target.value })}/></label>
        <button className="small-action" disabled={busy === "edit"}>{busy === "edit" ? "Saving…" : "Save changes"}</button>
      </form></Panel>}

      <Panel title="Progress and status">
        <p className="muted">Current status: {task.status.replaceAll("_", " ")}. Status changes are recorded in task history.</p>
        <div className="action-row task-actions">
          {task.status === "ASSIGNED" && <button className="small-action" disabled={!!busy} onClick={() => action("ack", () => api(`/tasks/${id}/acknowledge`, { method: "POST" }), "Task acknowledged.")}>Acknowledge</button>}
          {task.status === "ACKNOWLEDGED" && <button className="small-action" disabled={!!busy} onClick={() => transition("IN_PROGRESS")}>Start work</button>}
          {task.status === "IN_PROGRESS" && <button className="small-action" disabled={!!busy} onClick={() => transition("COMPLETED")}>Mark completed</button>}
          {!isClosed && <button className="small-action" disabled={!!busy} onClick={() => setStatusNote((v) => v ? "" : " ")}>Flag for clarification</button>}
          {canManage && task.status === "NEEDS_CLARIFICATION" && <button className="small-action" onClick={() => setResolve((v) => ({ ...v, note: v.note || "Resolved after review" }))}>Resolve clarification</button>}
          {canManage && task.status === "NEEDS_CLARIFICATION" && <button className="small-action" disabled={!!busy} onClick={() => action("send", () => api(`/tasks/${id}/send-assignment`, { method: "POST" }), "Assignment delivery requested.")}>Send / retry assignment</button>}
          {canManage && !isClosed && task.status !== "NEEDS_CLARIFICATION" && <button className="small-action" disabled={!!busy} onClick={() => transition("CANCELLED")}>Cancel task</button>}
        </div>
        {statusNote !== "" && <form className="inline-form" onSubmit={(e) => { e.preventDefault(); transition("NEEDS_CLARIFICATION"); }}><label className="field"><span className="label">What needs clarification?</span><textarea required rows="2" value={statusNote.trimStart()} onChange={(e) => setStatusNote(e.target.value)} /></label><button className="small-action" disabled={!statusNote.trim() || !!busy}>Submit clarification</button></form>}
        <form className="inline-form" onSubmit={addProgress}><label className="field"><span className="label">Add progress note</span><textarea rows="2" maxLength="2000" required value={progressNote} onChange={(e) => setProgressNote(e.target.value)} placeholder="Record an update for the task history"/></label><button className="small-action" disabled={!!busy || !progressNote.trim()}>Add note</button></form>
      </Panel>

      {canManage && <div className="two-panels">
        <Panel title="Reassign task"><form className="inline-form" onSubmit={reassign}><label className="field"><span className="label">New assignee</span><select required value={reassignId} onChange={(e) => setReassignId(e.target.value)}><option value="">Choose employee</option>{employeeOptions.map((p) => <option key={p.id} value={p.id}>{p.full_name} · {p.email}</option>)}</select></label><label className="field"><span className="label">Reason (optional)</span><input value={reassignReason} onChange={(e) => setReassignReason(e.target.value)} maxLength="1000"/></label><button className="small-action" disabled={!!busy || !reassignId}>Reassign</button></form></Panel>
        {task.status === "NEEDS_CLARIFICATION" && <Panel title="Resolve clarification"><form className="inline-form" onSubmit={resolveTask}><label className="field"><span className="label">Confirm assignee</span><select value={resolve.assignee_id} onChange={(e) => setResolve({ ...resolve, assignee_id: e.target.value })}><option value="">Keep current assignee</option>{employeeOptions.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select></label><label className="field"><span className="label">Confirmed deadline</span><input type="date" value={resolve.deadline_date} onChange={(e) => setResolve({ ...resolve, deadline_date: e.target.value })}/></label><label className="check-field"><input type="checkbox" checked={resolve.no_deadline} onChange={(e) => setResolve({ ...resolve, no_deadline: e.target.checked })}/> Confirm there is no deadline</label><label className="field"><span className="label">Priority</span><select value={resolve.priority} onChange={(e) => setResolve({ ...resolve, priority: e.target.value })}><option value="">Keep existing</option>{PRIORITIES.map((p) => <option key={p}>{p}</option>)}</select></label><label className="field"><span className="label">Resolution note</span><textarea rows="2" value={resolve.note} onChange={(e) => setResolve({ ...resolve, note: e.target.value })}/></label><button className="small-action" disabled={!!busy}>Resolve and send</button></form></Panel>}
      </div>}

      <Panel title="External task export" action={<span className="muted">Manager action · one-way snapshot</span>}>
        {canManage ? <div className="inline-form"><label className="field"><span className="label">Destination</span><select value={exportConnection} onChange={(e) => setExportConnection(e.target.value)}><option value="">Select destination</option>{destinations.map((d) => <option key={d.id} value={d.id}>{d.name} · {d.provider}</option>)}</select></label><button className="small-action" onClick={exportTask} disabled={!exportConnection || !!busy}>Export task</button></div> : <p className="muted">Only managers can export tasks to configured destinations.</p>}
        <div className="rows">{exports.map((x) => <div className="data-row" key={x.id}><div><strong>{x.connection_name} · {x.provider}</strong><small>{x.status} · {x.attempts} attempt(s) · {formatDate(x.created_at)}</small>{x.external_url && <a href={x.external_url} target="_blank" rel="noreferrer">Open external item ↗</a>}{x.error && <p className="form-error">{x.error}</p>}</div>{x.status === "FAILED" && canManage && <button className="small-action" onClick={() => retryExport(x.id)}>Retry export</button>}</div>)}{exports.length === 0 && <p className="muted">No exports requested for this task.</p>}</div>
      </Panel>

      <Panel title="Calendar deadline sync" action={<span className="muted">All-day event · manager action</span>}>
        {canManage && <div className="inline-form">{isAdmin && calendarConnections.length > 0 ? <label className="field"><span className="label">Connected calendar</span><select value={calendarConnection} onChange={(e) => setCalendarConnection(e.target.value)}>{calendarConnections.map((c) => <option key={c.id} value={c.id}>{c.provider} · {c.account_email}</option>)}</select></label> : <label className="field"><span className="label">Calendar connection ID</span><input value={manualCalendarConnection} onChange={(e) => setManualCalendarConnection(e.target.value)} placeholder="Paste an active connection UUID" /></label>}<button className="small-action" disabled={!(calendarConnection || manualCalendarConnection.trim()) || !task.deadline_date || !!busy} onClick={() => syncCalendar(false)}>Sync deadline</button></div>}
        {!canManage && <p className="muted">Calendar syncing is available to managers.</p>}
        {calendarConflict && <div className="conflict-panel"><p className="form-error">The connected calendar reports a conflict. Review the busy windows before overriding.</p>{calendarConflict.conflicts?.map((c, i) => <small key={i}>{stamp(c.start)} – {stamp(c.end)}</small>)}<button className="small-action" onClick={() => syncCalendar(true)}>Sync anyway</button></div>}
        <div className="rows">{calendarLinks.map((l) => <div className="data-row" key={l.id}><div><strong>{l.provider} · {l.account_email}</strong><small>{l.status} · last synced {stamp(l.last_synced_at)}</small>{l.external_url && <a href={l.external_url} target="_blank" rel="noreferrer">Open calendar event ↗</a>}{l.last_error && <p className="form-error">{l.last_error}</p>}</div>{canManage && <button className="small-action danger-action" onClick={() => action(`calendar-remove-${l.id}`, () => api(`/calendar/syncs/${l.id}`, { method: "DELETE" }), "External calendar event cancelled.")}>Cancel event</button>}</div>)}{calendarLinks.length === 0 && <p className="muted">No calendar event has been linked.</p>}</div>
      </Panel>

      <Panel title="Task history">
        <div className="rows">
          {history?.updates?.map((u) => <div className="data-row" key={u.id}><div><strong>{u.update_type.replaceAll("_", " ")}</strong><p>{u.note || `${u.from_status || "Created"} → ${u.to_status || "Updated"}`}</p></div><small>{stamp(u.created_at)}</small></div>)}
          {history?.assignments?.map((a, i) => <div className="data-row" key={`a-${i}`}><div><strong>{a.employee_name || "Employee"}</strong><small>{a.is_current ? "Current assignment" : "Previous assignment"} · {a.reason || "No reason recorded"}</small></div><small>{stamp(a.assigned_at)}{a.unassigned_at ? ` – ${stamp(a.unassigned_at)}` : ""}</small></div>)}
          {history?.escalations?.map((x) => <div className="data-row" key={x.id}><div><strong>{x.escalation_key.replaceAll("_", " ")}</strong><small>{x.recipient_name} · {x.recipient_role} · {x.status} · {x.attempts} attempt(s)</small></div><small>{stamp(x.sent_at || x.created_at)}</small></div>)}
          {history && !history.updates?.length && !history.assignments?.length && !history.escalations?.length && <p className="muted">No history recorded yet.</p>}
        </div>
      </Panel>
    </div>
  );
}
