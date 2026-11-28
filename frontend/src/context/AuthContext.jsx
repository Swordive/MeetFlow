import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, tokens } from "../api/client";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(Boolean(tokens.get()));

  // On first load, restore the session if we have tokens.
  useEffect(() => {
    if (!tokens.get()) return;
    api("/auth/me")
      .then(setUser)
      .catch(() => tokens.clear())
      .finally(() => setBooting(false));
  }, []);

  const login = useCallback(async (email, password) => {
    const pair = await api("/auth/login", { method: "POST", body: { email, password }, auth: false });
    tokens.set(pair);
    setUser(await api("/auth/me"));
  }, []);

  const logout = useCallback(async () => {
    const t = tokens.get();
    try {
      if (t?.refresh_token) await api("/auth/logout", { method: "POST", body: { refresh_token: t.refresh_token }, auth: false });
    } catch { /* logging out locally is enough */ }
    tokens.clear();
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, booting, login, logout }), [user, booting, login, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
