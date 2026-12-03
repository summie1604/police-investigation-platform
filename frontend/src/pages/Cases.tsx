import { FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { fmtTime, fromLocalInput } from "../api/format";
import type { Case } from "../api/types";
import { Badge, Empty, Field, Loading, PageHead, Panel, Search } from "../components/ui";
import { AnimatePresence, motion } from "motion/react";
import { ease, Glyph } from "../components/fx";
import { useData } from "../state/useData";
import { useAuth } from "../state/auth";

export default function Cases() {
  const { user } = useAuth();
  const [q, setQ] = useState(""); const [status, setStatus] = useState("");
  const [showNew, setShowNew] = useState(false);
  const { data, error } = useData(() => api.get<Case[]>("/api/cases", { q, status }), [q, status]);
  return (
    <div className="page">
      <PageHead eyebrow="Case management" title="Investigations" sub="Only cases you are assigned to are shown"
        actions={user?.role !== "admin" && <button className={showNew ? "" : "primary"} onClick={() => setShowNew(!showNew)}>{showNew ? "Cancel" : <><Glyph name="plus" sm />New investigation</>}</button>} />
      <AnimatePresence>{showNew && <motion.div key="new" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }} transition={{ duration: 0.4, ease }} style={{ overflow: "hidden" }}><NewCase /></motion.div>}</AnimatePresence>
      <div className="row" style={{ marginBottom: 12 }}>
        <Search placeholder="Search case number or title" value={q} onChange={setQ} />
        <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ maxWidth: 200 }}>
          <option value="">All statuses</option>{["open", "under_investigation", "pending_review", "closed", "archived"].map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
        </select>
      </div>
      <Panel flush>
        {!data ? <Loading error={error} /> : data.length ? <table><thead><tr><th>Case number</th><th>Title</th><th>Location</th><th>Incident</th><th>Status</th><th>My role</th><th>Evidence</th><th>To review</th></tr></thead><tbody>
          {data.map((c, i) => <motion.tr key={c.id} initial={{ opacity: 0, x: -8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.04, duration: 0.35, ease }}><td><Link className="mono" to={`/cases/${c.id}`}>{c.case_number}</Link></td><td>{c.title}</td><td className="muted">{c.incident_location || "—"}</td>
            <td className="faint">{c.incident_start ? fmtTime(c.incident_start) + (c.incident_time_approximate ? " (approx.)" : "") : "—"}</td>
            <td><Badge value={c.status} /></td><td>{c.my_role}</td><td className="num">{c.evidence_count}</td><td className="num">{c.pending_reviews ? <Badge value={String(c.pending_reviews)} tone="warn" /> : ""}</td></motion.tr>)}
        </tbody></table> : <Empty>No investigations match.</Empty>}
      </Panel>
    </div>
  );
}

function NewCase() {
  const nav = useNavigate();
  const [f, setF] = useState({ case_number: "", title: "", description: "", incident_location: "", incident_start: "", incident_end: "", incident_time_approximate: true });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string, v: any) => setF({ ...f, [k]: v });
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(null);
    try {
      const c = await api.post<Case>("/api/cases", { ...f, incident_start: fromLocalInput(f.incident_start), incident_end: fromLocalInput(f.incident_end), incident_location: f.incident_location || null });
      nav(`/cases/${c.id}`);
    } catch (x: any) { setErr(x.message); }
  };
  return (
    <form className="panel form" onSubmit={submit} style={{ marginBottom: 14 }}>
      <h2>New investigation</h2>
      <div className="grid g3">
        <Field label="Case number *"><input required value={f.case_number} onChange={(e) => set("case_number", e.target.value)} placeholder="e.g. 2026/CR/0412" /></Field>
        <Field label="Title *"><input required value={f.title} onChange={(e) => set("title", e.target.value)} /></Field>
        <Field label="Incident location"><input value={f.incident_location} onChange={(e) => set("incident_location", e.target.value)} /></Field>
        <Field label="Incident start (local time)"><input type="datetime-local" step="1" value={f.incident_start} onChange={(e) => set("incident_start", e.target.value)} /></Field>
        <Field label="Incident end (local time)"><input type="datetime-local" step="1" value={f.incident_end} onChange={(e) => set("incident_end", e.target.value)} /></Field>
        <label className="f">Time precision<select value={f.incident_time_approximate ? "1" : "0"} onChange={(e) => set("incident_time_approximate", e.target.value === "1")}><option value="1">Approximate</option><option value="0">Exact</option></select></label>
      </div>
      <Field label="Incident description"><textarea value={f.description} onChange={(e) => set("description", e.target.value)} /></Field>
      {err && <div className="err">{err}</div>}
      <div><button className="primary">Create investigation</button> <span className="faint">You will be the case lead. Created {fmtTime(new Date().toISOString())}.</span></div>
    </form>
  );
}
