import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import LiveRoom from "../components/room/LiveRoom";

// Native meeting room (backend Stage 8): lobby, join, host controls, waiting room and chat.
export default function Room() {
  const { id } = useParams();
  const base = `/meetings/${id}/room`;
  const [room, setRoom] = useState(null);
  const [join, setJoin] = useState(null);       // set once we hold a LiveKit token
  const [waiting, setWaiting] = useState([]);
  const [chat, setChat] = useState([]);
  const [text, setText] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [invite, setInvite] = useState("");
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);  // true while we wait to be admitted

  const loadRoom = useCallback(async () => {
    try { setRoom(await api(base)); } catch (e) { setError(e.message); }
  }, [base]);

  // Refresh the lobby every few seconds.
  useEffect(() => { loadRoom(); const t = setInterval(loadRoom, 5000); return () => clearInterval(t); }, [loadRoom]);

  // Hosts: load the waiting list whenever someone is waiting.
  useEffect(() => {
    if (room?.can_manage && room.waiting_count > 0) api(`${base}/waiting`).then(setWaiting).catch(() => {});
    else setWaiting([]);
  }, [room, base]);

  // Everyone inside: poll the chat.
  useEffect(() => {
    if (!join) return;
    const load = () => api(`${base}/chat`).then(setChat).catch(() => {});
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [join, base]);

  // Run any host action, then refresh the lobby.
  async function act(path, method = "POST", body = {}) {
    setError("");
    try { const out = await api(`${base}${path}`, { method, body }); await loadRoom(); return out; }
    catch (e) { setError(e.message); }
  }

  async function enter() {
    setError("");
    try {
      const data = await api(`${base}/join`, { method: "POST", body: { accept_recording_notice: accepted } });
      if (data.token) { setJoin(data); setAsking(false); } else setAsking(true);
    } catch (e) { setError(e.message); }
  }

  // Waiting room: ask again every few seconds until the host lets us in.
  useEffect(() => {
    if (!asking) return;
    const t = setInterval(enter, 4000);
    return () => clearInterval(t);
  }, [asking, accepted]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start() { await act("/start", "POST", { accept_recording_notice: accepted }); }
  async function makeInvite() { const out = await act("/invites"); if (out) setInvite(out.invite_url); }
  async function send(e) {
    e.preventDefault();
    if (!text.trim()) return;
    await act("/chat", "POST", { text });
    setText("");
  }

  if (!room) return <div className="page"><Link to={`/meetings/${id}`}>← Meeting</Link>{error ? <p className="form-error">{error}</p> : <p className="muted">Loading room…</p>}</div>;

  const needsNotice = room.recording && !accepted;
  return (
    <div className="page">
      <Link to={`/meetings/${id}`}>← Meeting details</Link>
      <h1 className="display title">Meeting room.</h1>
      {error && <p className="form-error" role="alert">{error}</p>}

      {join ? (
        <LiveRoom join={join} onLeave={() => setJoin(null)} />
      ) : (
        <div className="form-panel">
          <span className="label">Room is {room.room_state.toLowerCase()}{room.locked ? " · locked" : ""} · {room.present_count} present</span>
          {room.recording && (
            <label className="check-field">
              <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
              {room.recording_notice || "This meeting is recorded."} I understand.
            </label>
          )}
          {asking && <p className="muted">Waiting for the host to let you in…</p>}
          <div className="action-row">
            {room.room_state === "NONE" && room.can_manage && <button className="round-btn" disabled={needsNotice} onClick={start}>Start room</button>}
            {room.room_state === "OPEN" && <button className="round-btn" disabled={needsNotice || asking} onClick={enter}>Join room</button>}
            {room.room_state === "ENDED" && <p className="muted">This room has ended. Minutes and tasks appear on the meeting page after processing.</p>}
          </div>
        </div>
      )}

      <section>
        <span className="label">Participants</span>
        <div className="rows">
          {room.participants.map((p) => (
            <div className="data-row" key={p.identity}>
              <div><strong>{p.display_name}</strong><small> {p.role} · {p.present ? "in the room" : "not present"}</small></div>
              {room.can_manage && p.present && p.role !== "HOST" && (
                <span className="live__buttons">
                  <button className="small-action" onClick={() => act(`/participants/${p.identity}/mute`)}>Mute</button>
                  <button className="small-action" onClick={() => act(`/participants/${p.identity}/role`, "PUT", { role: p.role === "COHOST" ? "PARTICIPANT" : "COHOST" })}>{p.role === "COHOST" ? "Remove co-host" : "Make co-host"}</button>
                  <button className="small-action" onClick={() => act(`/participants/${p.identity}/remove`)}>Remove</button>
                </span>
              )}
            </div>
          ))}
          {room.participants.length === 0 && <p className="empty">Nobody has joined yet.</p>}
        </div>
      </section>

      {room.can_manage && (
        <section className="form-panel">
          <span className="label">Host controls</span>
          <div className="action-row" style={{ flexWrap: "wrap" }}>
            <button className="small-action" onClick={() => act("/lock", "POST", { locked: !room.locked })}>{room.locked ? "Unlock room" : "Lock room"}</button>
            <button className="small-action" onClick={() => act("/mute-all")}>Mute all</button>
            <button className="small-action" onClick={() => act("/captions", "PUT", { enabled: !room.captions_enabled })}>{room.captions_enabled ? "Captions off" : "Captions on"}</button>
            <button className="small-action" onClick={makeInvite}>Create guest link</button>
            {room.room_state === "OPEN" && <button className="small-action" onClick={() => act("/end")}>End meeting</button>}
          </div>
          <label className="field">
            <span className="label">Waiting room</span>
            <select value={room.waiting_room} onChange={(e) => act("/waiting-room", "PUT", { mode: e.target.value })}>
              <option value="OFF">Off</option><option value="GUESTS">Guests wait</option><option value="EVERYONE">Everyone waits</option>
            </select>
          </label>
          {invite && <p className="mono">{invite}</p>}
          {waiting.length > 0 && (
            <div>
              <span className="label">Waiting to enter</span>
              {waiting.map((w) => (
                <div className="data-row" key={w.identity}>
                  <strong>{w.display_name}{w.is_guest ? " (guest)" : ""}</strong>
                  <span className="live__buttons">
                    <button className="small-action" onClick={() => act(`/waiting/${w.identity}/admit`)}>Admit</button>
                    <button className="small-action" onClick={() => act(`/waiting/${w.identity}/deny`)}>Deny</button>
                  </span>
                </div>
              ))}
              <button className="small-action" onClick={() => act("/waiting/admit-all")}>Admit all</button>
            </div>
          )}
        </section>
      )}

      {join && (
        <section>
          <span className="label">Chat</span>
          <div className="chat">
            {chat.map((m) => <p key={m.id}><strong>{m.display_name}</strong>{m.to_identity ? " (private)" : ""}: {m.text}</p>)}
          </div>
          <form className="chat__form" onSubmit={send}>
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message" maxLength={4000} />
            <button className="small-action">Send</button>
          </form>
        </section>
      )}
    </div>
  );
}
