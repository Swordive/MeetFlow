import { useEffect, useRef, useState } from "react";
import { API_BASE, tokens } from "../../api/client";

function liveSocketUrl(meetingId) {
  const url = new URL(API_BASE, window.location.origin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.pathname = `${url.pathname.replace(/\/+$/, "")}/meetings/${meetingId}/live`;
  url.search = "";
  return url.toString();
}

const readableBytes = (value) => {
  if (!value) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const index = Math.min(Math.floor(Math.log(value) / Math.log(1024)), units.length - 1);
  return `${(value / (1024 ** index)).toFixed(index ? 1 : 0)} ${units[index]}`;
};

export default function LiveAudioCapture({ meeting, onRefresh }) {
  const [state, setState] = useState("idle");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [processOnEnd, setProcessOnEnd] = useState(true);
  const [bytes, setBytes] = useState(0);
  const [chunks, setChunks] = useState(0);
  const [inputLevel, setInputLevel] = useState(0);
  const audioContextRef = useRef(null);
  const meterFrameRef = useRef(null);
  const socketRef = useRef(null);
  const recorderRef = useRef(null);
  const streamRef = useRef(null);
  const sessionRef = useRef(null);
  const pendingRef = useRef([]);
  const chainRef = useRef(Promise.resolve());
  const readyRef = useRef(false);
  const finishingRef = useRef(false);
  const processRef = useRef(true);
  const modeRef = useRef("start");
  const mountedRef = useRef(true);
  const id = meeting.id;

  const canStart = !meeting.do_not_process && meeting.recording_consent_confirmed && !meeting.has_audio;
  const isRecording = state === "recording" || state === "disconnected";

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      readyRef.current = false;
      try { socketRef.current?.close(); } catch { /* already closed */ }
      try { recorderRef.current?.stop(); } catch { /* already stopped */ }
      streamRef.current?.getTracks().forEach((track) => track.stop());
      if (meterFrameRef.current !== null) cancelAnimationFrame(meterFrameRef.current);
      if (audioContextRef.current && audioContextRef.current.state !== "closed") {
        audioContextRef.current.close().catch(() => {});
      }
    };
  }, []);

  function stopAudioMeter() {
    if (meterFrameRef.current !== null) cancelAnimationFrame(meterFrameRef.current);
    meterFrameRef.current = null;
    const context = audioContextRef.current;
    audioContextRef.current = null;
    if (context && context.state !== "closed") context.close().catch(() => {});
    if (mountedRef.current) setInputLevel(0);
  }

  async function startAudioMeter(stream) {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return;
    try {
      const context = new Context();
      audioContextRef.current = context;
      const analyser = context.createAnalyser();
      analyser.fftSize = 256;
      const source = context.createMediaStreamSource(stream);
      source.connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      let frame = 0;
      await context.resume();
      const sample = () => {
        if (!mountedRef.current || audioContextRef.current !== context) return;
        analyser.getByteTimeDomainData(samples);
        let energy = 0;
        for (let index = 0; index < samples.length; index += 1) {
          const value = (samples[index] - 128) / 128;
          energy += value * value;
        }
        const rms = Math.sqrt(energy / samples.length);
        if (frame % 4 === 0) setInputLevel(Math.min(1, rms * 7));
        frame += 1;
        meterFrameRef.current = requestAnimationFrame(sample);
      };
      sample();
    } catch {
      // Recording itself remains available when the browser does not expose audio metering.
    }
  }

  function setStatus(next) {
    if (mountedRef.current) setState(next);
  }

  function flushPending() {
    const socket = socketRef.current;
    if (!socket || socket.readyState !== WebSocket.OPEN || !readyRef.current) return;
    while (pendingRef.current.length && socket.bufferedAmount < 4 * 1024 * 1024) {
      socket.send(pendingRef.current.shift());
    }
    if (finishingRef.current && pendingRef.current.length === 0) {
      socket.send(JSON.stringify({ type: "end", process: processRef.current }));
      finishingRef.current = false;
      setStatus("finishing");
    }
  }

  function connect(mode) {
    const socket = new WebSocket(liveSocketUrl(id));
    socket.binaryType = "arraybuffer";
    socketRef.current = socket;
    readyRef.current = false;
    modeRef.current = mode;
    setStatus("connecting");
    socket.onopen = () => {
      const accessToken = tokens.get()?.access_token;
      if (!accessToken) {
        setError("Your login has expired. Sign in again before recording.");
        socket.close();
        return;
      }
      socket.send(JSON.stringify({ type: "auth", token: accessToken }));
    };
    socket.onmessage = (event) => {
      let payload;
      try { payload = JSON.parse(event.data); } catch { return; }
      if (payload.type === "auth_ok") {
        const command = mode === "start"
          ? { type: "start", mime_type: recorderRef.current?.mimeType?.split(";")[0] || "audio/webm" }
          : { type: "resume", session_id: sessionRef.current };
        socket.send(JSON.stringify(command));
      } else if (payload.type === "started" || payload.type === "resumed") {
        sessionRef.current = payload.session_id;
        readyRef.current = true;
        setBytes(payload.bytes_received || 0);
        setChunks(payload.chunks_received || 0);
        setError("");
        setStatus("recording");
        if (payload.type === "started" && recorderRef.current?.state === "inactive") {
          try { recorderRef.current.start(1000); }
          catch (e) { setError(e.message); setStatus("error"); }
        }
        flushPending();
      } else if (payload.type === "ack") {
        setBytes(payload.bytes || 0);
        setChunks(payload.chunks || 0);
      } else if (payload.type === "ended") {
        modeRef.current = "done";
        readyRef.current = false;
        sessionRef.current = null;
        setBytes((current) => current || payload.bytes_received || 0);
        setStatus("done");
        setMessage(payload.queued ? "Recording saved and processing queued." : "Recording saved. You can process it from the meeting page.");
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        recorderRef.current = null;
        stopAudioMeter();
        socket.close();
        onRefresh?.();
      } else if (payload.type === "aborted") {
        modeRef.current = "aborted";
        readyRef.current = false;
        sessionRef.current = null;
        pendingRef.current = [];
        setStatus("idle");
        setMessage("Live recording discarded.");
        socket.close();
      } else if (payload.type === "error") {
        modeRef.current = "error";
        setError(payload.message || "Live recording failed.");
        setStatus("error");
        readyRef.current = false;
        streamRef.current?.getTracks().forEach((track) => track.stop());
        stopAudioMeter();
      }
    };
    socket.onerror = () => {
      setError("Live recording connection interrupted. Reconnect to resume this session.");
      setStatus(sessionRef.current ? "disconnected" : "error");
    };
    socket.onclose = () => {
      readyRef.current = false;
      if (mountedRef.current && sessionRef.current && (recorderRef.current?.state === "recording" || finishingRef.current)) {
        setStatus("disconnected");
      } else if (mountedRef.current && mode === "start" && recorderRef.current?.state === "inactive" && modeRef.current !== "done" && modeRef.current !== "aborted") {
        streamRef.current?.getTracks().forEach((track) => track.stop());
        streamRef.current = null;
        stopAudioMeter();
        setStatus("error");
      }
    };
    return socket;
  }

  async function startRecording() {
    setError(""); setMessage(""); setBytes(0); setChunks(0); setInputLevel(0); pendingRef.current = [];
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setError("This browser does not support microphone recording. Use a recent version of Chrome or Edge.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      const supported = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/ogg", "audio/mp4"];
      const mimeType = supported.find((type) => MediaRecorder.isTypeSupported(type));
      if (!mimeType) throw new Error("This browser cannot record in a format supported by the server.");
      streamRef.current = stream;
      await startAudioMeter(stream);
      const recorder = new MediaRecorder(stream, { mimeType });
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => {
        if (!event.data?.size) return;
        chainRef.current = chainRef.current.then(async () => {
          const buffer = await event.data.arrayBuffer();
          const socket = socketRef.current;
          if (socket?.readyState === WebSocket.OPEN && readyRef.current && socket.bufferedAmount < 4 * 1024 * 1024) {
            socket.send(buffer);
          } else {
            pendingRef.current.push(buffer);
          }
          setBytes((value) => value + buffer.byteLength);
          setChunks((value) => value + 1);
        }).catch((e) => setError(e.message || "Could not queue the audio chunk."));
      };
      connect("start");
    } catch (e) {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      recorderRef.current = null;
      stopAudioMeter();
      setError(e.message || "Microphone access was not granted.");
      setStatus("error");
    }
  }

  function resumeRecording() {
    if (!sessionRef.current) {
      setError("No resumable live session is available in this page.");
      return;
    }
    setError("");
    connect("resume");
  }

  function stopRecording() {
    if (!recorderRef.current || recorderRef.current.state === "inactive") return;
    processRef.current = processOnEnd;
    finishingRef.current = true;
    recorderRef.current.onstop = () => {
      chainRef.current.then(() => {
        if (socketRef.current?.readyState === WebSocket.OPEN && readyRef.current) flushPending();
        else setStatus("disconnected");
      });
    };
    recorderRef.current.stop();
    setStatus("finishing");
  }

  function discardRecording() {
    if (!window.confirm("Discard this live recording? The captured audio will not be saved.")) return;
    try {
      if (recorderRef.current?.state !== "inactive") recorderRef.current?.stop();
      const socket = socketRef.current;
      if (socket?.readyState === WebSocket.OPEN && readyRef.current) socket.send(JSON.stringify({ type: "abort" }));
      else setError("The stream is disconnected. Reconnect first, then discard the session.");
      modeRef.current = "aborted";
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      recorderRef.current = null;
      stopAudioMeter();
      pendingRef.current = [];
    } catch (e) { setError(e.message); }
  }

  function finishAfterReconnect() {
    processRef.current = processOnEnd;
    finishingRef.current = true;
    flushPending();
  }

  return <section className="manage-panel live-capture-panel">
    <div><span className="label">Live audio capture · alternate recording path</span><p className="muted">Records this browser’s microphone directly to the backend in short chunks. Use this only when you are not recording through the LiveKit room. Do not run both paths for the same meeting.</p></div>
    {!canStart && state === "idle" && <p className="muted">{meeting.do_not_process ? "Recording is blocked because this meeting is marked do-not-process." : !meeting.recording_consent_confirmed ? "Confirm participant consent before starting a recording." : "A recording is already attached to this meeting."}</p>}
    <div className="live-capture-meta"><span className={`status ${state === "recording" ? "success" : state === "disconnected" || state === "error" ? "failed" : ""}`}>{({ idle: "Ready", connecting: "Connecting", recording: "Recording", disconnected: "Connection lost", finishing: "Saving recording", done: "Saved", error: "Needs attention" })[state] || state}</span><span className="muted">{readableBytes(bytes)} captured · {chunks} chunks</span><span className={`live-capture-meter${isRecording ? " is-active" : ""}`} role="img" aria-label={`Microphone input level ${Math.round(inputLevel * 100)} percent`}>{Array.from({ length: 8 }, (_, index) => <i key={index} style={{ height: `${3 + Math.max(.12, inputLevel * (0.72 + ((index % 4) * .09))) * 14}px` }} />)}</span></div>
    {(state === "idle" || state === "error") && <div className="action-row"><label className="check-field"><input type="checkbox" checked={processOnEnd} onChange={(e) => setProcessOnEnd(e.target.checked)} /> Queue AI processing when saved</label><button className="small-action" onClick={startRecording} disabled={!canStart}>Start microphone recording</button></div>}
    {state === "recording" && <div className="action-row"><button className="small-action" onClick={stopRecording}>Stop and save</button><button className="small-action danger-action" onClick={discardRecording}>Discard</button></div>}
    {(state === "disconnected" || (state === "finishing" && finishingRef.current)) && <div className="action-row"><button className="small-action" onClick={resumeRecording}>Reconnect / resume</button>{finishingRef.current && <button className="small-action" onClick={finishAfterReconnect}>Finish and save after reconnect</button>}</div>}
    {error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-note">{message}</p>}
    <p className="muted">Keep this page open until the recording is saved. If the connection drops, the in-page session can be resumed. Refreshing or closing the page loses the browser-side resume handle.</p>
  </section>;
}
