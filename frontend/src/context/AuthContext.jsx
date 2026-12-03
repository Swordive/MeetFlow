import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, tokens } from "../api/client";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(Boolean(tokens.get()));

  // On first load, restore the session if we have tokens.
  useEffect(() => {
    if (!tokens.get()) return;
    api("/auth/me").then(setUser).catch(() => tokens.clear()).finally(() => setBooting(false));
  }, []);

  // Save a token pair (from login, email approval or Google/Microsoft sign-in) and load the user.
  const finishLogin = useCallback(async (pair) => {
    tokens.set(pair);
    setUser(await api("/auth/me"));
  }, []);

  // Returns null when logged in. Returns { login_id, message } when the backend wants
  // the person to approve the login from an email first (LOGIN_EMAIL_APPROVAL=true).
  const login = useCallback(async (email, password) => {
    const data = await api("/auth/login", { method: "POST", body: { email, password }, auth: false });
    if (!data.access_token) return data;
    await finishLogin(data);
    return null;
  }, [finishLogin]);

  const logout = useCallback(async () => {
    const t = tokens.get();
    try {
      if (t?.refresh_token) await api("/auth/logout", { method: "POST", body: { refresh_token: t.refresh_token }, auth: false });
    } catch { /* logging out locally is enough */ }
    tokens.clear();
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, booting, login, logout, finishLogin }), [user, booting, login, logout, finishLogin]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
