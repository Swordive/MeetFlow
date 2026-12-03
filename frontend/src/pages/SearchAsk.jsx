import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import Tabs from "../components/ui/Tabs";

const GROUPS = [["meetings", "Meetings"], ["transcript", "Transcript"], ["decisions", "Decisions"], ["tasks", "Tasks"]];

// Two tools in one page: plain-text search (GET /search) and plain-English questions (GET /search/ask).
export default function SearchAsk() {
  const [mode, setMode] = useState("search");
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError(""); setResult(null);
    try {
      setResult(mode === "search"
        ? await api("/search", { params: { q: text } })
        : await api("/search/ask", { params: { question: text } }));
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  const hit = (h) => (
    <Link key={h.id} className="data-row" to={h.meeting_id ? `/meetings/${h.meeting_id}` : "/tasks"}>
      <div><strong>{h.title}</strong><p className="muted">{h.snippet}</p><small>{h.meeting_title}{h.speaker_label ? ` · ${h.speaker_label}` : ""}</small></div>
    </Link>
  );

  return (
    <div className="page">
      <header className="page-head">
        <span className="label">WORKSPACE SEARCH</span>
        <h1 className="display title">Search.</h1>
        <p className="muted">Find moments, decisions and tasks across your meeting history.</p>
      </header>
      <Tabs value={mode} onChange={(v) => { setMode(v); setResult(null); }} tabs={[{ value: "search", label: "Find text" }, { value: "ask", label: "Ask a question" }]} />
      <form className="chat__form" onSubmit={submit}>
        <input value={text} minLength={mode === "search" ? 2 : 3} required onChange={(e) => setText(e.target.value)}
          placeholder={mode === "search" ? "Search meetings, transcripts, decisions, tasks" : "e.g. overdue tasks assigned to Rahul Verma"} />
        <button className="small-action" disabled={busy}>{busy ? "Searching…" : "Go"}</button>
      </form>
      {error && <p className="form-error">{error}</p>}

      {result && mode === "search" && (
        <>
          <p className="muted">{result.total} result{result.total === 1 ? "" : "s"} for “{result.query}”</p>
          {GROUPS.map(([key, label]) => result[key].length > 0 && <section key={key}><span className="label">{label}</span><div className="rows">{result[key].map(hit)}</div></section>)}
        </>
      )}

      {result && mode === "ask" && (
        <>
          <p className="muted">Understood as: {result.understood.join(" · ") || result.intent}</p>
          {result.notes.map((n) => <p key={n} className="muted">{n}</p>)}
          {result.ambiguous_assignee.length > 0 && (
            <p className="form-error">Several people match. Try the full name: {result.ambiguous_assignee.map((c) => c.full_name).join(", ")}</p>
          )}
          <div className="rows">
            {result.tasks.map((t) => <Link key={t.id} to="/tasks" className="data-row"><div><strong>{t.title}</strong><p className="muted">{t.assignee_name || "Unassigned"} · {t.status}</p></div></Link>)}
            {result.decisions.map((d) => <Link key={d.id} to={`/meetings/${d.meeting_id}`} className="data-row"><div><strong>{d.text}</strong><small>{d.kind}</small></div></Link>)}
            {result.meetings.map((m) => <Link key={m.id} to={`/meetings/${m.id}`} className="data-row"><strong>{m.title}</strong></Link>)}
            {result.total === 0 && <p className="empty">Nothing matched.</p>}
          </div>
        </>
      )}
    </div>
  );
}
