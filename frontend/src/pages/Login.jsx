import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { API_BASE, api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import Orb from "../components/visual/Orb";
import Reveal, { MaskLine } from "../components/ui/Reveal";
import RoundButton from "../components/ui/RoundButton";

export default function Login() {
  const { user, login, finishLogin } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(null); // set when the login must be approved from an email

  // While waiting for the email approval, ask the backend every 3 seconds if it was approved.
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(async () => {
      try {
        const pair = await api("/auth/login/claim", { method: "POST", body: { login_id: pending.login_id }, auth: false });
        clearInterval(timer);
        await finishLogin(pair);
        navigate(location.state?.from || "/", { replace: true });
      } catch (err) {
        if (err.status !== 409) { clearInterval(timer); setPending(null); setError(err.message); } // 409 = not approved yet
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [pending]); // eslint-disable-line react-hooks/exhaustive-deps

  if (user) return <Navigate to={location.state?.from || "/"} replace />;

  async function onSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const waiting = await login(email.trim(), password);
      if (waiting) setPending(waiting);
      else navigate(location.state?.from || "/", { replace: true });
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <section className="login__art">
        <div className="login__logo"><span className="brand-mark" /><span>Homingo</span></div>
        <Orb className="orb" />
        <h1 className="display title" style={{ position: "relative" }}>
          <MaskLine i={0}>From talk</MaskLine>
          <MaskLine i={1}>to done.</MaskLine>
        </h1>
      </section>

      <section className="login__form">
        <Reveal i={2}><h2 className="display" style={{ fontSize: "var(--fs-48)" }}>Sign in.</h2></Reveal>
        {pending ? (
          <Reveal i={3}>
            <p>{pending.message}</p>
            <p className="muted">Open the email we just sent, press Approve, then come back here. This page continues by itself.</p>
          </Reveal>
        ) : (
          <>
            <Reveal as="form" i={3} onSubmit={onSubmit}>
              <label className="field"><span className="label">Email</span>
                <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></label>
              <label className="field"><span className="label">Password</span>
                <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></label>
              <p className="form-error" role="alert">{error}</p>
              <div><RoundButton type="submit" disabled={busy}>{busy ? "Signing in" : "Sign in"}</RoundButton></div>
            </Reveal>
            <Reveal i={4} className="auth-links">
              <a className="small-action" href={`${API_BASE}/auth/oauth/google/start`}>Continue with Google</a>
              <a className="small-action" href={`${API_BASE}/auth/oauth/microsoft/start`}>Continue with Microsoft</a>
            </Reveal>
            <Reveal i={5} className="auth-links">
              <Link to="/register">Create account</Link>
              <Link to="/forgot-password">Forgot password?</Link>
            </Reveal>
          </>
        )}
      </section>
    </div>
  );
}
