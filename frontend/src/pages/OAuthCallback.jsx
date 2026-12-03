import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../context/AuthContext";
import AuthPage from "../components/layout/AuthPage";

// Google/Microsoft sign-in can return tokens directly or require an authenticator code.
export default function OAuthCallback() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { finishLogin } = useAuth();
  const [error, setError] = useState("");
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const code = params.get("code");
    if (!code) return setError("The sign-in did not return a code.");
    api("/auth/oauth/exchange", { method: "POST", auth: false, body: { code } })
      .then(async (result) => {
        if (result?.mfa_required) {
          navigate("/login", { replace: true, state: { mfaChallenge: result } });
          return;
        }
        await finishLogin(result);
        navigate("/", { replace: true });
      })
      .catch((e) => setError(e.message));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return <AuthPage title="Signing in.">{error ? <><p className="form-error" role="alert">{error}</p><Link to="/login">Back to sign in</Link></> : <p className="muted">Finishing sign-in…</p>}</AuthPage>;
}
