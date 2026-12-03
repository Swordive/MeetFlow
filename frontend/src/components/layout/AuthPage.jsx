// Shared layout for sign-up, verification and password recovery screens.
export default function AuthPage({ title, subtitle, children }) {
  return (
    <div className="auth-page">
      <header className="page-head">
        <span className="label">MEETFLOW ACCOUNT</span>
        <h1 className="display title">{title}</h1>
        {subtitle && <p className="muted">{subtitle}</p>}
      </header>
      {children}
    </div>
  );
}
