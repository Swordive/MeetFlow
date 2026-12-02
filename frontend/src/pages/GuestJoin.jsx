import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import LiveRoom from "../components/room/LiveRoom";

// Public page opened from a guest invite link: /join?invite=TOKEN (no account needed).
export default function GuestJoin() {
  const [params] = useSearchParams();
  const token = params.get("invite");
  const [preview, setPreview] = useState(null);
  const [name, setName] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [join, setJoin] = useState(null);
  const [ticket, setTicket] = useState("");   // session_token while we wait to be admitted
  const [error, setError] = useState("");

  useEffect(() => {
    if (!token) return setError("This invite link is missing its token.");
    api("/public/rooms/invite", { params: { token }, auth: false }).then(setPreview).catch((e) => setError(e.message));
  }, [token]);

  // Waiting room: check every few seconds whether the host has admitted us.
  useEffect(() => {
    if (!ticket) return;
    const t = setInterval(async () => {
      try {
        const data = await api("/public/rooms/wait", { params: { ticket }, auth: false });
        if (data.token) { setJoin(data); setTicket(""); }
      } catch (e) { setError(e.message); setTicket(""); }
    }, 3000);
    return () => clearInterval(t);
  }, [ticket]);

  async function enter(e) {
    e.preventDefault();
    setError("");
    try {
      const data = await api("/public/rooms/join", { method: "POST", auth: false, body: { token, display_name: name, accept_recording_notice: accepted } });
      if (data.token) setJoin(data); else setTicket(data.session_token);
    } catch (err) { setError(err.message); }
  }

  if (join) return <div className="page"><LiveRoom join={join} onLeave={() => setJoin(null)} /></div>;
  return (
    <div className="page">
      <h1 className="display title">{preview ? preview.meeting_title : "Join meeting"}.</h1>
      {error && <p className="form-error" role="alert">{error}</p>}
      {ticket && <p className="muted">Waiting for the host to let you in…</p>}
      {preview && !ticket && (
        <form className="form-panel" onSubmit={enter}>
          <p className="muted">Room is {preview.room_state.toLowerCase()}{preview.locked ? " and locked" : ""}.</p>
          <label className="field"><span className="label">Your name</span><input required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /></label>
          {preview.recording && (
            <label className="check-field"><input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />{preview.recording_notice || "This meeting is recorded."} I understand.</label>
          )}
          <button className="round-btn" disabled={!name.trim() || (preview.recording && !accepted) || preview.room_state !== "OPEN"}>Join meeting</button>
        </form>
      )}
    </div>
  );
}
