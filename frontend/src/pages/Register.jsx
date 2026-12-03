import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import AuthPage from "../components/layout/AuthPage";

// Create an account. The backend then emails a 6-digit code to verify the address.
export default function Register() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      await api("/auth/register", { method: "POST", auth: false, body: { email: email.trim(), password } });
      navigate(`/verify-email?email=${encodeURIComponent(email.trim())}`);
    } catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }

  return (
    <AuthPage title="Create account." subtitle="Set up your MeetFlow workspace account." >
      <form className="form-panel" onSubmit={submit}>
        <label className="field"><span className="label">Work email</span><input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label className="field"><span className="label">Password</span><input type="password" required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="round-btn" disabled={busy}>{busy ? "Creating…" : "Create account"}</button>
        <Link to="/login">Already have an account? Sign in</Link>
      </form>
    </AuthPage>
  );
}
