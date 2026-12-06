import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import Tabs from "../ui/Tabs";

const emptyEmployee = { employee_code: "", full_name: "", email: "", designation: "", department_id: "", manager_id: "", status: "ACTIVE" };
const emptyDepartment = { name: "", description: "" };
const emptyProject = { name: "", code: "", description: "", department_id: "" };

export default function DirectoryPanel({ isAdmin }) {
  const { user: me } = useAuth();
  const isSuperAdmin = me?.role === "SUPER_ADMIN";
  const [showDeactivated, setShowDeactivated] = useState(false);
  const [tab, setTab] = useState("employees");
  const [employees, setEmployees] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [projects, setProjects] = useState([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(null);
  const [employeeForm, setEmployeeForm] = useState(emptyEmployee);
  const [departmentForm, setDepartmentForm] = useState(emptyDepartment);
  const [projectForm, setProjectForm] = useState(emptyProject);
  const [showForm, setShowForm] = useState(false);
  const [file, setFile] = useState(null);
  const [importPreview, setImportPreview] = useState(null);
  const [expandedEmployee, setExpandedEmployee] = useState("");
  const [employeeHistory, setEmployeeHistory] = useState(null);
  const [projectMembers, setProjectMembers] = useState({});
  const [memberDraft, setMemberDraft] = useState({});
  const [voiceEmployee, setVoiceEmployee] = useState("");
  const [voiceStatus, setVoiceStatus] = useState(null);
  const [voiceFile, setVoiceFile] = useState(null);
  const [voiceBusy, setVoiceBusy] = useState(false);

  const load = useCallback(async () => {
    setError("");
    try {
      const [e, d, p] = await Promise.all([
        api("/employees", { params: { page: 1, page_size: 200, q: query || undefined, deactivated: showDeactivated ? true : undefined } }),
        api("/departments", { params: { page: 1, page_size: 200, q: query || undefined } }),
        api("/projects", { params: { page: 1, page_size: 200, q: query || undefined } }),
      ]);
      setEmployees(e.items || []); setDepartments(d.items || []); setProjects(p.items || []);
    } catch (e) { setError(e.message); }
  }, [query, showDeactivated]);
  useEffect(() => { load(); }, [load]);

  function startCreate() {
    setEditing(null); setEmployeeForm(emptyEmployee); setDepartmentForm(emptyDepartment); setProjectForm(emptyProject); setShowForm(true); setError(""); setMessage("");
  }

  function startEdit(kind, item) {
    setEditing({ kind, id: item.id }); setShowForm(true); setError(""); setMessage("");
    if (kind === "employee") setEmployeeForm({ employee_code: item.employee_code, full_name: item.full_name, email: item.email, designation: item.designation || "", department_id: item.department_id || "", manager_id: item.manager_id || "", status: item.status });
    if (kind === "department") setDepartmentForm({ name: item.name, description: item.description || "" });
    if (kind === "project") setProjectForm({ name: item.name, code: item.code || "", description: item.description || "", department_id: item.department_id || "" });
  }

  async function saveEmployee(e) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const body = { ...employeeForm, department_id: employeeForm.department_id || null, manager_id: employeeForm.manager_id || null };
      if (editing?.kind === "employee") await api(`/employees/${editing.id}`, { method: "PUT", body });
      else await api("/employees", { method: "POST", body });
      setShowForm(false); setMessage(editing ? "Employee updated." : "Employee created."); await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function saveDepartment(e) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      if (editing?.kind === "department") await api(`/departments/${editing.id}`, { method: "PUT", body: departmentForm });
      else await api("/departments", { method: "POST", body: departmentForm });
      setShowForm(false); setMessage("Department saved."); await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function saveProject(e) {
    e.preventDefault(); setBusy(true); setError("");
    try {
      const body = { ...projectForm, department_id: projectForm.department_id || null, code: projectForm.code || null, description: projectForm.description || null };
      if (editing?.kind === "project") await api(`/projects/${editing.id}`, { method: "PUT", body });
      else await api("/projects", { method: "POST", body });
      setShowForm(false); setMessage("Project saved."); await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function remove(kind, item) {
    if (!window.confirm(`Delete ${kind} “${item.name || item.full_name}”? This cannot be undone.`)) return;
    try {
      const path = kind === "employee" ? `/employees/${item.id}` : kind === "department" ? `/departments/${item.id}` : `/projects/${item.id}`;
      await api(path, { method: "DELETE" }); setMessage(`${kind[0].toUpperCase()}${kind.slice(1)} deleted.`); await load();
    } catch (e) { setError(e.message); }
  }

  async function purgeEmployee(e) {
    if (!window.confirm(`Permanently delete ${e.full_name} (${e.employee_code})? Their assignment history, voice profile, email logs and meeting attendance are removed and the code and email become free again. This cannot be undone.`)) return;
    setError(""); setMessage("");
    try {
      await api(`/employees/${e.id}/permanent`, { method: "DELETE" });
      setMessage(`${e.full_name} was permanently deleted.`); await load();
    } catch (err) { setError(err.message); }
  }

  async function previewImport(dryRun) {
    if (!file) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const fd = new FormData(); fd.append("file", file);
      const result = await api("/employees/import-csv", { method: "POST", params: { dry_run: dryRun }, body: fd });
      setImportPreview(result);
      setMessage(dryRun ? "CSV validation complete. Nothing has been changed." : "CSV import applied.");
      if (!dryRun) await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function showHistory(employee) {
    if (expandedEmployee === employee.id) { setExpandedEmployee(""); setEmployeeHistory(null); return; }
    setExpandedEmployee(employee.id); setEmployeeHistory(null);
    try { setEmployeeHistory(await api(`/employees/${employee.id}/assignments`, { params: { page: 1, page_size: 50 } })); }
    catch (e) { setError(e.message); }
  }

  async function loadMembers(projectId) {
    try { const members = await api(`/projects/${projectId}/members`); setProjectMembers((prev) => ({ ...prev, [projectId]: members })); }
    catch (e) { setError(e.message); }
  }
  async function addMember(projectId) {
    const draft = memberDraft[projectId] || {};
    if (!draft.employee_id) return;
    try { await api(`/projects/${projectId}/members`, { method: "POST", body: { employee_id: draft.employee_id, role_in_project: draft.role_in_project || null } }); setMemberDraft((p) => ({ ...p, [projectId]: {} })); await loadMembers(projectId); }
    catch (e) { setError(e.message); }
  }
  async function removeMember(projectId, employeeId) {
    try { await api(`/projects/${projectId}/members/${employeeId}`, { method: "DELETE" }); await loadMembers(projectId); }
    catch (e) { setError(e.message); }
  }

  async function loadVoiceProfile(employeeId) {
    if (voiceEmployee === employeeId) { setVoiceEmployee(""); setVoiceStatus(null); return; }
    setVoiceEmployee(employeeId); setVoiceStatus(null); setVoiceFile(null); setError("");
    try { setVoiceStatus(await api(`/employees/${employeeId}/voice-profile`)); }
    catch (e) { setError(e.message); }
  }

  async function uploadVoiceSample(e) {
    e.preventDefault(); if (!voiceFile || !voiceEmployee) return;
    setVoiceBusy(true); setError("");
    try {
      const fd = new FormData(); fd.append("file", voiceFile);
      setVoiceStatus(await api(`/employees/${voiceEmployee}/voice-profile/sample`, { method: "POST", body: fd }));
      setMessage("Voice sample submitted for processing."); setVoiceFile(null);
    } catch (e) { setError(e.message); }
    finally { setVoiceBusy(false); }
  }

  async function rebuildVoiceProfile() {
    if (!voiceEmployee) return;
    setVoiceBusy(true); setError("");
    try { setVoiceStatus(await api(`/employees/${voiceEmployee}/voice-profile/rebuild`, { method: "POST" })); setMessage("Voice profile rebuild queued."); }
    catch (e) { setError(e.message); }
    finally { setVoiceBusy(false); }
  }

  return (
    <div className="manage-section">
      <div className="list-head"><div><span className="label">Organization</span><p className="muted">People, departments and project membership.</p></div><div className="management-actions"><input aria-label="Filter directory" placeholder="Filter directory" value={query} onChange={(e) => setQuery(e.target.value)}/>{isAdmin && <button className="small-action" onClick={startCreate}>Add {tab === "employees" ? "employee" : tab === "departments" ? "department" : "project"}</button>}</div></div>
      <Tabs value={tab} onChange={(v) => { setTab(v); setShowForm(false); setEditing(null); setError(""); }} tabs={[{ value: "employees", label: "Employees" }, { value: "departments", label: "Departments" }, { value: "projects", label: "Projects" }]}/>
      {error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-note">{message}</p>}

      {showForm && isAdmin && <form className="form-panel management-form" onSubmit={tab === "employees" ? saveEmployee : tab === "departments" ? saveDepartment : saveProject}>
        <div className="list-head"><span className="label">{editing ? "Edit" : "Create"} {tab.slice(0, -1)}</span><button type="button" className="text-button" onClick={() => setShowForm(false)}>Close</button></div>
        {tab === "employees" && <>
          <div className="form-grid"><label className="field"><span className="label">Employee code</span><input required maxLength="50" value={employeeForm.employee_code} onChange={(e) => setEmployeeForm({ ...employeeForm, employee_code: e.target.value })}/></label><label className="field"><span className="label">Full name</span><input required maxLength="200" value={employeeForm.full_name} onChange={(e) => setEmployeeForm({ ...employeeForm, full_name: e.target.value })}/></label></div>
          <div className="form-grid"><label className="field"><span className="label">Work email</span><input type="email" required value={employeeForm.email} onChange={(e) => setEmployeeForm({ ...employeeForm, email: e.target.value })}/></label><label className="field"><span className="label">Designation</span><input maxLength="150" value={employeeForm.designation} onChange={(e) => setEmployeeForm({ ...employeeForm, designation: e.target.value })}/></label></div>
          <div className="form-grid"><label className="field"><span className="label">Department</span><select value={employeeForm.department_id} onChange={(e) => setEmployeeForm({ ...employeeForm, department_id: e.target.value })}><option value="">No department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label><label className="field"><span className="label">Manager</span><select value={employeeForm.manager_id} onChange={(e) => setEmployeeForm({ ...employeeForm, manager_id: e.target.value })}><option value="">No manager</option>{employees.filter((p) => p.id !== editing?.id).map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select></label></div>
          {editing && <label className="field"><span className="label">Status</span><select value={employeeForm.status} onChange={(e) => setEmployeeForm({ ...employeeForm, status: e.target.value })}><option>ACTIVE</option><option>INACTIVE</option></select></label>}
        </>}
        {tab === "departments" && <><label className="field"><span className="label">Department name</span><input required maxLength="150" value={departmentForm.name} onChange={(e) => setDepartmentForm({ ...departmentForm, name: e.target.value })}/></label><label className="field"><span className="label">Description</span><textarea rows="2" value={departmentForm.description} onChange={(e) => setDepartmentForm({ ...departmentForm, description: e.target.value })}/></label></>}
        {tab === "projects" && <><label className="field"><span className="label">Project name</span><input required maxLength="200" value={projectForm.name} onChange={(e) => setProjectForm({ ...projectForm, name: e.target.value })}/></label><div className="form-grid"><label className="field"><span className="label">Project code</span><input maxLength="50" value={projectForm.code} onChange={(e) => setProjectForm({ ...projectForm, code: e.target.value })}/></label><label className="field"><span className="label">Department</span><select value={projectForm.department_id} onChange={(e) => setProjectForm({ ...projectForm, department_id: e.target.value })}><option value="">No department</option>{departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label></div><label className="field"><span className="label">Description</span><textarea rows="2" value={projectForm.description} onChange={(e) => setProjectForm({ ...projectForm, description: e.target.value })}/></label></>}
        <button className="small-action" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
      </form>}

      {tab === "employees" && <>
        {isAdmin && <div className="form-panel csv-import"><div><span className="label">Bulk employee import</span><p className="muted">CSV columns: employee_code, full_name, email, department, designation, manager_email. Validate first, then apply.</p></div><input type="file" accept=".csv,text/csv" onChange={(e) => { setFile(e.target.files?.[0] || null); setImportPreview(null); }}/><div className="action-row"><button className="small-action" disabled={!file || busy} onClick={() => previewImport(true)}>Validate CSV</button><button className="small-action" disabled={!file || busy || !importPreview?.dry_run || importPreview?.errors?.length > 0} onClick={() => previewImport(false)}>Apply import</button></div>{importPreview && <div className="import-result"><strong>{importPreview.created} to create · {importPreview.updated} to update · {importPreview.skipped} skipped</strong>{importPreview.errors?.map((x) => <p className="form-error" key={`${x.row}-${x.error}`}>Row {x.row}: {x.error}</p>)}</div>}</div>}
        {isSuperAdmin && <label className="check-field"><input type="checkbox" checked={showDeactivated} onChange={(e) => setShowDeactivated(e.target.checked)}/>Show deactivated employees (deleted records that still reserve their code and email)</label>}<div className="rows">{employees.map((e) => <article className="data-row directory-row" key={e.id}><div className="directory-row__main"><strong>{e.full_name}</strong><p className="muted">{e.employee_code} · {e.email}</p><small>{e.designation || "No designation"} · {departments.find((d) => d.id === e.department_id)?.name || "No department"} · {e.status}</small>{expandedEmployee === e.id && <div className="history-inline"><span className="label">Assignment history</span>{employeeHistory?.items?.map((h, i) => <small key={i}>{h.task_title || "Task"} · {h.assigned_at ? new Date(h.assigned_at).toLocaleDateString("en-IN") : "Date unavailable"} · {h.is_current ? "Current" : "Past"}</small>)}{employeeHistory && employeeHistory.items?.length === 0 && <small className="muted">No assignment history.</small>}</div>}</div><div className="row-actions">{!showDeactivated && <button className="text-button" onClick={() => showHistory(e)}>{expandedEmployee === e.id ? "Hide history" : "Assignments"}</button>}{showDeactivated ? (isSuperAdmin && <button className="text-button danger-link" onClick={() => purgeEmployee(e)}>Delete permanently</button>) : isAdmin && <><button className="text-button" onClick={() => loadVoiceProfile(e.id)}>Voice profile</button><button className="text-button" onClick={() => startEdit("employee", e)}>Edit</button><button className="text-button danger-link" onClick={() => remove("employee", e)}>Delete</button></>}</div></article>)}{employees.length === 0 && <p className="empty">{showDeactivated ? "No deactivated employee records." : "No employee records found."}</p>}</div>
      </>}
      {voiceEmployee && isAdmin && <section className="manage-panel voice-admin-panel"><div className="list-head"><span className="label">Employee voice profile</span><button className="text-button" onClick={() => { setVoiceEmployee(""); setVoiceStatus(null); }}>Close</button></div>
        {voiceStatus ? <><p>{voiceStatus.consent_given ? "Consent granted" : "Consent not granted"} · {voiceStatus.enrolled ? "Profile enrolled" : "Not enrolled"} · Sample stored: {voiceStatus.sample_stored ? "Yes" : "No"}</p><p className="muted">{voiceStatus.message}</p>{voiceStatus.consent_given && <><form className="inline-form" onSubmit={uploadVoiceSample}><label className="field"><span className="label">Upload sample with the employee’s consent</span><input type="file" accept="audio/*,.wav,.mp3,.m4a,.flac,.ogg" required onChange={(e) => setVoiceFile(e.target.files?.[0] || null)} /></label><button className="small-action" disabled={voiceBusy || !voiceFile}>Upload sample</button></form><button className="small-action" disabled={voiceBusy || !voiceStatus.sample_stored} onClick={rebuildVoiceProfile}>Rebuild from stored sample</button></>}</> : <p className="muted">Loading profile…</p>}
      </section>}

      {tab === "departments" && <div className="rows">{departments.map((d) => <article className="data-row" key={d.id}><div><strong>{d.name}</strong><p className="muted">{d.description || "No description"}</p></div>{isAdmin && <div className="row-actions"><button className="text-button" onClick={() => startEdit("department", d)}>Edit</button><button className="text-button danger-link" onClick={() => remove("department", d)}>Delete</button></div>}</article>)}{departments.length === 0 && <p className="empty">No departments found.</p>}</div>}

      {tab === "projects" && <div className="rows">{projects.map((p) => <article className="data-row project-row" key={p.id}><div className="directory-row__main"><strong>{p.name}</strong><p className="muted">{p.code || "No code"} · {departments.find((d) => d.id === p.department_id)?.name || "No department"}</p>{p.description && <small>{p.description}</small>}<button className="text-button" onClick={() => projectMembers[p.id] ? setProjectMembers((prev) => ({ ...prev, [p.id]: null })) : loadMembers(p.id)}>{projectMembers[p.id] ? "Hide members" : "View members"}</button>{Array.isArray(projectMembers[p.id]) && <div className="project-members"><span className="label">Project members</span>{projectMembers[p.id].map((m) => <div className="member-line" key={m.employee_id}><small>{employees.find((e) => e.id === m.employee_id)?.full_name || m.employee_id} · {m.role_in_project || "Member"}</small>{isAdmin && <button className="text-button danger-link" onClick={() => removeMember(p.id, m.employee_id)}>Remove</button>}</div>)}{isAdmin && <div className="inline-form"><select value={memberDraft[p.id]?.employee_id || ""} onChange={(e) => setMemberDraft((prev) => ({ ...prev, [p.id]: { ...prev[p.id], employee_id: e.target.value } }))}><option value="">Add employee</option>{employees.filter((e) => !projectMembers[p.id].some((m) => m.employee_id === e.id)).map((e) => <option value={e.id} key={e.id}>{e.full_name}</option>)}</select><input placeholder="Project role" value={memberDraft[p.id]?.role_in_project || ""} onChange={(e) => setMemberDraft((prev) => ({ ...prev, [p.id]: { ...prev[p.id], role_in_project: e.target.value } }))}/><button className="small-action" onClick={() => addMember(p.id)}>Add</button></div>}</div>}</div>{isAdmin && <div className="row-actions"><button className="text-button" onClick={() => startEdit("project", p)}>Edit</button><button className="text-button danger-link" onClick={() => remove("project", p)}>Delete</button></div>}</article>)}{projects.length === 0 && <p className="empty">No projects found.</p>}</div>}
    </div>
  );
}
