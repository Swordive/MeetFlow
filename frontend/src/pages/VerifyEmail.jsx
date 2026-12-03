import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import AuthPage from "../components/layout/AuthPage";

// Enter the 6-digit code from the verification email.
export default function VerifyEmail() {
  const [params] = useSearchParams();
  const [email, setEmail] = useState(params.get("email") || "");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);

  async function verify(e) {
    e.preventDefault();
    setError(""); setMessage("");
    try { const out = await api("/auth/verify-email", { method: "POST", auth: false, body: { email: email.trim(), code } }); setMessage(out.message); setDone(true); }
    catch (err) { setError(err.message); }
  }
  async function resend() {
    setError(""); setMessage("");
    try { const out = await api("/auth/resend-verification", { method: "POST", auth: false, body: { email: email.trim() } }); setMessage(out.message); }
    catch (err) { setError(err.message); }
  }

  return (
    <AuthPage title="Verify email." subtitle="Confirm your email address to activate your account." >
      <form className="form-panel" onSubmit={verify}>
        <label className="field"><span className="label">Email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label className="field"><span className="label">6-digit code</span><input required minLength={6} inputMode="numeric" value={code} onChange={(e) => setCode(e.target.value)} /></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        {message && <p>{message}</p>}
        <div className="action-row">
          <button className="round-btn" disabled={done}>Verify</button>
          <button type="button" className="text-button" onClick={resend}>Send a new code</button>
        </div>
        {done && <Link to="/login">Go to sign in</Link>}
      </form>
    </AuthPage>
  );
}
