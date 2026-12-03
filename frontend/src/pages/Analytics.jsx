import { useEffect, useState } from "react";
import { api } from "../api/client";

function Block({ label, value }) {
  return <div className="stat"><span className="stat__n">{value ?? "–"}</span><span className="label">{label}</span></div>;
}

// Manager/admin analytics (GET /dashboard/analytics).
export default function Analytics() {
  const [days, setDays] = useState(30);
  const [a, setA] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setError("");
    api("/dashboard/analytics", { params: { days } }).then(setA).catch((e) => setError(e.message));
  }, [days]);

  return (
    <div className="page">
      <header className="page-head page-head--row">
        <div className="page-heading">
          <span className="label">WORKSPACE INSIGHTS</span>
          <h1 className="display title">Analytics.</h1>
          <p className="muted">{a ? `Showing ${a.scope === "all" ? "the whole organisation" : "your team"}.` : "A clear view of meeting throughput, workload and follow-through."}</p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Time window">
          <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
        </select>
      </header>
      {error && <p className="form-error">{error}</p>}
      {a && (
        <>
          <section className="stats">
            <Block label="Meetings processed" value={`${a.meetings_processed}/${a.meetings_total}`} />
            <Block label="Tasks pending" value={a.tasks_pending} />
            <Block label="Overdue" value={a.tasks_overdue} />
            <Block label="Avg. completion (h)" value={a.average_completion_hours?.toFixed(1)} />
          </section>
          <section>
            <span className="label">Tasks by status</span>
            <div className="rows">{a.tasks_by_status.map((s) => <div className="data-row" key={s.key}><span>{s.key.replaceAll("_", " ")}</span><strong className="mono">{s.count}</strong></div>)}</div>
          </section>
          <section>
            <span className="label">People</span>
            <div className="rows">{a.per_employee.map((p) => <div className="data-row" key={p.employee_id}><strong>{p.name}</strong><span className="muted">{p.open} open · {p.overdue} overdue · {p.completed} done</span></div>)}</div>
          </section>
          <section>
            <span className="label">Departments</span>
            <div className="rows">{a.per_department.map((d) => <div className="data-row" key={d.department}><strong>{d.department}</strong><span className="muted">{d.open} open · {d.overdue} overdue · {d.completed} done</span></div>)}</div>
          </section>
          {a.processing_failures.length > 0 && (
            <section>
              <span className="label">Processing failures</span>
              <div className="rows">{a.processing_failures.map((f) => <div className="data-row" key={f.meeting_id}><div><strong>{f.title}</strong><p className="form-error">{f.failure_reason || "Unknown reason"}</p></div><small>{f.failed_stage}</small></div>)}</div>
            </section>
          )}
          {a.email && <p className="muted">E-mail: {a.email.sent} sent · {a.email.failed} failed · {a.email.pending} pending</p>}
        </>
      )}
    </div>
  );
}
