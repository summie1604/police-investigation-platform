import { FormEvent, useState } from "react";
import { api } from "../api/client";
import { useAuth } from "../state/auth";
import { Field, PageHead } from "../components/ui";
import { AnimatePresence, motion } from "motion/react";
import { ease, Glyph, Item, Reveal } from "../components/fx";

const ORBIT_CHIPS: [string, string, number, number][] = [
  ["Object", "detection", 50, 0], ["Multi-camera", "tracking", 100, 50], ["Evidence", "integrity", 50, 100], ["Timeline", "fusion", 0, 50],
];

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
      <Reveal className="login-copy" stagger={0.09}>
        <Item><span className="eyebrow">CCTV forensics · Restricted system</span></Item>
        <Item><h1>Every frame.<br /><span className="grad-text">Every fact.</span></h1></Item>
        <Item><p>Tamper-evident evidence, AI-assisted video analysis and a unified case timeline. The AI suggests leads. Investigators decide.</p></Item>
        <Item>
          <div className="trust">
            <span><Glyph name="shield" sm />SHA-256 sealed evidence</span>
            <span><Glyph name="lock" sm />Runs on your hardware</span>
            <span><Glyph name="report" sm />Hash-chained audit log</span>
          </div>
        </Item>
        <Item>
          <div className="orbit" aria-hidden="true">
            <div className="ring" /><div className="ring r2" /><div className="ring r3" />
            <div className="spin"><span className="sat" style={{ left: "calc(50% - 5px)", top: -5 }} /></div>
            <div className="spin rev"><span className="sat" style={{ left: -5, top: "calc(50% - 5px)", background: "var(--violet)", boxShadow: "0 0 14px var(--violet)" }} /></div>
            <div className="core"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" /><path d="M12 4 15 12M20 12 12 15M12 20 9 12M4 12 12 9" /></svg></div>
            {ORBIT_CHIPS.map(([a, b, x, y], i) => <motion.span key={a} className="chip-o" style={{ left: `${x}%`, top: `${y}%` }}
              initial={{ opacity: 0, scale: 0.8 }} animate={{ opacity: 1, scale: 1, y: [0, -6, 0] }}
              transition={{ opacity: { delay: 0.6 + i * 0.12 }, scale: { delay: 0.6 + i * 0.12 }, y: { duration: 4 + i, repeat: document.documentElement.dataset.perf === "lite" ? 0 : Infinity, ease: "easeInOut" } }}>
              <b>{a}</b> {b}</motion.span>)}
          </div>
        </Item>
      </Reveal>
      <motion.form className="login-form" onSubmit={submit} initial={{ opacity: 0, y: 24, scale: 0.97 }} animate={{ opacity: 1, y: 0, scale: 1 }} transition={{ duration: 0.7, ease, delay: 0.15 }}>
        <div>
          <h2>Sign in</h2>
          <div className="faint" style={{ marginTop: 6 }}>Authorised personnel only. All access is logged.</div>
        </div>
        <Field label="Username"><input autoFocus autoComplete="username" value={u} onChange={(e) => setU(e.target.value)} /></Field>
        <Field label="Password"><input type="password" autoComplete="current-password" value={p} onChange={(e) => setP(e.target.value)} /></Field>
        <AnimatePresence>{err && <motion.div className="err" initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: [0, -6, 6, -4, 4, 0] }} exit={{ opacity: 0 }}>{err}</motion.div>}</AnimatePresence>
        <button className="primary" style={{ justifyContent: "center", padding: "12px 16px" }} disabled={busy || !u || !p}>
          {busy ? "Signing in…" : <>Sign in <Glyph name="arrow" sm /></>}
        </button>
      </motion.form>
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
  return forced ? <div className="login" style={{ gridTemplateColumns: "1fr", justifyItems: "center" }}>{body}</div> : <div className="page"><PageHead title="Account" />{body}</div>;
}
