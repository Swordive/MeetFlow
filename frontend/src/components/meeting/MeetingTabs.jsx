import { useCallback, useEffect, useState } from "react";
import { api, downloadFile } from "../../api/client";
import { formatDate } from "../../api/format";
import { useAuth } from "../../context/AuthContext";
import Tabs from "../ui/Tabs";

const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

// Loads one endpoint when its tab opens, and shows loading / error / content.
function useLoad(path, enabled) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const reload = useCallback(() => {
    if (!enabled) return;
    api(path).then((d) => { setData(d); setError(""); }).catch((e) => setError(e.message));
  }, [path, enabled]);
  useEffect(reload, [reload]);
  return { data, error, reload, setData };
}

function List({ title, items }) {
  if (!items?.length) return null;
  return <section><span className="label">{title}</span><ul>{items.map((x, i) => <li key={i}>{x}</li>)}</ul></section>;
}

function Minutes({ id, done }) {
  const { data, error } = useLoad(`/meetings/${id}/mom`, done);
  const [msg, setMsg] = useState("");
  const get = (format) => downloadFile(`/meetings/${id}/download?format=${format}`, `minutes.${format.toLowerCase()}`).catch((e) => setMsg(e.message));
  if (!done) return <p className="empty">Minutes appear once processing is complete.</p>;
  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  const m = data.minutes;
  return (
    <div className="tab-body">
      <p className="muted">{m.date_text} · {m.duration_text} · {m.participants.join(", ")}</p>
      <section><span className="label">Summary</span><p>{m.summary}</p></section>
      <List title="Agenda" items={m.agenda} />
      {m.topics.length > 0 && <section><span className="label">Topics</span>{m.topics.map(([t, s]) => <p key={t}><strong>{t}</strong>{s ? `: ${s}` : ""}</p>)}</section>}
      <List title="Decisions" items={m.decisions} />
      <List title="Proposals and disagreements" items={m.other_outcomes.map(([l, t]) => `${l}: ${t}`)} />
      {m.actions.length > 0 && (
        <section><span className="label">Action items</span>
          <div className="rows">{m.actions.map((a, i) => (
            <div className="data-row" key={i}><div><strong>{a.title}</strong><p className="muted">{a.assignee} · {a.deadline} · {a.priority}</p></div><small>{a.status}</small></div>
          ))}</div>
        </section>
      )}
      <List title="Pending issues" items={m.pending} />
      <p className="muted">Next meeting: {m.next_meeting}</p>
      <div className="action-row">
        {["PDF", "DOCX", "HTML"].map((f) => <button key={f} className="small-action" onClick={() => get(f)}>Download {f}</button>)}
      </div>
      {msg && <p className="form-error">{msg}</p>}
    </div>
  );
}

function Transcript({ id, canEdit }) {
  const { data, error, reload } = useLoad(`/meetings/${id}/transcript?page_size=500`, true);
  const [editing, setEditing] = useState(null); // { id, text }
  const [msg, setMsg] = useState("");

  async function save(segment) {
    try {
      const out = await api(`/meetings/${id}/transcript/${segment.id}`, { method: "PATCH", body: { corrected_text: editing.text } });
      setMsg(out.message); setEditing(null); reload();
    } catch (e) { setMsg(e.message); }
  }
  async function revert(segment) {
    try { const out = await api(`/meetings/${id}/transcript/${segment.id}/correction`, { method: "DELETE" }); setMsg(out.message); reload(); }
    catch (e) { setMsg(e.message); }
  }

  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.items.length) return <p className="empty">No transcript yet. Process the recording first.</p>;
  return (
    <div className="tab-body">
      {msg && <p className="muted">{msg}</p>}
      {data.items.map((s) => (
        <div className="segment" key={s.id}>
          <span className="mono muted">{clock(s.start_time)}</span>
          <div>
            <strong>{s.speaker_label || "Unknown"}</strong>
            {editing?.id === s.id ? (
              <>
                <textarea rows="2" value={editing.text} onChange={(e) => setEditing({ id: s.id, text: e.target.value })} />
                <span className="live__buttons">
                  <button className="small-action" onClick={() => save(s)}>Save</button>
                  <button className="small-action" onClick={() => setEditing(null)}>Cancel</button>
                </span>
              </>
            ) : (
              <p>{s.text}{s.corrected_text !== null && <small className="muted"> (corrected)</small>}</p>
            )}
          </div>
          {canEdit && editing?.id !== s.id && (
            <span className="live__buttons">
              <button className="small-action" onClick={() => setEditing({ id: s.id, text: s.text })}>Edit</button>
              {s.corrected_text !== null && <button className="small-action" onClick={() => revert(s)}>Undo</button>}
            </span>
          )}
        </div>
      ))}
    </div>
  );
}

function Decisions({ id }) {
  const { data, error } = useLoad(`/meetings/${id}/decisions`, true);
  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.length) return <p className="empty">No decisions recorded.</p>;
  return (
    <div className="rows">
      {data.map((d) => (
        <div className="data-row" key={d.id}>
          <div>
            <small>{d.kind}</small>
            <p><strong>{d.text}</strong></p>
            {d.evidence.map((e) => <p key={e.segment_id} className="muted">“{e.text}” — {e.speaker_label || "Unknown"} at {e.start_time != null ? clock(e.start_time) : "?"}</p>)}
          </div>
          {d.verification_status !== "NOT_REQUIRED" && <small>{d.verification_status.replaceAll("_", " ")}</small>}
        </div>
      ))}
    </div>
  );
}

function MeetingTasks({ id }) {
  const { data, error } = useLoad(`/meetings/${id}/tasks`, true);
  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.length) return <p className="empty">No tasks from this meeting.</p>;
  return (
    <div className="rows">
      {data.map((t) => (
        <div className="data-row" key={t.id}>
          <div>
            <strong>{t.title}</strong>
            <p className="muted">{t.assignee_name || t.assignee_name_raw || "Unassigned"} · Due {t.deadline_date ? formatDate(t.deadline_date) : t.deadline_raw || "no deadline"}</p>
            <small>{t.priority} · {t.status}{t.is_overdue ? " · OVERDUE" : ""}</small>
            {t.clarification_reason && <p className="form-error">{t.clarification_reason}</p>}
          </div>
          <small>{t.confidence_band}</small>
        </div>
      ))}
    </div>
  );
}

function Speakers({ id, canEdit }) {
  const { data, error, reload } = useLoad(`/meetings/${id}/speakers`, true);
  const [people, setPeople] = useState([]);
  const [msg, setMsg] = useState("");
  useEffect(() => { if (canEdit) api("/employees", { params: { page: 1, page_size: 100 } }).then((p) => setPeople(p.items)).catch(() => {}); }, [canEdit]);

  async function assign(label, employeeId) {
    try {
      await api(`/meetings/${id}/speakers`, { method: "PATCH", body: { mappings: [{ speaker_label: label, employee_id: employeeId || null }] } });
      setMsg(""); reload();
    } catch (e) { setMsg(e.message); }
  }

  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.length) return <p className="empty">No speakers yet.</p>;
  return (
    <div className="rows">
      {msg && <p className="form-error">{msg}</p>}
      {data.map((s) => (
        <div className="data-row" key={s.speaker_label}>
          <div>
            <strong>{s.speaker_label}</strong> <span className="muted">{s.employee_name || "Not identified"}</span>
            <p className="muted">{s.segment_count} lines · {clock(s.total_seconds)} speaking{s.needs_confirmation ? " · please confirm" : ""}</p>
          </div>
          {canEdit && (
            <select value={s.employee_id || ""} onChange={(e) => assign(s.speaker_label, e.target.value)}>
              <option value="">Unidentified</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
            </select>
          )}
        </div>
      ))}
    </div>
  );
}

// Tabs shown under a meeting: minutes, transcript, decisions, tasks, speakers.
export default function MeetingTabs({ id, done }) {
  const { user } = useAuth();
  const canEdit = user && user.role !== "EMPLOYEE";
  const [tab, setTab] = useState("minutes");
  return (
    <section className="meeting-tabs">
      <Tabs value={tab} onChange={setTab} tabs={[
        { value: "minutes", label: "Minutes" }, { value: "transcript", label: "Transcript" },
        { value: "decisions", label: "Decisions" }, { value: "tasks", label: "Tasks" }, { value: "speakers", label: "Speakers" },
      ]} />
      {tab === "minutes" && <Minutes id={id} done={done} />}
      {tab === "transcript" && <Transcript id={id} canEdit={canEdit} />}
      {tab === "decisions" && <Decisions id={id} />}
      {tab === "tasks" && <MeetingTasks id={id} />}
      {tab === "speakers" && <Speakers id={id} canEdit={canEdit} />}
    </section>
  );
}
