import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../../api/client";
import { useAuth } from "../../context/AuthContext";

const ROLES = ["EMPLOYEE", "MANAGER", "ADMIN", "SUPER_ADMIN"];
export default function AccountsPanel() {
  const { user: me } = useAuth();
  const isSuperAdmin = me?.role === "SUPER_ADMIN";
  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [disabledOnly, setDisabledOnly] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    try { const page = await api("/users", { params: { page: 1, page_size: 200, q: query || undefined } }); setRows(page.items || []); setError(""); }
    catch (e) { setError(e.message); }
  }, [query]);
  useEffect(() => { load(); }, [load]);

  const visible = useMemo(() => (disabledOnly ? rows.filter((u) => !u.is_active) : rows), [rows, disabledOnly]);

  async function update(id, path, body) {
    setBusy(id); setError(""); setNotice("");
    try { await api(`/users/${id}/${path}`, { method: "PATCH", body }); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  async function deletePermanently(u, erase) {
    const question = erase
      ? `Erase ${u.email} completely?\n\nThis deletes the login account AND the linked employee record (so the employee code and email are free again), plus assignment history, voice profile, email logs and meeting attendance. Meeting transcripts, task titles and meeting audio are not rewritten. This cannot be undone.`
      : `Permanently delete the login account ${u.email}?\n\nThe employee record (code, email, history) stays in the directory. This cannot be undone.`;
    if (!window.confirm(question)) return;
    setBusy(u.id); setError(""); setNotice("");
    try {
      await api(`/users/${u.id}/permanent`, { method: "DELETE", params: erase ? { erase: true } : undefined });
      setNotice(erase ? `${u.email} was erased completely.` : `The account ${u.email} was permanently deleted.`);
      await load();
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  return <div className="manage-section">
    <div className="list-head"><div><span className="label">Login accounts</span><p className="muted">Set account roles and access. This is separate from the employee directory.</p></div><input placeholder="Search accounts" value={query} onChange={(e) => setQuery(e.target.value)}/></div>
    <label className="check-field"><input type="checkbox" checked={disabledOnly} onChange={(e) => setDisabledOnly(e.target.checked)}/>Show disabled accounts only</label>
    {error && <p className="form-error">{error}</p>}
    {notice && <p className="muted">{notice}</p>}
    <div className="rows">{visible.map((u) => <article className="data-row account-row" key={u.id}>
      <div><strong>{u.email}</strong><p className="muted">{u.is_verified ? "Verified" : "Unverified"} · {u.employee_id ? `Employee linked: ${u.employee_id.slice(0, 8)}…` : "No employee link"}</p><small className="mono">{u.id}</small></div>
      <div className="account-controls">
        <label className="field"><span className="label">Role</span><select value={u.role} disabled={busy === u.id} onChange={(e) => update(u.id, "role", { role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
        <label className="check-field"><input type="checkbox" checked={u.is_active} disabled={busy === u.id} onChange={(e) => update(u.id, "active", { is_active: e.target.checked })}/>{u.is_active ? "Active" : "Disabled"}</label>
        {isSuperAdmin && !u.is_active && u.id !== me?.id && <>
          <button className="text-button danger-link" disabled={busy === u.id} onClick={() => deletePermanently(u, false)}>{busy === u.id ? "Deleting…" : "Delete account"}</button>
          <button className="text-button danger-link" disabled={busy === u.id} onClick={() => deletePermanently(u, true)}>Erase completely</button>
        </>}
      </div>
    </article>)}{visible.length === 0 && <p className="empty">{disabledOnly ? "No disabled accounts found." : "No accounts found."}</p>}</div>
  </div>;
}
