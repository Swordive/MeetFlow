import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import AuthPage from "../components/layout/AuthPage";

// Two steps on one page: ask for a reset code, then type the code with a new password.
export default function ForgotPassword() {
  const [step, setStep] = useState(1);
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function send(e) {
    e.preventDefault();
    setError("");
    try { const out = await api("/auth/forgot-password", { method: "POST", auth: false, body: { email: email.trim() } }); setMessage(out.message); setStep(2); }
    catch (err) { setError(err.message); }
  }
  async function reset(e) {
    e.preventDefault();
    setError("");
    try { const out = await api("/auth/reset-password", { method: "POST", auth: false, body: { email: email.trim(), code, new_password: password } }); setMessage(out.message); setStep(3); }
    catch (err) { setError(err.message); }
  }

  return (
    <AuthPage title="Reset password." subtitle="Recover access to your MeetFlow account." >
      {step === 1 && (
        <form className="form-panel" onSubmit={send}>
          <label className="field"><span className="label">Email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="round-btn">Send reset code</button>
        </form>
      )}
      {step === 2 && (
        <form className="form-panel" onSubmit={reset}>
          <p>{message}</p>
          <label className="field"><span className="label">6-digit code</span><input required minLength={6} value={code} onChange={(e) => setCode(e.target.value)} /></label>
          <label className="field"><span className="label">New password</span><input type="password" required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="round-btn">Change password</button>
        </form>
      )}
      {step === 3 && <div className="form-panel"><p>{message}</p><Link to="/login">Go to sign in</Link></div>}
      {step < 3 && <Link to="/login">Back to sign in</Link>}
    </AuthPage>
  );
}
