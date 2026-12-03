// Plain centred page used by the sign-up, verify and reset screens.
export default function AuthPage({ title, children }) {
  return (
    <div className="auth-page">
      <h1 className="display title">{title}</h1>
      {children}
    </div>
  );
}
