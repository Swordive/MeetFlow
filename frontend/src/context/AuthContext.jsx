import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api, tokens } from "../api/client";

const AuthContext = createContext(null);

const wait = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

async function loadCurrentUser() {
  let lastError;
  for (let attempt = 0; attempt < 8; attempt += 1) {
    try {
      return await api("/auth/me");
    } catch (error) {
      lastError = error;
      if (error.status === 401 || error.status === 403) {
        tokens.clear();
        throw error;
      }
      const transient = error.status === 0 || error.status >= 500;
      if (!transient || attempt === 7) throw error;
      await wait(Math.min(500 * (2 ** attempt), 4000));
    }
  }
  throw lastError;
}

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [booting, setBooting] = useState(Boolean(tokens.get()));

  // Restore a valid session. Transient socket resets must not erase saved tokens.
  useEffect(() => {
    if (!tokens.get()) return undefined;
    let active = true;
    loadCurrentUser()
      .then((profile) => { if (active) setUser(profile); })
      .catch((error) => {
        if (active && (error.status === 401 || error.status === 403)) tokens.clear();
      })
      .finally(() => { if (active) setBooting(false); });
    return () => { active = false; };
  }, []);

  const finishLogin = useCallback(async (pair) => {
    // Persist the tokens before loading the profile. If /auth/me briefly fails,
    // callers can retry this function with the same pair without another approval.
    if (!pair?.access_token || !pair?.refresh_token) {
      throw new Error("The sign-in response was incomplete. Please try signing in again.");
    }
    tokens.set(pair);
    setBooting(true);
    try {
      const profile = await loadCurrentUser();
      setUser(profile);
      return profile;
    } finally {
      setBooting(false);
    }
  }, []);

  const login = useCallback(async (email, password) => {
    const data = await api("/auth/login", { method: "POST", body: { email, password }, auth: false });
    if (!data.access_token) return data;
    await finishLogin(data);
    return null;
  }, [finishLogin]);

  const logout = useCallback(async () => {
    const current = tokens.get();
    try {
      if (current?.refresh_token) {
        await api("/auth/logout", { method: "POST", body: { refresh_token: current.refresh_token }, auth: false });
      }
    } catch { /* logging out locally is enough */ }
    tokens.clear();
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, booting, login, logout, finishLogin }), [user, booting, login, logout, finishLogin]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
