import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, setCsrf } from "../api/client";
import type { User } from "../api/types";

interface AuthState {
  user: User | null; loading: boolean;
  login: (u: string, p: string) => Promise<void>; logout: () => Promise<void>; refresh: () => Promise<void>;
}
const Ctx = createContext<AuthState>(null as unknown as AuthState);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const r = await api.get<{ user: User; csrf_token: string }>("/api/auth/me");
      setCsrf(r.csrf_token); setUser(r.user);
    } catch { setUser(null); } finally { setLoading(false); }
  }, []);

  useEffect(() => {
    refresh();
    const onUnauth = () => setUser(null);
    window.addEventListener("pip:unauthorised", onUnauth);
    return () => window.removeEventListener("pip:unauthorised", onUnauth);
  }, [refresh]);

  const login = async (username: string, password: string) => {
    const r = await api.post<{ user: User; csrf_token: string }>("/api/auth/login", { username, password });
    setCsrf(r.csrf_token); setUser(r.user);
  };
  const logout = async () => { try { await api.post("/api/auth/logout"); } finally { setUser(null); } };
  return <Ctx.Provider value={{ user, loading, login, logout, refresh }}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);
