import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router-dom";
import { api, downloadFile } from "../api/client";
import LiveRoom from "../components/room/LiveRoom";

export default function Room() {
  const { id } = useParams();
  const location = useLocation();
  const base = `/meetings/${id}/room`;
  const [room, setRoom] = useState(null);
  const [join, setJoin] = useState(location.state?.instantJoin || null);
  const [waiting, setWaiting] = useState([]);
  const [chat, setChat] = useState([]);
  const [text, setText] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [invite, setInvite] = useState("");
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  const [recordings, setRecordings] = useState([]);
  const [attendance, setAttendance] = useState(null);
  const [breakouts, setBreakouts] = useState([]);
  const [breakoutCount, setBreakoutCount] = useState(2);
  const [breakoutAssign, setBreakoutAssign] = useState("AUTO");
  const [closeSeconds, setCloseSeconds] = useState(30);
  const [breakoutName, setBreakoutName] = useState("");
  const [isBreakout, setIsBreakout] = useState(false);
  const [busy, setBusy] = useState(false);

  const loadRoom = useCallback(async () => {
    try { setRoom(await api(base)); } catch (e) { setError(e.message); }
  }, [base]);

  const loadHostData = useCallback(async () => {
    if (!room?.can_manage) return;
    const [r, a, b] = await Promise.allSettled([
      api(`${base}/recordings`), api(`${base}/attendance`), api(`${base}/breakouts`),
    ]);
    if (r.status === "fulfilled") setRecordings(r.value);
    if (a.status === "fulfilled") setAttendance(a.value);
    if (b.status === "fulfilled") setBreakouts(b.value);
  }, [base, room?.can_manage]);

  useEffect(() => { loadRoom(); const t = setInterval(loadRoom, 5000); return () => clearInterval(t); }, [loadRoom]);
  useEffect(() => { loadHostData(); }, [loadHostData]);

  useEffect(() => {
    if (room?.can_manage && room.waiting_count > 0) api(`${base}/waiting`).then(setWaiting).catch(() => {});
    else setWaiting([]);
  }, [room, base]);

  useEffect(() => {
    if (!join) return undefined;
    const load = () => api(`${base}/chat`).then(setChat).catch(() => {});
    load(); const t = setInterval(load, 3000); return () => clearInterval(t);
  }, [join, base]);

  async function act(path, method = "POST", body = {}) {
    setError("");
    try {
      const out = await api(`${base}${path}`, { method, body });
      await loadRoom();
      if (room?.can_manage) await loadHostData();
      return out;
    } catch (e) { setError(e.message); return null; }
  }

  async function enter() {
    setError("");
    try {
      const data = await api(`${base}/join`, { method: "POST", body: { accept_recording_notice: accepted } });
      if (data.token) { setJoin(data); setAsking(false); setIsBreakout(false); }
      else setAsking(true);
    } catch (e) { setError(e.message); }
  }

  useEffect(() => {
    if (!asking) return undefined;
    const t = setInterval(enter, 4000); return () => clearInterval(t);
    // enter uses current consent state, intentionally refreshed when consent changes.
  }, [asking, accepted]); // eslint-disable-line react-hooks/exhaustive-deps

  async function start() { await act("/start", "POST", { accept_recording_notice: accepted }); }
  async function makeInvite() { const out = await act("/invites"); if (out) setInvite(out.invite_url); }
  async function send(e) { e.preventDefault(); if (!text.trim()) return; await act("/chat", "POST", { text }); setText(""); }

  const joinBreakout = useCallback(async (breakoutId, name = "Breakout room") => {
    setError("");
    try {
      const data = await api(`${base}/breakouts/${breakoutId}/join`, { method: "POST" });
      setBreakoutName(name); setIsBreakout(true); setJoin(data);
    } catch (e) { setError(e.message); }
  }, [base]);

  const handleBreakoutAssigned = useCallback((breakoutId, name) => { joinBreakout(breakoutId, name); }, [joinBreakout]);

  const returnToMain = useCallback(async () => {
    try {
      const data = await api(`${base}/join`, { method: "POST", body: { accept_recording_notice: true } });
      setJoin(data); setIsBreakout(false); setBreakoutName("");
    } catch (e) { setError(e.message); }
  }, [base]);

  async function createBreakouts(e) {
    e.preventDefault(); setBusy(true); setError("");
    try { const rows = await api(`${base}/breakouts`, { method: "POST", body: { count: Number(breakoutCount), assign: breakoutAssign } }); setBreakouts(rows); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function closeBreakouts() {
    if (!window.confirm(`Close breakout rooms and return everyone to the main room after ${closeSeconds} seconds?`)) return;
    const out = await act("/breakouts/close", "POST", { countdown_seconds: Number(closeSeconds) });
    if (out) await loadHostData();
  }

  async function moveMember(breakoutId, identity) {
    if (!identity) return;
    const out = await act(`/breakouts/${breakoutId}/members`, "PUT", { identity });
    if (out) setBreakouts(out);
  }

  if (!room) return <div className="page"><Link to={`/meetings/${id}`}>← Meeting</Link>{error ? <p className="form-error">{error}</p> : <p className="muted">Loading room…</p>}</div>;
  const needsNotice = room.recording && !accepted;
  const inBreakout = join && isBreakout;

  return (
    <div className="page">
      <Link to={`/meetings/${id}`}>← Meeting details</Link>
      <header className="page-head">
        <span className="label">LIVE SESSION</span>
        <h1 className="display title">Meeting room.</h1>
        <p className="muted">Manage the live session, participants, chat and room controls.</p>
      </header>
      {error && <p className="form-error" role="alert">{error}</p>}

      {join ? <><LiveRoom join={join} isBreakout={!!inBreakout} onBreakoutAssigned={handleBreakoutAssigned} onReturnToMain={inBreakout ? returnToMain : undefined} onLeave={() => { setJoin(null); setIsBreakout(false); }} />{inBreakout && breakoutName && <p className="muted">Current room: {breakoutName}</p>}</> : (
        <div className="form-panel">
          <span className="label">Room is {room.room_state.toLowerCase()}{room.locked ? " · locked" : ""} · {room.present_count} present</span>
          {room.recording && <label className="check-field"><input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />{room.recording_notice || "This meeting is recorded."} I understand.</label>}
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
          {room.participants.map((p) => <div className="data-row" key={p.identity}>
            <div><strong>{p.display_name}</strong><small>{p.role} · {p.present ? "in the room" : "not present"}</small></div>
            {room.can_manage && p.present && p.role !== "HOST" && <span className="live__buttons">
              <button className="small-action" onClick={() => act(`/participants/${p.identity}/mute`)}>Mute</button>
              <button className="small-action" onClick={() => act(`/participants/${p.identity}/role`, "PUT", { role: p.role === "COHOST" ? "PARTICIPANT" : "COHOST" })}>{p.role === "COHOST" ? "Remove co-host" : "Make co-host"}</button>
              <button className="small-action" onClick={() => act(`/participants/${p.identity}/remove`)}>Remove</button>
            </span>}
          </div>)}
          {room.participants.length === 0 && <p className="empty">Nobody has joined yet.</p>}
        </div>
      </section>

      {room.can_manage && <>
        <section className="form-panel room-host-panel">
          <span className="label">Host controls</span>
          <div className="action-row">
            <button className="small-action" onClick={() => act("/lock", "POST", { locked: !room.locked })}>{room.locked ? "Unlock room" : "Lock room"}</button>
            <button className="small-action" onClick={() => act("/mute-all")}>Mute all</button>
            <button className="small-action" onClick={() => act("/captions", "PUT", { enabled: !room.captions_enabled })}>{room.captions_enabled ? "Captions off" : "Captions on"}</button>
            <button className="small-action" onClick={makeInvite}>Create guest link</button>
            <button className="small-action" onClick={() => downloadFile(`${base}/chat/export`, `chat-${id}.txt`).catch((e) => setError(e.message))}>Export public chat</button>
            {room.room_state === "OPEN" && <button className="small-action danger-action" onClick={() => act("/end")}>End meeting</button>}
          </div>
          <label className="field"><span className="label">Waiting room</span><select value={room.waiting_room} onChange={(e) => act("/waiting-room", "PUT", { mode: e.target.value })}><option value="OFF">Off</option><option value="GUESTS">Guests wait</option><option value="EVERYONE">Everyone waits</option></select></label>
          {invite && <p className="mono invite-link">{invite}</p>}
          {waiting.length > 0 && <div><span className="label">Waiting to enter</span>{waiting.map((w) => <div className="data-row" key={w.identity}><strong>{w.display_name}{w.is_guest ? " (guest)" : ""}</strong><span className="live__buttons"><button className="small-action" onClick={() => act(`/waiting/${w.identity}/admit`)}>Admit</button><button className="small-action" onClick={() => act(`/waiting/${w.identity}/deny`)}>Deny</button></span></div>)}<button className="small-action" onClick={() => act("/waiting/admit-all")}>Admit all</button></div>}
        </section>

        <div className="two-panels">
          <section className="manage-panel"><div className="list-head"><span className="label">Breakout rooms</span><span className="muted">Not recorded</span></div>
            {breakouts.length === 0 ? <form className="inline-form" onSubmit={createBreakouts}>
              <label className="field"><span className="label">Number of rooms</span><input type="number" min="1" max="20" value={breakoutCount} onChange={(e) => setBreakoutCount(e.target.value)} /></label>
              <label className="field"><span className="label">Assignment</span><select value={breakoutAssign} onChange={(e) => setBreakoutAssign(e.target.value)}><option value="AUTO">Automatically distribute participants</option><option value="NONE">Create empty rooms</option></select></label>
              <button className="small-action" disabled={busy || room.room_state !== "OPEN"}>Open breakout rooms</button>
            </form> : <>
              <div className="rows">{breakouts.map((b) => <div className="breakout-row" key={b.id}><div><strong>{b.name}</strong><small>{b.state} · {b.members.length} assigned</small>{b.members.map((m) => <small key={m.identity}>{m.display_name || m.identity}</small>)}</div><div className="live__buttons"><button className="small-action" onClick={() => joinBreakout(b.id, b.name)}>Visit</button>{room.participants.some((p) => p.present && !b.members.some((m) => m.identity === p.identity) && !["HOST", "COHOST"].includes(p.role)) && <select aria-label={`Move participant to ${b.name}`} defaultValue="" onChange={(e) => moveMember(b.id, e.target.value)}><option value="">Move participant…</option>{room.participants.filter((p) => p.present && !b.members.some((m) => m.identity === p.identity) && !["HOST", "COHOST"].includes(p.role)).map((p) => <option key={p.identity} value={p.identity}>{p.display_name}</option>)}</select>}</div></div>)}</div>
              <div className="inline-form"><label className="field"><span className="label">Close countdown (seconds)</span><input type="number" min="0" max="300" value={closeSeconds} onChange={(e) => setCloseSeconds(e.target.value)} /></label><button className="small-action danger-action" onClick={closeBreakouts}>Close all breakouts</button></div>
            </>}
          </section>

          <section className="manage-panel"><div className="list-head"><span className="label">Attendance</span><span className="muted">{attendance?.attended_count ?? 0} attended</span></div>
            <button className="small-action" onClick={() => downloadFile(`${base}/attendance?format=csv`, `attendance-${id}.csv`).catch((e) => setError(e.message))}>Download CSV</button>
            {attendance?.rows?.length ? <div className="rows">{attendance.rows.map((r) => <div className="data-row" key={r.identity}><div><strong>{r.name}</strong><small>{r.role} · {r.attended ? `${Math.round(r.minutes_present)} min` : "No attendance"}</small></div><small>{r.first_joined_at ? new Date(r.first_joined_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) : "—"}</small></div>)}</div> : <p className="muted">Attendance records appear as participants join the room.</p>}
          </section>
        </div>

        <section className="manage-panel"><div className="list-head"><span className="label">Microphone recordings</span><span className="muted">Per-person capture status</span></div>
          <div className="rows">{recordings.map((r) => <div className="data-row" key={r.identity}><div><strong>{r.display_name || r.identity}</strong><small>{r.status}{r.duration_seconds ? ` · ${Math.round(r.duration_seconds)}s` : ""}{r.file ? " · file available" : ""}</small>{r.error && <p className="form-error">{r.error}</p>}</div><small>{r.started_at ? new Date(r.started_at).toLocaleString("en-IN") : "Not started"}</small></div>)}{recordings.length === 0 && <p className="muted">No recording tracks reported yet.</p>}</div>
        </section>
      </>}

      {join && <section><span className="label">Chat</span><div className="chat">{chat.map((m) => <p key={m.id}><strong>{m.display_name}</strong>{m.to_identity ? " (private)" : ""}: {m.text}</p>)}</div><form className="chat__form" onSubmit={send}><input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a message" maxLength={4000} /><button className="small-action">Send</button></form></section>}
    </div>
  );
}
