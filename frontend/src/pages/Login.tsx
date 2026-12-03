import { FormEvent, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../state/auth";
import { Field, PageHead } from "../components/ui";

export default function Login() {
  const { login } = useAuth();
  // Dev server only: prefill from frontend/.env.development.local (git-ignored). Vite loads that file only
  // in `vite dev`, and import.meta.env.DEV is false in production builds, so nothing reaches a deployed bundle.
  const devUser = import.meta.env.DEV ? (import.meta.env.VITE_DEV_LOGIN_USER ?? "") : "";
  const devPass = import.meta.env.DEV ? (import.meta.env.VITE_DEV_LOGIN_PASSWORD ?? "") : "";
  const [u, setU] = useState(devUser); const [p, setP] = useState(devPass);
  const [err, setErr] = useState<string | null>(null); const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { await login(u, p); } catch (x: any) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <div className="login">
      <form className="panel form" onSubmit={submit}>
        <div><h1>Investigation Platform</h1><div className="faint" style={{ marginTop: 4 }}>Authorised personnel only. All access is logged.</div></div>
        <Field label="Username"><input autoFocus autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} /></Field>
        <Field label="Password"><input type="password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} /></Field>
        {err && <div className="err">{err}</div>}
        <button className="primary" disabled={busy || !u || !p}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

export function ChangePassword({ forced }: { forced?: boolean }) {
  const { refresh, logout } = useAuth();
  const [cur, setCur] = useState(""); const [n1, setN1] = useState(""); const [n2, setN2] = useState("");
  const [msg, setMsg] = useState<string | null>(null); const [err, setErr] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(null); setMsg(null);
    if (n1 !== n2) return setErr("New passwords do not match");
    try { await api.post("/api/auth/change-password", { current_password: cur, new_password: n1 }); setMsg("Password changed."); await refresh(); }
    catch (x: any) { setErr(x.message); }
  };
  const body = (
    <form className="panel form" onSubmit={submit} style={{ maxWidth: 420 }}>
      {forced && <div className="banner">You must set a new password before continuing.</div>}
      <Field label="Current password"><input type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></Field>
      <Field label="New password (12+ chars, 3 of: lower, upper, digit, symbol)"><input type="password" autoComplete="new-password" value={n1} onChange={(e) => setN1(e.target.value)} /></Field>
      <Field label="Repeat new password"><input type="password" autoComplete="new-password" value={n2} onChange={(e) => setN2(e.target.value)} /></Field>
      {err && <div className="err">{err}</div>}{msg && <div style={{ color: "var(--ok)" }}>{msg}</div>}
      <div className="row"><button className="primary">Change password</button>{forced && <button type="button" onClick={logout}>Sign out</button>}</div>
    </form>
  );
  return forced ? <div className="login">{body}</div> : <div className="page"><PageHead title="Account" />{body}</div>;
}
