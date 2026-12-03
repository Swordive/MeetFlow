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

function textValue(value, fallback = "") {
  if (typeof value === "string" || typeof value === "number") return String(value);
  return fallback;
}

function safeArray(value) {
  return Array.isArray(value) ? value : [];
}

function responseItems(value) {
  if (Array.isArray(value)) return value;
  if (Array.isArray(value?.items)) return value.items;
  if (Array.isArray(value?.rows)) return value.rows;
  return [];
}

function pairValues(value, fallbackLabel = "Item") {
  if (Array.isArray(value)) return [textValue(value[0], fallbackLabel), textValue(value[1])];
  if (value && typeof value === "object") {
    return [
      textValue(value.label || value.kind || value.topic || value.title, fallbackLabel),
      textValue(value.text || value.summary || value.description),
    ];
  }
  return [fallbackLabel, textValue(value)];
}

function Minutes({ id, done }) {
  const { data: approval, error: approvalError, reload: reloadApproval } = useLoad(`/meetings/${id}/mom/approval`, done);
  const { data, error, reload } = useLoad(`/meetings/${id}/mom`, done);
  const [msg, setMsg] = useState("");
  const [reviewNote, setReviewNote] = useState("");
  const [revisionInstructions, setRevisionInstructions] = useState("");
  const [busy, setBusy] = useState("");
  const get = (format) => downloadFile(`/meetings/${id}/download?format=${format}`, `minutes.${format.toLowerCase()}`).catch((e) => setMsg(e.message));
  const downloadActions = ["PDF", "DOCX", "HTML"].map((format) => (
    <button key={format} className="small-action" onClick={() => get(format)}>Download {format}</button>
  ));

  async function review(action) {
    setBusy(action); setMsg("");
    try {
      if (action === "approve") await api(`/meetings/${id}/mom/approve`, { method: "POST", body: { note: reviewNote || null } });
      if (action === "reject") {
        if (!reviewNote.trim()) { setMsg("A rejection note is required."); return; }
        await api(`/meetings/${id}/mom/reject`, { method: "POST", body: { note: reviewNote.trim() } });
      }
      if (action === "revise") await api(`/meetings/${id}/mom/revise`, { method: "POST", body: { additional_instructions: revisionInstructions || null } });
      setReviewNote(""); setRevisionInstructions(""); setMsg(action === "revise" ? "Revision queued. Refresh the approval status to follow it." : `Minutes ${action}d.`);
      reloadApproval(); reload();
    } catch (e) { setMsg(e.message); }
    finally { setBusy(""); }
  }

  const state = approval?.status || data?.approval?.status;
  const rawMinutes = data?.minutes;
  const m = rawMinutes && typeof rawMinutes === "object" ? rawMinutes : null;
  const legacyMinutes = m?.legacy_snapshot_unavailable === true;
  const participants = safeArray(m?.participants).map((item) => textValue(item)).filter(Boolean);
  const topics = safeArray(m?.topics).map((item) => pairValues(item, "Topic"));
  const outcomes = safeArray(m?.other_outcomes).map((item) => pairValues(item, "Outcome"));
  const actions = safeArray(m?.actions);

  return (
    <div className="tab-body">
      <section className="manage-panel mom-approval">
        <div className="list-head"><span className="label">Minutes review</span><button className="text-button" onClick={() => { reloadApproval(); reload(); }}>Refresh status</button></div>
        {approval ? <>
          <p className={`status ${state === "APPROVED" ? "done" : state === "REJECTED" ? "failed" : "progress"}`}>Version {approval.version} · {state}</p>
          <p className="muted">Submitted {formatDate(approval.submitted_at)}{approval.reviewed_at ? ` · Reviewed ${formatDate(approval.reviewed_at)}` : " · Awaiting review"}{approval.admin_override ? " · Admin override" : ""}</p>
          {approval.review_note && <p>Review note: {approval.review_note}</p>}
          {approval.revision_status && approval.revision_status !== "NOT_REQUESTED" && <div className="revision-status"><strong>AI revision: {approval.revision_status}</strong>{approval.revision_generated_version && <p className="muted">Created version {approval.revision_generated_version} from version {approval.revision_of_version}.</p>}{approval.revision_summary && <p>{approval.revision_summary}</p>}{approval.revision_error && <p className="form-error">{approval.revision_error}</p>}{safeArray(approval.revision_changes).map((c, i) => <p className="muted" key={i}>{c?.field || c?.path || `Change ${i + 1}`}: {c?.summary || c?.reason || JSON.stringify(c)}</p>)}{safeArray(approval.revision_unresolved_points).map((point, i) => <p className="form-error" key={i}>Unresolved: {textValue(point)}</p>)}</div>}
          {state === "PENDING" && <div className="approval-actions"><p className="muted">Only the meeting creator, named organiser, or an administrator can approve or reject this version.</p><label className="field"><span className="label">Review note (optional for approval, required for rejection)</span><textarea rows="2" maxLength="2000" value={reviewNote} onChange={(e) => setReviewNote(e.target.value)}/></label><div className="action-row"><button className="small-action" disabled={!!busy} onClick={() => review("approve")}>{busy === "approve" ? "Approving…" : "Approve minutes"}</button><button className="small-action danger-action" disabled={!!busy || !reviewNote.trim()} onClick={() => review("reject")}>{busy === "reject" ? "Rejecting…" : "Reject with note"}</button></div></div>}
          {state === "REJECTED" && <div className="approval-actions"><p className="muted">Request an evidence-grounded revision. The rejection remains immutable and a successful revision creates a new pending version.</p><label className="field"><span className="label">Additional instructions (optional)</span><textarea rows="2" maxLength="2000" value={revisionInstructions} onChange={(e) => setRevisionInstructions(e.target.value)} placeholder="Clarify specific narrative points; locked tasks and decisions are not changed."/></label><button className="small-action" disabled={!!busy || approval.revision_status === "QUEUED" || approval.revision_status === "GENERATING"} onClick={() => review("revise")}>{busy === "revise" ? "Queueing…" : "Request AI revision"}</button></div>}
        </> : approvalError ? <p className="form-error">Minutes review status: {approvalError}</p> : <p className="muted">Loading minutes approval status…</p>}
      </section>

      {!done ? <p className="empty">Minutes appear once processing is complete.</p> : error ? <p className="form-error">{error.includes("409") ? "Minutes are not available to this account until the latest version is approved." : error}</p> : !data ? <p className="muted">Loading minutes…</p> : legacyMinutes ? (
        <section className="manage-panel legacy-minutes-notice">
          <span className="label">Earlier minutes format</span>
          <p>{textValue(m.message, "This meeting's minutes predate the current preview format.")}</p>
          <p className="muted">The original generated documents are still available below. This older record cannot be previewed in the structured minutes viewer.</p>
          <div className="action-row">{downloadActions}</div>
        </section>
      ) : !m ? (
        <section className="manage-panel"><span className="label">Minutes unavailable</span><p className="muted">The minutes response did not contain a readable snapshot. Refresh the status or download the generated document.</p><div className="action-row">{downloadActions}</div></section>
      ) : (
        <>
          <p className="muted">{textValue(m.date_text, "Date not specified")} · {textValue(m.duration_text, "Duration not specified")} · {participants.length ? participants.join(", ") : "Participants not specified"}</p>
          <section><span className="label">Summary</span><p>{textValue(m.summary, "No summary was included in this version.")}</p></section>
          <List title="Agenda" items={safeArray(m.agenda).map((item) => textValue(item, item?.title || item?.text || "")).filter(Boolean)} />
          {topics.length > 0 && <section><span className="label">Topics</span>{topics.map(([topic, summary], index) => <p key={`${topic}-${index}`}><strong>{topic}</strong>{summary ? `: ${summary}` : ""}</p>)}</section>}
          <List title="Decisions" items={safeArray(m.decisions).map((item) => textValue(item, item?.text || "")).filter(Boolean)} />
          <List title="Proposals and disagreements" items={outcomes.map(([label, value]) => `${label}: ${value}`)} />
          {actions.length > 0 && <section><span className="label">Action items</span><div className="rows">{actions.map((action, i) => <div className="data-row" key={action?.id || i}><div><strong>{textValue(action?.title, "Untitled action")}</strong><p className="muted">{textValue(action?.assignee, "Unassigned")} · {textValue(action?.deadline, "No deadline")} · {textValue(action?.priority, "Priority not set")}</p></div><small>{textValue(action?.status, "Status unavailable")}</small></div>)}</div></section>}
          <List title="Pending issues" items={safeArray(m.pending).map((item) => textValue(item, item?.text || "")).filter(Boolean)} />
          <p className="muted">Next meeting: {textValue(m.next_meeting, "Not specified")}</p>
          <div className="action-row">{downloadActions}</div>
        </>
      )}
      {msg && <p className={msg.includes("required") || msg.includes("403") || msg.includes("409") ? "form-error" : "muted"}>{msg}</p>}
    </div>
  );
}

function AnalysisFeedback({ meetingId, targetType, targetId }) {
  const [open, setOpen] = useState(false);
  const [feedbackType, setFeedbackType] = useState("WRONG");
  const [note, setNote] = useState("");
  const [correctedValue, setCorrectedValue] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault(); setBusy(true); setMessage("");
    try {
      await api(`/meetings/${meetingId}/analysis-feedback`, { method: "POST", body: { target_type: targetType, target_id: targetId, feedback_type: feedbackType, note: note || null, corrected_value: feedbackType === "CORRECTION" ? correctedValue : null } });
      setMessage("Feedback recorded."); setOpen(false);
    } catch (e) { setMessage(e.message); }
    finally { setBusy(false); }
  }
  return <div className="analysis-feedback"><button className="text-button" onClick={() => setOpen((v) => !v)}>{open ? "Close feedback" : "Report AI result"}</button>{open && <form className="inline-form" onSubmit={submit}><label className="field"><span className="label">Feedback type</span><select value={feedbackType} onChange={(e) => setFeedbackType(e.target.value)}><option value="WRONG">Incorrect item</option><option value="CORRECTION">Suggest correction</option></select></label>{feedbackType === "CORRECTION" && <label className="field"><span className="label">Corrected value</span><textarea rows="2" required value={correctedValue} onChange={(e) => setCorrectedValue(e.target.value)}/></label>}<label className="field"><span className="label">Note (optional)</span><input maxLength="2000" value={note} onChange={(e) => setNote(e.target.value)}/></label><button className="small-action" disabled={busy}>{busy ? "Sending…" : "Submit feedback"}</button></form>}{message && <small className="muted">{message}</small>}</div>;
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
  const items = responseItems(data);
  if (!items.length) return <p className="empty">No transcript yet. Process the recording first.</p>;
  return (
    <div className="tab-body">
      {msg && <p className="muted">{msg}</p>}
      {items.map((s, index) => (
        <div className="segment" key={s?.id || index}>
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
              <p>{s.text}{s.corrected_text != null && <small className="muted"> (corrected)</small>}</p>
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
  const items = responseItems(data);
  if (!items.length) return <p className="empty">No decisions recorded.</p>;
  return (
    <div className="rows">
      {items.map((d, index) => (
        <div className="data-row" key={d?.id || index}>
          <div>
            <small>{d.kind}</small>
            <p><strong>{d.text}</strong></p>
            {responseItems(d.evidence).map((e, index) => <p key={e.segment_id || index} className="muted">“{e.text}” — {e.speaker_label || "Unknown"} at {e.start_time != null ? clock(e.start_time) : "?"}</p>)}
          </div>
          {d.verification_status && d.verification_status !== "NOT_REQUIRED" && <small>{textValue(d.verification_status).replaceAll("_", " ")}</small>}
          <AnalysisFeedback meetingId={id} targetType="DECISION" targetId={d.id}/>
        </div>
      ))}
    </div>
  );
}

function MeetingTasks({ id }) {
  const { data, error } = useLoad(`/meetings/${id}/tasks`, true);
  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  const items = responseItems(data);
  if (!items.length) return <p className="empty">No tasks from this meeting.</p>;
  return (
    <div className="rows">
      {items.map((t, index) => (
        <div className="data-row" key={t?.id || index}>
          <div>
            <strong>{t.title}</strong>
            <p className="muted">{t.assignee_name || t.assignee_name_raw || "Unassigned"} · Due {t.deadline_date ? formatDate(t.deadline_date) : t.deadline_raw || "no deadline"}</p>
            <small>{textValue(t.priority, "Normal")} · {textValue(t.status, "Status unavailable").replaceAll("_", " ")}{t.is_overdue ? " · OVERDUE" : ""}</small>
            {t.clarification_reason && <p className="form-error">{t.clarification_reason}</p>}
            <AnalysisFeedback meetingId={id} targetType="TASK" targetId={t.id}/>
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
  useEffect(() => { if (canEdit) api("/employees", { params: { page: 1, page_size: 100 } }).then((p) => setPeople(responseItems(p))).catch(() => {}); }, [canEdit]);

  async function assign(label, employeeId) {
    try {
      await api(`/meetings/${id}/speakers`, { method: "PATCH", body: { mappings: [{ speaker_label: label, employee_id: employeeId || null }] } });
      setMsg(""); reload();
    } catch (e) { setMsg(e.message); }
  }

  if (error) return <p className="form-error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  const items = responseItems(data);
  if (!items.length) return <p className="empty">No speakers yet.</p>;
  return (
    <div className="rows">
      {msg && <p className="form-error">{msg}</p>}
      {items.map((s, index) => (
        <div className="data-row" key={s?.speaker_label || index}>
          <div>
            <strong>{s.speaker_label}</strong> <span className="muted">{s.employee_name || "Not identified"}</span>
            <p className="muted">{s.segment_count} lines · {clock(s.total_seconds)} speaking{s.needs_confirmation ? " · please confirm" : ""}</p>
          </div>
          {canEdit && (
            <select value={s.employee_id || ""} onChange={(e) => assign(s.speaker_label, e.target.value)}>
              <option value="">Unidentified</option>
              {people.map((p, index) => <option key={p?.id || index} value={p?.id || ""}>{p?.full_name || p?.email || "Employee"}</option>)}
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
