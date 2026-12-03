import { useCallback, useEffect, useState } from "react";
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
  const [ticket, setTicket] = useState("");
  const [sessionToken, setSessionToken] = useState("");
  const [mainJoin, setMainJoin] = useState(null);
  const [chat, setChat] = useState([]);
  const [chatText, setChatText] = useState("");
  const [breakoutName, setBreakoutName] = useState("");
  const [isBreakout, setIsBreakout] = useState(false);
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
        if (data.token) { setJoin(data); setMainJoin(data); setSessionToken(data.session_token || ticket); setTicket(""); }
      } catch (e) { setError(e.message); setTicket(""); }
    }, 3000);
    return () => clearInterval(t);
  }, [ticket]);

  async function enter(e) {
    e.preventDefault();
    setError("");
    try {
      const data = await api("/public/rooms/join", { method: "POST", auth: false, body: { token, display_name: name, accept_recording_notice: accepted } });
      if (data.token) { setJoin(data); setMainJoin(data); setSessionToken(data.session_token || ""); } else { setTicket(data.session_token); setSessionToken(data.session_token); }
    } catch (err) { setError(err.message); }
  }

  useEffect(() => {
    if (!join || !sessionToken) return undefined;
    const loadChat = () => api("/public/rooms/chat", { params: { ticket: sessionToken }, auth: false }).then(setChat).catch(() => {});
    loadChat(); const timer = setInterval(loadChat, 3000); return () => clearInterval(timer);
  }, [join, sessionToken]);

  const joinBreakout = useCallback(async (breakoutId, name) => {
    if (!sessionToken) return setError("The guest session has expired. Reopen the invite link to rejoin.");
    try {
      const data = await api("/public/rooms/breakouts/join", { method: "POST", auth: false, body: { ticket: sessionToken, breakout_id: breakoutId } });
      setBreakoutName(name || "Breakout room"); setIsBreakout(true); setJoin(data);
    } catch (e) { setError(e.message); }
  }, [sessionToken]);

  const sendChat = async (e) => {
    e.preventDefault(); if (!chatText.trim() || !sessionToken) return;
    try { await api("/public/rooms/chat", { method: "POST", auth: false, body: { ticket: sessionToken, text: chatText.trim() } }); setChatText(""); }
    catch (e) { setError(e.message); }
  };

  const returnToMain = useCallback(() => {
    if (mainJoin) { setJoin(mainJoin); setIsBreakout(false); setBreakoutName(""); }
    else setError("Reopen the meeting invite to return to the main room.");
  }, [mainJoin]);

  if (join) return <div className="page">
    {error && <p className="form-error" role="alert">{error}</p>}
    <LiveRoom join={join} isBreakout={isBreakout} onBreakoutAssigned={joinBreakout} onReturnToMain={isBreakout ? returnToMain : undefined} onLeave={() => setJoin(null)} />
    {isBreakout && breakoutName && <p className="muted">Current room: {breakoutName}</p>}
    <section><span className="label">Chat</span><div className="chat">{chat.map((m) => <p key={m.id}><strong>{m.display_name}</strong>{m.to_identity ? " (private)" : ""}: {m.text}</p>)}</div><form className="chat__form" onSubmit={sendChat}><input value={chatText} onChange={(e) => setChatText(e.target.value)} placeholder="Type a message" maxLength={4000} /><button className="small-action">Send</button></form></section>
  </div>;
  return (
    <div className="page">
      <header className="page-head">
        <span className="label">MEETFLOW GUEST ACCESS</span>
        <h1 className="display title">{preview ? preview.meeting_title : "Join meeting"}.</h1>
        <p className="muted">Review the session details and recording notice before joining.</p>
      </header>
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
