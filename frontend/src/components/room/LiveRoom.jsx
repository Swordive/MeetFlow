import { useEffect, useRef, useState } from "react";

// Connects to the LiveKit meeting server using the url + token that the join API returned.
// livekit-client is loaded only when someone actually joins, so the rest of the app stays light.
export default function LiveRoom({ join, onLeave }) {
  const stage = useRef(null);
  const roomRef = useRef(null);
  const [status, setStatus] = useState("Connecting…");
  const [mic, setMic] = useState(!join.start_muted);
  const [cam, setCam] = useState(false);
  const [caption, setCaption] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function connect() {
      try {
        const { Room, RoomEvent } = await import("livekit-client");
        const room = new Room();
        roomRef.current = room;
        const show = (track) => stage.current?.appendChild(track.attach());
        const hide = (track) => track.detach().forEach((el) => el.remove());
        room.on(RoomEvent.TrackSubscribed, show);
        room.on(RoomEvent.TrackUnsubscribed, hide);
        room.on(RoomEvent.LocalTrackPublished, (pub) => pub.kind === "video" && show(pub.track));
        room.on(RoomEvent.LocalTrackUnpublished, (pub) => pub.track && hide(pub.track));
        room.on(RoomEvent.Disconnected, () => setStatus("Disconnected"));
        // Live captions arrive on the data channel with topic "captions".
        room.on(RoomEvent.DataReceived, (payload, _from, _kind, topic) => {
          if (topic !== "captions") return;
          try {
            const msg = JSON.parse(new TextDecoder().decode(payload));
            setCaption(`${msg.name}: ${msg.text}`);
          } catch { /* ignore malformed captions */ }
        });
        await room.connect(join.url, join.token);
        if (cancelled) return room.disconnect();
        setStatus("Connected");
        await room.localParticipant.setMicrophoneEnabled(!join.start_muted);
      } catch (e) {
        setStatus(`Could not connect: ${e.message}`);
      }
    }
    connect();
    return () => { cancelled = true; roomRef.current?.disconnect(); };
  }, [join]);

  async function toggleMic() {
    try { await roomRef.current.localParticipant.setMicrophoneEnabled(!mic); setMic(!mic); } catch (e) { setStatus(e.message); }
  }
  async function toggleCam() {
    try { await roomRef.current.localParticipant.setCameraEnabled(!cam); setCam(!cam); } catch (e) { setStatus(e.message); }
  }

  return (
    <div className="live">
      <div className="live__bar">
        <span className="label">{status} · you are {join.display_name} ({join.role})</span>
        <span className="live__buttons">
          <button className="small-action" onClick={toggleMic}>{mic ? "Mute mic" : "Unmute mic"}</button>
          <button className="small-action" onClick={toggleCam}>{cam ? "Camera off" : "Camera on"}</button>
          <button className="small-action" onClick={onLeave}>Leave</button>
        </span>
      </div>
      {join.recording && join.recording_notice && <p className="muted">{join.recording_notice}</p>}
      <div className="live__stage" ref={stage} />
      {caption && <p className="live__caption">{caption}</p>}
    </div>
  );
}
