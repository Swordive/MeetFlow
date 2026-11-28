import { useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import Orb from "../components/visual/Orb";
import Reveal, { MaskLine } from "../components/ui/Reveal";
import RoundButton from "../components/ui/RoundButton";

export default function Login() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={location.state?.from || "/"} replace />;

  async function onSubmit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email.trim(), password);
      navigate(location.state?.from || "/", { replace: true });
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
        <Reveal as="form" i={3} onSubmit={onSubmit}>
          <label className="field">
            <span className="label">Email</span>
            <input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="field">
            <span className="label">Password</span>
            <input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <p className="form-error" role="alert">{error}</p>
          <div><RoundButton type="submit" disabled={busy}>{busy ? "Signing in" : "Sign in"}</RoundButton></div>
        </Reveal>
      </section>
    </div>
  );
}
