import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { formatDate } from "../api/format";

// "What needs action next", most urgent first (GET /attention).
export default function Attention() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("/attention", { params: { limit: 100 } }).then(setData).catch((e) => setError(e.message)); }, []);

  // Where each item should take the person.
  const target = (i) => (i.meeting_id ? `/meetings/${i.meeting_id}` : i.task_id ? "/tasks" : null);

  return (
    <div className="page">
      <header className="page-head">
        <span className="label">FOLLOW-UP QUEUE</span>
        <h1 className="display title">Needs attention.</h1>
        <p className="muted">Work that needs a decision, clarification or owner.</p>
      </header>
      {error && <p className="form-error">{error}</p>}
      {data && (
        <p className="muted">{data.total} item{data.total === 1 ? "" : "s"} · {Object.entries(data.counts_by_kind).map(([k, n]) => `${k.replaceAll("_", " ").toLowerCase()}: ${n}`).join(" · ")}</p>
      )}
      <div className="rows">
        {data?.items.map((i, n) => {
          const to = target(i);
          const body = (
            <div>
              <span className={`severity severity--${i.severity}`}>{i.severity_label}</span>
              <strong> {i.title}</strong>
              {i.detail && <p className="muted">{i.detail}</p>}
              <small>{i.suggested_action}{i.since ? ` · since ${formatDate(i.since)}` : ""}</small>
            </div>
          );
          return to ? <Link key={n} to={to} className="data-row">{body}</Link> : <div key={n} className="data-row">{body}</div>;
        })}
        {data && data.items.length === 0 && <p className="empty">Nothing needs your attention.</p>}
      </div>
    </div>
  );
}
