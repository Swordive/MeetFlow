import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { formatDate } from "../api/format";
import { useAuth } from "../context/AuthContext";

const STATUSES = ["ASSIGNED", "ACKNOWLEDGED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "NEEDS_CLARIFICATION"];

export default function Tasks() {
  const { user } = useAuth();
  const canManage = user?.role !== "EMPLOYEE";
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [mine, setMine] = useState(false);
  const [overdue, setOverdue] = useState(false);
  const [assigneeId, setAssigneeId] = useState("");
  const [projectId, setProjectId] = useState("");
  const [dueFrom, setDueFrom] = useState("");
  const [dueTo, setDueTo] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [employees, setEmployees] = useState([]);
  const [projects, setProjects] = useState([]);
  const [form, setForm] = useState({ title: "", description: "", assignee_id: "", deadline_date: "", priority: "NORMAL", category: "", project_id: "" });

  const load = useCallback(async () => {
    setError("");
    try {
      setPage(await api("/tasks", { params: { page: 1, page_size: 100, q, status: status || undefined, mine, assignee_id: assigneeId || undefined, project_id: projectId || undefined, due_from: dueFrom || undefined, due_to: dueTo || undefined, overdue: overdue ? true : undefined } }));
    } catch (e) { setError(e.message); }
  }, [q, status, mine, overdue, assigneeId, projectId, dueFrom, dueTo]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!canManage) return;
    Promise.all([
      api("/employees", { params: { page: 1, page_size: 200, status: "ACTIVE" } }).then((p) => setEmployees(p.items || [])),
      api("/projects", { params: { page: 1, page_size: 200 } }).then((p) => setProjects(p.items || [])),
    ]).catch(() => {});
  }, [canManage]);

  async function createTask(e) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const out = await api("/tasks", { method: "POST", body: { title: form.title, description: form.description || null, assignee_id: form.assignee_id || null, deadline_date: form.deadline_date || null, priority: form.priority, category: form.category || null, project_id: form.project_id || null } });
      setForm({ title: "", description: "", assignee_id: "", deadline_date: "", priority: "NORMAL", category: "", project_id: "" });
      setShowCreate(false); await load();
      if (out?.task?.id) window.location.assign(`/tasks/${out.task.id}`);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function quickAcknowledge(id) {
    setBusy(true); setError("");
    try { await api(`/tasks/${id}/acknowledge`, { method: "POST" }); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return (
    <div className="page">
      <header className="page-head page-head--row"><div className="page-heading"><span className="label">WORK QUEUE</span><h1 className="display title">Tasks.</h1><p className="muted">Ownership, deadlines, escalation history and delivery.</p></div>{canManage && <button className="small-action" onClick={() => setShowCreate((v) => !v)}>{showCreate ? "Close" : "Create task"}</button>}</header>
      {error && <p className="form-error" role="alert">{error}</p>}
      {showCreate && canManage && <form className="form-panel" onSubmit={createTask}>
        <span className="label">New task</span>
        <label className="field"><span className="label">Title</span><input required maxLength="300" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })}/></label>
        <label className="field"><span className="label">Description</span><textarea rows="3" maxLength="5000" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })}/></label>
        <div className="form-grid"><label className="field"><span className="label">Assignee</span><select value={form.assignee_id} onChange={(e) => setForm({ ...form, assignee_id: e.target.value })}><option value="">Unassigned</option>{employees.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select></label><label className="field"><span className="label">Deadline</span><input type="date" value={form.deadline_date} onChange={(e) => setForm({ ...form, deadline_date: e.target.value })}/></label></div>
        <div className="form-grid"><label className="field"><span className="label">Priority</span><select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>{["LOW", "NORMAL", "HIGH", "URGENT"].map((p) => <option key={p}>{p}</option>)}</select></label><label className="field"><span className="label">Project</span><select value={form.project_id} onChange={(e) => setForm({ ...form, project_id: e.target.value })}><option value="">No project</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label></div>
        <label className="field"><span className="label">Category</span><input maxLength="100" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}/></label>
        <button className="round-btn" disabled={busy}>{busy ? "Creating…" : "Create task"}</button>
      </form>}
      <div className="task-filters">
        <input aria-label="Search tasks" placeholder="Search tasks" value={q} onChange={(e) => setQ(e.target.value)}/>
        <select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{STATUSES.map((s) => <option key={s} value={s}>{s.replaceAll("_", " ")}</option>)}</select>
        {canManage && <>
          <select aria-label="Filter by assignee" value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}><option value="">All assignees</option>{employees.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select>
          <select aria-label="Filter by project" value={projectId} onChange={(e) => setProjectId(e.target.value)}><option value="">All projects</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        </>}
        <label className="field filter-date"><span className="label">Due from</span><input aria-label="Due from" type="date" value={dueFrom} onChange={(e) => setDueFrom(e.target.value)}/></label>
        <label className="field filter-date"><span className="label">Due to</span><input aria-label="Due to" type="date" value={dueTo} onChange={(e) => setDueTo(e.target.value)}/></label>
        <label className="check-field"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)}/> Assigned to me</label>
        <label className="check-field"><input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)}/> Overdue only</label>
        <button className="text-button" type="button" onClick={() => { setQ(""); setStatus(""); setMine(false); setOverdue(false); setAssigneeId(""); setProjectId(""); setDueFrom(""); setDueTo(""); }}>Clear filters</button>
      </div>
      <div className="rows">
        {page?.items?.map((t) => <article className="data-row task-row" key={t.id}>
          <Link to={`/tasks/${t.id}`} className="task-row__main"><strong>{t.title}</strong><p className="muted">{t.assignee_name || t.assignee_name_raw || "Unassigned"} · Due {t.deadline_date ? formatDate(t.deadline_date) : t.deadline_raw || "No deadline"}</p><small>{t.priority} · {t.status.replaceAll("_", " ")}{t.is_overdue ? " · OVERDUE" : ""}</small>{t.clarification_reason && <p className="form-error">{t.clarification_reason}</p>}</Link>
          <div className="task-row__actions"><Link className="small-action" to={`/tasks/${t.id}`}>Open</Link>{t.status === "ASSIGNED" && t.assignee_id === user?.employee_id && <button className="small-action" disabled={busy} onClick={() => quickAcknowledge(t.id)}>Acknowledge</button>}</div>
        </article>)}
        {page && page.items.length === 0 && <p className="empty">No tasks match these filters.</p>}
      </div>
      {page && <p className="muted">{page.total} task{page.total === 1 ? "" : "s"} found.</p>}
    </div>
  );
}
