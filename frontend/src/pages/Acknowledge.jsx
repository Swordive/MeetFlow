import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { formatDate } from "../api/format";

// Public page for the one-click link in assignment emails: /acknowledge?token=TOKEN
export default function Acknowledge() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const [info, setInfo] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) return setError("This link is missing its token.");
    api("/public/acknowledge", { params: { token }, auth: false }).then(setInfo).catch((e) => setError(e.message));
  }, [token]);

  async function confirm() {
    setBusy(true);
    try { setInfo(await api("/public/acknowledge", { method: "POST", auth: false, body: { token } })); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  const task = info?.task;
  return (
    <div className="page">
      <header className="page-head">
        <span className="label">TASK CONFIRMATION</span>
        <h1 className="display title">Acknowledge task.</h1>
        <p className="muted">Review the assignment details and confirm whether you can take ownership.</p>
      </header>
      {error && <p className="form-error" role="alert">{error}</p>}
      {task && (
        <div className="form-panel">
          <strong>{task.title}</strong>
          <p className="muted">{task.meeting_title || "Meeting"} · {task.assignee_name} · Due {task.deadline_date ? formatDate(task.deadline_date) : task.deadline_raw || "no deadline"}</p>
          <p>{info.message}</p>
          {info.outcome === "can_acknowledge" && <button className="round-btn" disabled={busy} onClick={confirm}>{busy ? "Saving…" : "Yes, I'll take this"}</button>}
        </div>
      )}
    </div>
  );
}
