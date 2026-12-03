import { ReactNode } from "react";
import { motion } from "motion/react";
import { ease, Glyph } from "./fx";
import { label } from "../api/format";

const STATUS_TONE: Record<string, string> = {
  open: "info", under_investigation: "info", pending_review: "warn", closed: "ok", archived: "",
  ready: "info", stored: "", queued: "warn", processing: "warn", analysed: "ok", failed: "bad", invalid: "bad",
  pending: "warn", confirmed: "ok", rejected: "", flagged: "bad", succeeded: "ok", running: "warn", cancelled: "",
  online: "ok", offline: "bad", error: "bad", unknown: "", likely_same: "ok", not_same: "", uncertain: "warn", unreviewed: "warn",
  suspected: "ai", heuristic: "ai", rule: "info", manual: "info", rule_based: "info", investigator_reported: "info",
};

export const Badge = ({ value, tone }: { value: string; tone?: string }) =>
  <span className={`badge ${tone ?? STATUS_TONE[value] ?? ""}`}>{label(value)}</span>;

export const Panel = ({ title, actions, children, flush }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean }) => (
  <section className={`panel ${flush ? "flush" : ""}`}>
    {(title || actions) && <div className="spread" style={{ marginBottom: 10, padding: flush ? "18px 20px 2px" : 0 }}>
      {title ? <h2 style={{ margin: 0 }}>{title}</h2> : <span />}{actions}</div>}
    {children}
  </section>
);

export const PageHead = ({ title, sub, actions, eyebrow }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; eyebrow?: string }) => (
  <motion.div className="page-head" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, ease }}>
    <div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>
    {actions && <div className="row">{actions}</div>}
  </motion.div>
);

/** Search field with a leading icon. */
export const Search = ({ value, onChange, placeholder, width = 340 }: { value: string; onChange: (v: string) => void; placeholder: string; width?: number }) => (
  <div className="search" style={{ maxWidth: width, flex: 1 }}><Glyph name="search" sm />
    <input aria-label={placeholder} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} /></div>
);

export const Loading = ({ error }: { error?: string | null }) =>
  error ? <div className="err" style={{ padding: 16 }}>{error}</div>
    : <div style={{ display: "grid", gap: 10, padding: 16 }} aria-busy="true">{[0, 1, 2].map((i) => <div key={i} className="skeleton" style={{ height: 18, opacity: 1 - i * 0.25 }} />)}</div>;

export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

export const Hash = ({ value }: { value: string }) => (
  <code title={value} style={{ cursor: "copy" }} onClick={() => navigator.clipboard?.writeText(value)}>{value.slice(0, 12)}…{value.slice(-6)}</code>
);

export function Field({ label: l, children }: { label: string; children: ReactNode }) {
  return <label className="f">{l}{children}</label>;
}
