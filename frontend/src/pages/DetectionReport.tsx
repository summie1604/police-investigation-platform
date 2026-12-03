// Detection Analysis Report (docs/19): an immutable stored snapshot, readable on screen and exportable.
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import { clock } from "../api/fight";
import { Icon, Skeleton } from "../components/fight";
import { Hash } from "../components/ui";
import { useData } from "../state/useData";

export default function DetectionReport() {
  const { id } = useParams();
  const { data: r, error } = useData(() => api.get<any>(`/api/detection-reports/${id}`), [id]);
  if (error) return <div className="page"><div className="err">{error}</div></div>;
  if (!r) return <div className="page"><Skeleton h={600} /></div>;
  const c = r.content;
  const rec = c["1_recording"], d = c["2_detector_summary"], miss = c["5_possible_missed"];
  return <div className="page report">
    <div className="crumbs"><Link to={`/cases/${rec.case_id}/evidence/${rec.evidence_id}?tab=fight`}>{rec.evidence_number} · Fight detection</Link><span aria-hidden="true">/</span><span>Report</span></div>
    <div className="rec-head"><div><div className="eyebrow">Detection analysis report</div><h1 style={{ marginTop: 10 }}>{c.title}</h1><div className="rec-meta"><span>Generated {new Date(c.generated_at).toLocaleString()} by {c.generated_by}</span></div></div>
      <div className="row"><a className="btn primary" href={`/api/detection-reports/${r.id}/pdf`}><Icon name="download" sm />Export PDF</a>
        <a className="btn" href={`/api/detection-reports/${r.id}/json`}><Icon name="download" sm />Export JSON</a></div></div>
    <div className="banner exp">{c.notice}</div>

    <section><h2>1. Recording overview</h2><dl className="kv">
      <dt>Evidence</dt><dd>{rec.evidence_number} · {rec.name}</dd><dt>Camera</dt><dd>{rec.camera || "unknown"}</dd>
      <dt>Duration</dt><dd>{clock(rec.duration_s)} · {rec.width}×{rec.height}</dd><dt>Original SHA-256</dt><dd><Hash value={rec.evidence_sha256} /></dd></dl></section>
    <section><h2>2. X3D-M detection summary</h2><p className="note" style={{ color: "var(--text)" }}>{d.windows} four-second stretches scored; {d.windows_at_or_above_threshold} reached the original threshold of {d.threshold}. Stretches within {d.grouping_s} s are grouped into one incident. {d.pipeline}.</p></section>
    <section><h2>3. Potential incidents identified</h2>
      {c["3_incidents"].length === 0 ? <p className="note">None.</p> : <table><thead><tr><th>#</th><th>Time</th><th>Indication</th><th>Highest score</th><th>Review state</th></tr></thead><tbody>
        {c["3_incidents"].map((i: any) => <tr key={i.number}><td>{i.number}</td><td>{clock(i.start)} – {clock(i.end)}</td><td>{i.indication}</td><td>{i.peak.toFixed(2)}</td><td>{i.state.replace("_", " ")}</td></tr>)}</tbody></table>}</section>
    <section><h2>4. Investigator feedback</h2>
      {c["4_investigator_feedback"].length === 0 ? <p className="note">No incident has been reviewed yet.</p> : c["4_investigator_feedback"].map((f: any) =>
        <p key={f.incident} className="note" style={{ color: "var(--text)" }}>Incident {f.incident}: <b>{f.decision}</b> by {f.by} ({new Date(f.at).toLocaleString()}). Original detector score {f.original_peak_score.toFixed(2)}.{f.comment ? ` “${f.comment}”` : ""}</p>)}</section>
    <section><h2>5. Possible missed incidents</h2>
      {miss.reported_by_investigators.map((m: any, k: number) => <p key={k} className="note" style={{ color: "var(--text)" }}>Reported by an investigator: {clock(m.start)} – {clock(m.end)}, detector's highest score {m.detector_max_score.toFixed(2)}.{m.comment ? ` “${m.comment}”` : ""}</p>)}
      {miss.high_activity_scored_low.map((m: any, k: number) => <p key={k} className="note">High activity scored low (not a confirmed miss): {clock(m.start)} – {clock(m.end)}. {m.explanation}</p>)}
      {miss.reported_by_investigators.length + miss.high_activity_scored_low.length === 0 && <p className="note">None reported or found.</p>}</section>
    <section><h2>6. False alarm analysis</h2>
      {c["6_false_alarms"].length === 0 ? <p className="note">No incident has been marked “not a fight”, so there is nothing to analyse.</p> : c["6_false_alarms"].map((f: any, k: number) =>
        <p key={k} className="note" style={{ color: "var(--text)" }}>{clock(f.start)} – {clock(f.end)} <span className="badge">{f.status}</span> {f.explanation}</p>)}</section>
    <section><h2>7. Recurring detection weaknesses</h2>
      {c["7_weaknesses"].length === 0 ? <p className="note">None identified.</p> : <table><thead><tr><th>Pattern</th><th>Occurrences</th><th>Evidence status</th><th>Investigator agreed</th></tr></thead><tbody>
        {c["7_weaknesses"].map((w: any) => <tr key={w.pattern}><td>{w.pattern}</td><td>{w.occurrences}</td><td>{w.status.join(", ")}</td><td>{w.investigator_agreed}</td></tr>)}</tbody></table>}</section>
    <section><h2>8. Evidence supporting each observation</h2>
      {c["8_evidence"].length === 0 ? <p className="note">No analysis has run yet.</p> : <table><thead><tr><th>Time</th><th>Observation</th><th>Status</th><th>Frames</th></tr></thead><tbody>
        {c["8_evidence"].map((e: any, k: number) => <tr key={k}><td style={{ whiteSpace: "nowrap" }}>{e.time}</td><td><b>{e.title}</b><div className="small">{e.statement}</div></td><td>{e.status}{e.investigator ? <div className="small">investigator: {e.investigator}</div> : null}</td><td className="small">{(e.frames || []).map((t: number) => clock(t)).join(", ")}</td></tr>)}</tbody></table>}</section>
    <section><h2>9. Recommendations for further testing</h2><ul>{c["9_recommendations"].map((x: string) => <li key={x} className="note" style={{ color: "var(--text)", marginBottom: 6 }}>{x}</li>)}</ul></section>
    <p className="small">Report {String(r.id).slice(0, 8)} · content SHA-256 <Hash value={r.content_sha256} /> · PDF SHA-256 <Hash value={r.pdf_sha256} /></p>
  </div>;
}
