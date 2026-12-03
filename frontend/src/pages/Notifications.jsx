import { useEffect, useState } from "react";
import { api } from "../api/client";
import { formatDate } from "../api/format";

export default function Notifications() {
  const [page, setPage] = useState(null);
  const [error, setError] = useState("");

  async function load() {
    try {
      setPage(await api("/notifications", { params: { page: 1, page_size: 100 } }));
      setError("");
    } catch (e) { setError(e.message); }
  }

  useEffect(() => { load(); }, []);

  async function mark(id) {
    try {
      await api(`/notifications/${id}/read`, { method: "PATCH" });
      await load();
    } catch (e) { setError(e.message); }
  }

  return (
    <div className="page">
      <header className="page-head">
        <span className="label">WORKSPACE ACTIVITY</span>
        <h1 className="display title">Notifications.</h1>
        <p className="muted">Approvals, assignments and activity from across your workspace.</p>
      </header>
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="rows">
        {page?.items?.map((n) => (
          <article className="data-row" key={n.id}>
            <div>
              <strong>{n.title}</strong>
              <p>{n.body}</p>
              <small className="muted">{n.type} · {formatDate(n.created_at)}</small>
            </div>
            {!n.read_at && <button className="small-action" onClick={() => mark(n.id)}>Mark read</button>}
          </article>
        ))}
        {page && page.items.length === 0 && <p className="empty">You're all caught up.</p>}
      </div>
    </div>
  );
}
