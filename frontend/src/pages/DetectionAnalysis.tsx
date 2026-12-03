// AI Detection Analysis dashboard (docs/19): how X3D-M is performing and where it falls short, from stored data only.
import { useState } from "react";
import { motion } from "motion/react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { clock, Finding, frameUrl, Incident, Label, span } from "../api/fight";
import { CATEGORY_ICON, Icon, Skeleton } from "../components/fight";
import { useData } from "../state/useData";
import { Badge, PageHead } from "../components/ui";
import { CountUp, ease, Funnel, Item, PillTabs, Reveal, Swap, Window } from "../components/fx";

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
  if (!data) return <div className="page"><Skeleton h={60} /><div style={{ height: 16 }} /><Skeleton h={220} /><div style={{ height: 16 }} /><Skeleton h={320} /></div>;
  const t = data.totals;
  const link = (r: Row, extra = "") => `/cases/${r.case_id}/evidence/${r.evidence_id}${extra}`;
  const labelled = t.confirmed + t.rejected + t.missed_reported;
  const tiles: [number | undefined, string, string?][] = [
    [t.recordings_analysed, "recordings analysed"], [t.unreviewed, "incidents not yet reviewed", t.unreviewed ? "lead" : ""],
    [t.missed_reported, "missed fights reported", t.missed_reported ? "bad" : ""], [labelled, "items with an investigator label"],
  ];
  return <div className="page">
    <PageHead eyebrow="Model oversight · X3D-M" title={<>AI Detection <span className="grad-text">Analysis</span></>}
      sub="How the fight detector is performing on your cases, and where it falls short. Built from stored detector output and investigator decisions only."
      actions={<a className="btn" href="/api/detection-analysis/dataset?fmt=csv"><Icon name="download" sm />Export evaluation dataset</a>} />

    <Reveal className="an-hero" stagger={0.08}>
      <Item><Window title="Detection pipeline" right={<span className="mono faint">all recordings in your cases</span>}>
        <div style={{ padding: "10px 8px 6px" }}>
          <Funnel stages={[
            { label: "4-second stretches scored", value: t.windows ?? 0 },
            { label: "stretches scored 0.7 or more", value: t.high_windows ?? 0 },
            { label: "potential incidents raised", value: t.incidents ?? 0, tone: "lead", hint: "Neighbouring high stretches are merged into one incident." },
            { label: "confirmed by investigators", value: t.confirmed ?? 0, tone: "ok" },
          ]} />
          <div className="row" style={{ gap: 8, marginTop: 16, paddingLeft: 108 }}>
            <Badge value={`${t.rejected ?? 0} rejected`} tone="bad" /><Badge value={`${t.unreviewed ?? 0} awaiting review`} tone="warn" />
          </div>
        </div>
      </Window></Item>
      <Item><div className="an-tiles">
        {tiles.map(([n, l, tone]) => <div key={l} className={`count ${!n ? "zero" : tone || ""}`}><b><CountUp value={n ?? 0} /></b><span>{l}</span></div>)}
      </div></Item>
    </Reveal>

    <motion.div className="note-card" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.3, duration: 0.5, ease }}>
      <span className="ni"><Icon name="info" /></span>
      <div><b>Why there is no accuracy score</b>
        <p className="note" style={{ marginTop: 4 }}>{data.metrics_note} So far, {labelled} item{labelled === 1 ? " has" : "s have"} an investigator label.</p></div>
    </motion.div>

    <PillTabs id="an-tabs" label="Analysis sections" value={tab} onChange={setTab} items={[
      ["weak", "Where the detector struggles"], ["false", `False alarms (${data.false_alarms.length})`],
      ["missed", `Missed incidents (${data.missed.length})`], ["recs", `Recordings (${data.recordings.length})`]]} />

    <Swap k={tab}>
    {tab === "weak" && <div>
      <p className="note" style={{ marginBottom: 12, maxWidth: "80ch" }}>Recurring conditions the AI Detection Analyst found in footage the detector handled. A pattern counts as confirmed only when an investigator agreed with the analyst's observation; until then it is a suggestion.</p>
      {data.weaknesses.length === 0 ? <div className="hero-empty"><h2>No analysis yet</h2><p>No analysis has run yet on recordings in your cases.</p></div> :
        <Reveal className="pat-grid" stagger={0.06}>{data.weaknesses.map((w) => <Item key={w.category}><div className="card pat-card">
          <span className="glyph"><Icon name={CATEGORY_ICON[w.category] || "info"} /></span>
          <div style={{ minWidth: 0 }}>
            <div className="row" style={{ gap: 10 }}><h3 style={{ margin: 0, fontSize: 16 }}>{w.label}</h3><span className={`badge ${STATUS[w.status][1]}`}>{STATUS[w.status][0]}</span></div>
            <div className="small" style={{ margin: "4px 0 8px" }}>{w.recordings} recording{w.recordings === 1 ? "" : "s"} · {w.reviewed_cases} tied to an investigator decision · investigators agreed {w.confirmed}, rejected {w.rejected}</div>
            <p className="note" style={{ color: "var(--text)", opacity: .86, maxWidth: "72ch" }}>{w.examples[0]?.explanation}</p>
            <div className="row" style={{ marginTop: 10, gap: 8 }}>{w.examples.map((x) => <Link key={x.finding_id} className="thumb-chip" to={`/cases/${x.case_id}/evidence/${x.evidence_id}`} title={x.title}>
              <img src={frameUrl(x.recording_id, (x.start + x.end) / 2, 160)} alt="" />{span(x.start, x.end)}</Link>)}</div>
          </div>
          <div className="pat-n"><b>{w.findings}</b><span>findings</span></div>
        </div></Item>)}</Reveal>}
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
    </Swap>
  </div>;
}
