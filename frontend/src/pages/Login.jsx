import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { API_BASE, api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import Orb from "../components/visual/Orb";
import Reveal, { MaskLine } from "../components/ui/Reveal";
import RoundButton from "../components/ui/RoundButton";

export default function Login() {
  const { user, booting, login, finishLogin } = useAuth();
  const PENDING_KEY = "meetflow.login.pending";
  const [authReady, setAuthReady] = useState(!booting);
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(() => {
    try {
      const saved = sessionStorage.getItem("meetflow.login.pending");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  }); // persisted so a route remount cannot lose an in-progress approval
  const [pollNotice, setPollNotice] = useState("");
  // Keep the approved token pair across a Login route remount. The tokens are
  // also stored by AuthContext, but this copy lets the login hand-off recover
  // without asking the user to enter credentials or approve the email again.
  const [recoveryPair, setRecoveryPair] = useState(() => {
    try {
      const saved = sessionStorage.getItem("meetflow.login.recovery");
      return saved ? JSON.parse(saved) : null;
    } catch {
      return null;
    }
  });
  const [retryRecovery, setRetryRecovery] = useState(0);
  const [finishing, setFinishing] = useState(false);
  const [mfa, setMfa] = useState(location.state?.mfaChallenge || null);
  const [mfaCode, setMfaCode] = useState("");

  // Remember when the initial AuthProvider restore has completed. This flag
  // stays ready while finishLogin temporarily toggles booting, so that its own
  // state update does not cancel the recovery effect mid-request.
  useEffect(() => {
    if (!booting) setAuthReady(true);
  }, [booting]);

  // Complete the approved login from one place. If the Login component was
  // remounted after approval, the sessionStorage copy restores this operation.
  // Let AuthProvider finish its initial token restoration first to avoid racing
  // two /auth/me requests on a fresh mount.
  useEffect(() => {
    if (!recoveryPair || !authReady || user) return undefined;
    let active = true;
    setFinishing(true);
    setError("");
    finishLogin(recoveryPair)
      .then(() => {
        if (!active) return;
        try { sessionStorage.removeItem("meetflow.login.recovery"); } catch {}
        setRecoveryPair(null);
        navigate(location.state?.from || "/", { replace: true });
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || "Approval succeeded, but MeetFlow could not finish loading your account. Please retry.");
      })
      .finally(() => {
        if (active) setFinishing(false);
      });
    return () => { active = false; };
  }, [recoveryPair, authReady, user, finishLogin, navigate, location.state?.from, retryRecovery]);

  // A restored authenticated user no longer needs the recovery copy.
  useEffect(() => {
    if (!user) return;
    try { sessionStorage.removeItem("meetflow.login.recovery"); } catch {}
  }, [user]);

  // Poll sequentially: setInterval could overlap slow claim requests and create
  // duplicate one-time claims. Brief socket resets are transient while approval is pending.
  useEffect(() => {
    if (!pending?.login_id) return undefined;
    let cancelled = false;
    let timer = null;
    let transientFailures = 0;

    const schedule = (delay) => {
      if (!cancelled) timer = window.setTimeout(checkApproval, delay);
    };

    const checkApproval = async () => {
      let pair;
      try {
        pair = await api("/auth/login/claim", {
          method: "POST",
          body: { login_id: pending.login_id },
          auth: false,
        });
      } catch (err) {
        if (cancelled) return;
        if (err.status === 409) {
          transientFailures = 0;
          setPollNotice("");
          schedule(3000);
          return;
        }
        if (err.status === 0 || err.status >= 500) {
          transientFailures += 1;
          setPollNotice("Connection interrupted. MeetFlow is retrying the approval check.");
          const delay = Math.min(3000 * (2 ** Math.min(transientFailures - 1, 2)), 12000);
          schedule(delay);
          return;
        }
        setPending(null);
        try { sessionStorage.removeItem(PENDING_KEY); } catch {}
        setPollNotice("");
        setError(err.message);
        return;
      }

      if (cancelled) return;
      setPollNotice("");
      // Persist approval before leaving the pending state. A route remount or
      // redirect race must not discard the only copy needed to finish sign-in.
      try {
        sessionStorage.setItem("meetflow.login.recovery", JSON.stringify(pair));
        sessionStorage.removeItem(PENDING_KEY);
      } catch {}
      setRecoveryPair(pair);
      setPending(null);
    };

    schedule(1200);
    return () => {
      cancelled = true;
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [pending?.login_id]);

  if (user) return <Navigate to={location.state?.from || "/"} replace />;
  if (booting && !recoveryPair) return <div className="loading-screen">Loading MeetFlow…</div>;

  async function onSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const waiting = await login(email.trim(), password);
      if (waiting?.mfa_required) setMfa(waiting);
      else if (waiting?.login_id) {
        const approval = { ...waiting, email: email.trim() };
        try { sessionStorage.setItem(PENDING_KEY, JSON.stringify(approval)); } catch {}
        setPollNotice("");
        setPending(approval);
      }
      else navigate(location.state?.from || "/", { replace: true });
    } catch (err) {
      setError(err.status === 0
        ? "MeetFlow lost its connection while signing in. Your password was not rejected; check that the backend is running and try again."
        : err.message);
    } finally {
      setBusy(false);
    }
  }

  async function onMfaSubmit(e) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const result = await api("/auth/login/2fa", { method: "POST", auth: false, body: { challenge_id: mfa.challenge_id, code: mfaCode.trim() } });
      setMfa(null); setMfaCode("");
      if (result.login_id) {
        const approval = { ...result, email: email.trim() };
        try { sessionStorage.setItem(PENDING_KEY, JSON.stringify(approval)); } catch {}
        setPollNotice("");
        setPending(approval);
      }
      else { await finishLogin(result); navigate(location.state?.from || "/", { replace: true }); }
    } catch (err) {
      setError(err.status === 0
        ? "The connection dropped while verifying your code. Check the backend and try again."
        : err.message);
    }
    finally { setBusy(false); }
  }

  return (
    <div className="login">
      <section className="login__art">
        <div className="login__logo"><span className="brand-mark" /><span>MeetFlow</span></div>
        <Orb className="orb" />
        <div className="login__art-copy">
          <h1 className="display title" style={{ position: "relative" }}>
            <MaskLine i={0}>From talk</MaskLine>
            <MaskLine i={1}>to done.</MaskLine>
          </h1>
          <div className="login__art-note"><span className="login__art-note-dot" /> MEETINGS / DECISIONS / FOLLOW-THROUGH</div>
        </div>
      </section>

      <section className="login__form">
        <Reveal i={2} className="login__heading">
          <span className="label">MEETFLOW WORKSPACE</span>
          <h2 className="display" style={{ fontSize: "var(--fs-48)" }}>Sign in.</h2>
          <p className="login__intro">Pick up where your conversations become clear next steps.</p>
        </Reveal>
        {recoveryPair ? (
          <Reveal i={3} className="login__pending">
            <span className="label">Approval confirmed</span>
            <h3 className="display login__pending-title">Finishing sign-in.</h3>
            <p className="muted">Your email approval is complete. MeetFlow is syncing your account session.</p>
            {error && <p className="form-error" role="alert">{error}</p>}
            <div><RoundButton type="button" disabled={finishing || booting} onClick={() => setRetryRecovery((value) => value + 1)}>{finishing || booting ? "Finishing sign in" : "Complete sign in"}</RoundButton></div>
          </Reveal>
        ) : pending ? (
          <Reveal i={3} className="login__pending">
            <span className="label">Sign-in approval</span>
            <h3 className="display login__pending-title">Check your inbox.</h3>
            <p>We sent an approval request to <strong>{pending.email || email}</strong>.</p>
            <p className="muted">Open the email, review the sign-in request and choose Approve. This page will finish signing you in automatically.</p>
            <div className="login__pending-status" role="status" aria-live="polite">
              <span className="login__pending-dot" /> Waiting for approval
            </div>
            {pollNotice && <p className="muted" role="status" aria-live="polite">{pollNotice}</p>}
            {error && <p className="form-error" role="alert">{error}</p>}
            <button type="button" className="text-button" onClick={() => { setPending(null); try { sessionStorage.removeItem(PENDING_KEY); } catch {} setError(""); }}>
              Use a different account
            </button>
          </Reveal>
        ) : mfa ? (
          <Reveal as="form" i={3} onSubmit={onMfaSubmit}>
            <p>{mfa.message || "Enter the code from your authenticator app."}</p>
            <label className="field"><span className="label">Authenticator or recovery code</span>
              <input inputMode="numeric" autoComplete="one-time-code" required minLength="6" maxLength="32" value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} /></label>
            <p className="muted">This challenge expires in about {Math.ceil((mfa.expires_in || 300) / 60)} minutes.</p>
            <p className="form-error" role="alert">{error}</p>
            <div><RoundButton type="submit" disabled={busy}>{busy ? "Verifying" : "Verify code"}</RoundButton></div>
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
