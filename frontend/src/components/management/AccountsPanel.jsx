import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";

const ROLES = ["EMPLOYEE", "MANAGER", "ADMIN", "SUPER_ADMIN"];
export default function AccountsPanel() {
  const [rows, setRows] = useState([]);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    try { const page = await api("/users", { params: { page: 1, page_size: 200, q: query || undefined } }); setRows(page.items || []); setError(""); }
    catch (e) { setError(e.message); }
  }, [query]);
  useEffect(() => { load(); }, [load]);

  async function update(id, path, body) {
    setBusy(id); setError("");
    try { await api(`/users/${id}/${path}`, { method: "PATCH", body }); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  return <div className="manage-section">
    <div className="list-head"><div><span className="label">Login accounts</span><p className="muted">Set account roles and access. This is separate from the employee directory.</p></div><input placeholder="Search accounts" value={query} onChange={(e) => setQuery(e.target.value)}/></div>
    {error && <p className="form-error">{error}</p>}
    <div className="rows">{rows.map((u) => <article className="data-row account-row" key={u.id}><div><strong>{u.email}</strong><p className="muted">{u.is_verified ? "Verified" : "Unverified"} · {u.employee_id ? `Employee linked: ${u.employee_id.slice(0, 8)}…` : "No employee link"}</p><small className="mono">{u.id}</small></div><div className="account-controls"><label className="field"><span className="label">Role</span><select value={u.role} disabled={busy === u.id} onChange={(e) => update(u.id, "role", { role: e.target.value })}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label><label className="check-field"><input type="checkbox" checked={u.is_active} disabled={busy === u.id} onChange={(e) => update(u.id, "active", { is_active: e.target.checked })}/>{u.is_active ? "Active" : "Disabled"}</label></div></article>)}{rows.length === 0 && <p className="empty">No accounts found.</p>}</div>
  </div>;
}
