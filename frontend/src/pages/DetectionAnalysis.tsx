// AI Detection Analysis dashboard (docs/19): how X3D-M is performing and where it falls short, from stored data only.
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { clock, Finding, frameUrl, Incident, Label, span } from "../api/fight";
import { CATEGORY_ICON, Icon, Skeleton } from "../components/fight";
import { useData } from "../state/useData";

type Row = { recording_id: string; evidence_id: string; case_id: string; evidence_number: string; name: string };
interface Overview {
  totals: Record<string, number>;
  weaknesses: { category: string; label: string; findings: number; recordings: number; reviewed_cases: number; confirmed: number; rejected: number; status: string;
    examples: { finding_id: string; recording_id: string; case_id: string; evidence_id: string; start: number; end: number; title: string; explanation: string; evidence_status: string; subject: string }[] }[];
  false_alarms: (Row & { incident: Incident; findings: Finding[] })[];
  missed: (Row & { report: Label; findings: Finding[] })[];
  recordings: (Row & { duration_s: number | null; incidents: number; missed: number; reviewed: number; analysed_at: string })[];
  metrics: null; metrics_note: string;
}

const STATUS: Record<string, [string, string]> = {
  confirmed_by_investigators: ["Confirmed by investigators", "ok"],
  linked_to_reviewed_cases: ["Seen in reviewed cases", "info"],
  ai_suggested: ["AI-suggested", "ai"],
};

export default function DetectionAnalysis() {
  const { data, error } = useData(() => api.get<Overview>("/api/detection-analysis/overview"), []);
  const [tab, setTab] = useState<"weak" | "false" | "missed" | "recs">("weak");
  if (error) return <div className="page"><div className="err">{error}</div></div>;
  if (!data) return <div className="page"><Skeleton h={60} /><div style={{ height: 16 }} /><Skeleton h={120} /><div style={{ height: 16 }} /><Skeleton h={320} /></div>;
  const t = data.totals;
  const link = (r: Row, extra = "") => `/cases/${r.case_id}/evidence/${r.evidence_id}${extra}`;
  const tiles: [number | undefined, string, string?][] = [
    [t.recordings_analysed, "recordings analysed"], [t.windows, "4-second stretches scored"], [t.high_windows, "stretches scored 0.7 or more"],
    [t.incidents, "potential incidents raised", "lead"], [t.confirmed, "confirmed by investigators", "ok"], [t.rejected, "alerts rejected", "bad"],
    [t.unreviewed, "incidents not yet reviewed"], [t.missed_reported, "missed fights reported"],
  ];
  return <div className="page">
    <div className="rec-head"><div><h1>AI Detection Analysis</h1>
      <div className="rec-meta"><span>How the X3D-M fight detector is performing on your cases, and where it falls short.</span></div></div>
      <div className="row"><a className="btn" href="/api/detection-analysis/dataset?fmt=csv"><Icon name="download" sm />Export evaluation dataset</a></div></div>

    <section aria-label="Detector activity" className="counts" style={{ gridTemplateColumns: "repeat(4, minmax(0, 1fr))" }}>
      {tiles.map(([n, l, tone]) => <div key={l} className={`count ${!n ? "zero" : tone || ""}`}><b>{n ?? 0}</b><span>{l}</span></div>)}
    </section>
    <div className="card" style={{ marginBottom: 16, display: "flex", gap: 14, alignItems: "flex-start" }}>
      <span style={{ color: "var(--manila)" }}><Icon name="info" /></span>
      <div><h3 style={{ marginBottom: 4 }}>Why there is no accuracy score</h3>
        <p className="note">{data.metrics_note} So far, {t.confirmed + t.rejected + t.missed_reported} item{t.confirmed + t.rejected + t.missed_reported === 1 ? " has" : "s have"} an investigator label.</p></div>
    </div>

    <nav className="tabs" aria-label="Analysis sections">
      <button className={tab === "weak" ? "active" : ""} onClick={() => setTab("weak")}>Where the detector struggles</button>
      <button className={tab === "false" ? "active" : ""} onClick={() => setTab("false")}>False alarms ({data.false_alarms.length})</button>
      <button className={tab === "missed" ? "active" : ""} onClick={() => setTab("missed")}>Missed incidents ({data.missed.length})</button>
      <button className={tab === "recs" ? "active" : ""} onClick={() => setTab("recs")}>Recordings ({data.recordings.length})</button>
    </nav>

    {tab === "weak" && <div className="card">
      <p className="note" style={{ marginBottom: 6 }}>Recurring conditions the AI Detection Analyst found in footage the detector handled. A pattern counts as confirmed only when an investigator agreed with the analyst's observation; until then it is a suggestion.</p>
      {data.weaknesses.length === 0 ? <div className="empty">No analysis has run yet on recordings in your cases.</div> :
        data.weaknesses.map((w) => <div key={w.category} className="pattern">
          <span className="glyph"><Icon name={CATEGORY_ICON[w.category] || "info"} /></span>
          <div>
            <div className="row" style={{ gap: 10 }}><h3 style={{ margin: 0, fontSize: 16 }}>{w.label}</h3><span className={`badge ${STATUS[w.status][1]}`}>{STATUS[w.status][0]}</span></div>
            <div className="small" style={{ margin: "4px 0 8px" }}>{w.recordings} recording{w.recordings === 1 ? "" : "s"} · {w.reviewed_cases} tied to an investigator decision · investigators agreed {w.confirmed}, rejected {w.rejected}</div>
            <p className="note" style={{ color: "#d8d2c6", maxWidth: "72ch" }}>{w.examples[0]?.explanation}</p>
            <div className="row" style={{ marginTop: 8 }}>{w.examples.map((x) => <Link key={x.finding_id} className="btn" to={`/cases/${x.case_id}/evidence/${x.evidence_id}`} title={x.title}>
              <img src={frameUrl(x.recording_id, (x.start + x.end) / 2, 160)} alt="" style={{ width: 54, height: 30, objectFit: "cover", borderRadius: 4 }} />{span(x.start, x.end)}</Link>)}</div>
          </div>
          <div className="pattern-n">{w.findings}<div className="small" style={{ fontWeight: 400 }}>times</div></div>
        </div>)}
    </div>}

    {tab === "false" && <div className="stack">
      {data.false_alarms.length === 0 ? <div className="hero-empty"><h2>No rejected alerts yet</h2><p>When an investigator marks a potential incident as “Not a fight”, it appears here with the analyst's explanation of what the detector may have confused with fighting.</p></div> :
        data.false_alarms.map((f) => <div key={f.incident.key} className="inc">
          <Link className="inc-still" to={link(f, `/incidents/${f.incident.number}`)}><img src={frameUrl(f.recording_id, f.incident.peak_start + 2, 432)} alt="" /><span className="num-tab rejected">INCIDENT {f.incident.number}</span></Link>
          <div className="inc-body">
            <div className="inc-time">{f.evidence_number} · {span(f.incident.start, f.incident.end)}</div>
            <div className="inc-level">Detector score {f.incident.peak.toFixed(2)}, rejected by investigator</div>
            {f.incident.review?.comment && <div className="inc-desc">“{f.incident.review.comment}” · {f.incident.review.by}</div>}
            {f.findings.filter((x) => x.category !== "visual_description").map((x) => <div key={x.id} className="small" style={{ marginTop: 4 }}><span className={`ev ${x.evidence_status}`}>{x.evidence_status === "measured" ? "Measured" : x.evidence_status === "ai_suggested" ? "AI-suggested" : "Not enough evidence"}</span> {x.explanation}</div>)}
            {f.findings.length === 0 && <div className="small">The analyst has not examined this rejection yet.</div>}
          </div></div>)}
    </div>}

    {tab === "missed" && <div className="stack">
      {data.missed.length === 0 ? <div className="hero-empty"><h2>No missed fights reported</h2><p>Investigators can report a fight the detector missed from any recording's Fight detection tab. Each report is examined by the analyst and added to the evaluation dataset. The detector is never retrained automatically.</p></div> :
        data.missed.map((m) => <div key={m.report.id} className="inc">
          <Link className="inc-still" to={link(m)}><img src={frameUrl(m.recording_id, (m.report.media_start + m.report.media_end) / 2, 432)} alt="" /><span className="num-tab under_review">REPORTED {clock(m.report.media_start)}</span></Link>
          <div className="inc-body">
            <div className="inc-time">{m.evidence_number} · {span(m.report.media_start, m.report.media_end)} · reported by {m.report.by}</div>
            <div className="inc-level">Detector's highest score {m.report.model_snapshot.max_score.toFixed(2)}</div>
            {m.report.comment && <div className="inc-desc">“{m.report.comment}”</div>}
            {m.findings.filter((x) => !["visual_description", "unflagged_activity"].includes(x.category)).map((x) => <div key={x.id} className="small" style={{ marginTop: 4 }}><span className={`ev ${x.evidence_status}`}>{x.evidence_status === "measured" ? "Measured" : x.evidence_status === "ai_suggested" ? "AI-suggested" : "Not enough evidence"}</span> <b style={{ color: "var(--text)" }}>{x.category_label}.</b> {x.explanation}</div>)}
            {m.findings.length === 0 && <div className="small">The analyst has not examined this report yet.</div>}
          </div></div>)}
    </div>}

    {tab === "recs" && <div className="card" style={{ padding: 0, overflow: "hidden" }}>
      {data.recordings.length === 0 ? <div className="empty">No recordings have been through fight detection yet.</div> :
        <table><thead><tr><th>Recording</th><th>Length</th><th>Potential incidents</th><th>Reviewed</th><th>Missed reported</th><th /></tr></thead><tbody>
          {data.recordings.map((r) => <tr key={r.recording_id}><td><b>{r.evidence_number}</b><div className="small" style={{ maxWidth: 420, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.name}</div></td>
            <td>{clock(r.duration_s)}</td><td>{r.incidents}</td><td>{r.reviewed} of {r.incidents}</td><td>{r.missed}</td>
            <td><Link className="btn" to={link(r)}>Open <Icon name="arrow" sm /></Link></td></tr>)}</tbody></table>}
    </div>}
  </div>;
}
