import { ReactNode } from "react";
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
    {(title || actions) && <div className="spread" style={{ marginBottom: 10, padding: flush ? "12px 14px 0" : 0 }}>
      {title ? <h2 style={{ margin: 0 }}>{title}</h2> : <span />}{actions}</div>}
    {children}
  </section>
);

export const PageHead = ({ title, sub, actions }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode }) => (
  <div className="page-head"><div><h1>{title}</h1>{sub && <div className="sub">{sub}</div>}</div>{actions && <div className="row">{actions}</div>}</div>
);

export const Loading = ({ error }: { error?: string | null }) =>
  error ? <div className="err">{error}</div> : <div className="empty">Loading…</div>;

export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

export const Hash = ({ value }: { value: string }) => (
  <code title={value} style={{ cursor: "copy" }} onClick={() => navigator.clipboard?.writeText(value)}>{value.slice(0, 12)}…{value.slice(-6)}</code>
);

export function Field({ label: l, children }: { label: string; children: ReactNode }) {
  return <label className="f">{l}{children}</label>;
}
