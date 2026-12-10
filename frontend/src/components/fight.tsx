// Fight-detection investigation components (Exhibit Bundle world, docs/19).
import { ReactNode, useState } from "react";
import { motion } from "motion/react";
import { api } from "../api/client";
import { CountUp, ease } from "./fx";
import { clock, DECISIONS, EV_LABEL, Finding, FightOverview, frameUrl, Incident, Label, span, STATE_LABEL } from "../api/fight";

// ---------------------------------------------------------------- icons (authored, one stroke weight)
const P: Record<string, ReactNode> = {
  play: <path d="M7 5.5v13l11-6.5z" />,
  pause: <><path d="M8 5v14" /><path d="M16 5v14" /></>,
  back: <><path d="M11 7l-5 5 5 5" /><path d="M18 7l-5 5 5 5" /></>,
  fwd: <><path d="M13 7l5 5-5 5" /><path d="M6 7l5 5-5 5" /></>,
  prevf: <><path d="M15 6l-6 6 6 6" /></>,
  nextf: <><path d="M9 6l6 6-6 6" /></>,
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  x: <><path d="M6 6l12 12" /><path d="M18 6L6 18" /></>,
  q: <><circle cx="12" cy="12" r="8.5" /><path d="M9.6 9.6a2.5 2.5 0 1 1 3.4 2.3c-.7.3-1 .8-1 1.5v.4" /><path d="M12 16.8v.2" /></>,
  eye: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" /><circle cx="12" cy="12" r="3" /></>,
  flag: <><path d="M5 21V4" /><path d="M5 4h11l-2 4 2 4H5" /></>,
  doc: <><path d="M7 3h7l5 5v13H7z" /><path d="M14 3v5h5" /><path d="M10 13h6M10 17h6" /></>,
  scan: <><path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3" /><path d="M8 12h8" /></>,
  crop: <><path d="M6 2v14a2 2 0 0 0 2 2h14" /><path d="M18 22V8a2 2 0 0 0-2-2H2" /></>,
  person: <><circle cx="12" cy="7" r="3.2" /><path d="M5.5 20.5a6.5 6.5 0 0 1 13 0" /></>,
  crowd: <><circle cx="8" cy="8" r="2.6" /><circle cx="16.5" cy="8" r="2.6" /><path d="M3 19a5 5 0 0 1 10 0M11.5 19a5 5 0 0 1 9.5-1.8" /></>,
  layers: <><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>,
  moon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />,
  blur: <><circle cx="12" cy="12" r="3" /><circle cx="12" cy="12" r="6.5" strokeDasharray="2 2.5" /><circle cx="12" cy="12" r="9.5" strokeDasharray="1 3" /></>,
  move: <><path d="M12 3v18M3 12h18" /><path d="M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" /></>,
  timer: <><circle cx="12" cy="13" r="8" /><path d="M12 9v4l2.5 2" /><path d="M9.5 2.5h5" /></>,
  run: <><circle cx="14" cy="4.5" r="2" /><path d="M10 21l2.5-6-3-2.5 1.5-5 4.5 3 3 .5" /><path d="M6.5 11.5l3-4" /><path d="M12.5 15l3.5 2.5V21" /></>,
  grid: <><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M4 10h16M10 4v16" /></>,
  activity: <path d="M3 12h4l3-7 4 14 3-7h4" />,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  download: <><path d="M12 4v11" /><path d="M7 10l5 5 5-5" /><path d="M5 20h14" /></>,
  info: <><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 8v.2" /></>,
  refresh: <><path d="M20 11a8 8 0 0 0-14.5-4.5L4 8" /><path d="M4 4v4h4" /><path d="M4 13a8 8 0 0 0 14.5 4.5L20 16" /><path d="M20 20v-4h-4" /></>,
};
export const Icon = ({ name, sm }: { name: keyof typeof P | string; sm?: boolean }) =>
  <svg className={`icon${sm ? " sm" : ""}`} viewBox="0 0 24 24" aria-hidden="true">{P[name] ?? P.info}</svg>;

export const CATEGORY_ICON: Record<string, string> = {
  outside_centre_crop: "crop", small_subjects: "person", occlusion: "layers", low_light: "moon", motion_blur: "blur",
  camera_motion: "move", brief_incident: "timer", crowded_scene: "crowd", resembles_fighting: "run", low_resolution: "grid",
  unflagged_activity: "activity", no_measured_cause: "q", visual_description: "eye", footage_profile: "scan",
};

// ---------------------------------------------------------------- overview counts
export function Counts({ c }: { c: FightOverview["counts"] }) {
  const items: [number, string, string][] = [
    [c.identified, c.identified === 1 ? "potential incident identified" : "potential incidents identified", "lead"],
    [c.awaiting_review, "awaiting investigator review", ""],
    [c.confirmed, "confirmed by investigator", "ok"],
    [c.rejected, c.rejected === 1 ? "alert rejected" : "alerts rejected", "bad"],
  ];
  return <div className="counts">{items.map(([n, l, tone]) =>
    <div key={l} className={`count ${n === 0 ? "zero" : tone}`}><b><CountUp value={n} /></b><span>{l}</span></div>)}</div>;
}

// ---------------------------------------------------------------- exhibit timeline
export function ExhibitTimeline({ ov, now, active, onPick, onSeek, onMissed }: {
  ov: FightOverview; now?: number; active?: number | null; onPick: (i: Incident) => void; onSeek?: (t: number) => void; onMissed?: (l: Label) => void;
}) {
  const dur = ov.recording.duration_s || Math.max(1, ...ov.windows.map((w) => w.end));
  const pct = (t: number) => `${Math.min(100, Math.max(0, (t / dur) * 100))}%`;
  const thr = ov.thresholds.incident;
  // the detector's score per window, drawn as a soft area so the tabs read against the detector's reaction
  const pts = ov.windows.map((w) => `${((w.start + w.end) / 2 / dur) * 1000},${64 - w.score * 58}`).join(" ");
  const step = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800].find((x) => dur / x <= 8) || 3600;
  const ticks = Array.from({ length: Math.floor(dur / step) + 1 }, (_, k) => k * step).filter((t) => t === 0 || dur - t > dur * 0.06);
  return <section className="exhibit" aria-label="Whole-recording timeline">
    <div className="exhibit-top">
      <h2 style={{ margin: 0 }}>Whole recording</h2>
      <div className="legend">
        <span><i className="sw potential" />Potential fight</span><span><i className="sw under_review" />Under review</span>
        <span><i className="sw confirmed" />Confirmed</span><span><i className="sw rejected" />Rejected</span>
        <span><i className="sw uncertain" />Uncertain</span><span><i className="sw reported" />Reported missed</span>
      </div>
    </div>
    <div className="track">
      <div className="track-bed">
        {ov.windows.length > 0 && <svg viewBox="0 0 1000 64" preserveAspectRatio="none" aria-hidden="true">
          <motion.polygon className="score" points={`0,64 ${pts} 1000,64`} fill="url(#scoreGrad)" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.8 }} />
          <motion.polyline className="score-line" points={pts} initial={{ pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 1.3, ease }} />
          <line className="thr" x1="0" x2="1000" y1={64 - thr * 58} y2={64 - thr * 58} />
        </svg>}
        {onSeek && <div className="track-hit" onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); onSeek(((e.clientX - r.left) / r.width) * dur); }}
          title="Click to move the video here" />}
      </div>
      {ov.missed_reports.map((m) => <button key={m.id} className="seg reported" style={{ left: pct(m.media_start), width: `max(10px, ${pct(m.media_end - m.media_start)})` }}
        onClick={() => onMissed?.(m)} aria-label={`Reported missed fight ${span(m.media_start, m.media_end)}`}>
        <span className="tab reported" style={{ left: 0 }}><Icon name="flag" sm /><span className="t">Reported {clock(m.media_start)}</span></span></button>)}
      {ov.incidents.map((i) => <button key={i.key} className={`seg ${i.state}${active === i.number ? " active" : ""}`}
        style={{ left: pct(i.start), width: `max(10px, ${pct(i.end - i.start)})` }} onClick={() => onPick(i)}
        aria-label={`Incident ${i.number}, ${span(i.start, i.end)}, ${i.indication.label}, ${STATE_LABEL[i.state]}`}>
        <span className={`tab ${i.state}`} style={{ left: 0 }}><span className="t">Incident {i.number}</span></span></button>)}
      {now !== undefined && <div className="playhead" style={{ left: pct(now) }} />}
    </div>
    <div className="ticks" style={{ position: "relative", height: 18, display: "block" }}>{ticks.map((t) =>
      <span key={t} style={{ position: "absolute", left: pct(t), transform: t === 0 ? "none" : "translateX(-50%)" }}>{clock(t)}</span>)}
      <span style={{ position: "absolute", right: 0 }}>{clock(dur)}</span></div>
  </section>;
}

// ---------------------------------------------------------------- incident card
const DESCRIBE: Record<string, string> = {
  strong: "The detector reacted strongly to this stretch of footage.",
  possible: "The detector reacted to this stretch, but not strongly.",
  low: "The detector reacted only weakly here.",
};
export function IncidentCard({ i, recId, active, onView, onSeek }: { i: Incident; recId: string; active?: boolean; onView: () => void; onSeek: () => void }) {
  return <motion.article className={`inc${active ? " active" : ""}`} initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, amount: 0.3 }} transition={{ duration: 0.45, ease }}>
    <button className="inc-still hud-lite" style={{ padding: 0, border: 0 }} onClick={onSeek} aria-label={`Play incident ${i.number} in the player`}>
      <img src={frameUrl(recId, i.peak_start + 2, 432)} alt={`Still from incident ${i.number} at ${clock(i.peak_start + 2)}`} loading="lazy" />
      <span className={`num-tab ${i.state}`}>INCIDENT {i.number}</span>
      <span className="still-time">{clock(i.peak_start + 2)}</span>
    </button>
    <div className="inc-body">
      <div className="inc-time">{span(i.start, i.end)} · {i.duration < 60 ? `${Math.round(i.duration)} seconds` : `${Math.round(i.duration / 60)} min`}</div>
      <div className={`inc-level ${i.indication.level}`}>{i.indication.label}</div>
      <div className="inc-desc">{DESCRIBE[i.indication.level]} Highest detector score {i.peak.toFixed(2)}
        <span className="scorebar" style={{ marginLeft: 10 }} aria-hidden="true"><i style={{ width: `${i.peak * 100}%` }} /></span></div>
      {i.corroboration && i.corroboration.rule !== "none" && !i.corroboration.passed && <div className="inc-desc">
        <span className="badge">Not corroborated</span> Not listed on Investigation results (rule {i.corroboration.rule}): {i.corroboration.observations.join("; ")}.
        It stays here for review and can still be confirmed.</div>}
      <div className="inc-foot">
        <span className={`state ${i.state}`}>{STATE_LABEL[i.state]}{i.review?.by ? <span className="small" style={{ fontWeight: 400 }}>&nbsp;· {i.review.by}</span> : null}</span>
        <button className="primary" onClick={onView}>View incident <Icon name="arrow" sm /></button>
      </div>
    </div>
  </motion.article>;
}

// ---------------------------------------------------------------- AI analyst findings
export function FindingCard({ f, recId, onSeek, onChanged, compact, vision }: { f: Finding; recId: string; onSeek: (t: number) => void; onChanged?: () => void; compact?: boolean; vision?: Finding }) {
  const [busy, setBusy] = useState(false);
  const [comment, setComment] = useState("");
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const decide = async (decision: string) => {
    setBusy(true); setErr(null);
    try { await api.post(`/api/analyst-findings/${f.id}/review`, { decision, comment: comment || null }); setOpen(false); setComment(""); onChanged?.(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const frames = (f.support.frames || []).slice(0, 3);
  const cur = f.investigator?.decision;
  return <div className="find">
    <div className="find-head">
      <div className="row" style={{ gap: 10, flexWrap: "nowrap", alignItems: "flex-start" }}>
        <span style={{ color: "var(--manila)", marginTop: 2 }}><Icon name={CATEGORY_ICON[f.category] || "info"} /></span>
        <div><div className="find-title">{f.title}</div><div className="small">{span(f.media_start, f.media_end)}</div></div>
      </div>
      <span className={`ev ${f.evidence_status}`}>{EV_LABEL[f.evidence_status]}</span>
    </div>
    <p>{f.explanation}</p>
    {f.support.vision?.visibility_issues?.length > 0 && <div className="small">Visibility notes from the vision model: {f.support.vision.visibility_issues.join(", ")}</div>}
    {!compact && frames.length > 0 && <div className="find-frames">{frames.map((t) =>
      <button key={t} onClick={() => onSeek(t)} aria-label={`Show frame at ${clock(t)}`}><img src={frameUrl(recId, t, 192)} alt="" loading="lazy" /><span>{clock(t)}</span></button>)}</div>}
    {vision && <div className="small" style={{ color: "#d8d2c6" }}><span className="ev ai_suggested" style={{ marginRight: 6 }}>AI-suggested</span>Vision model: {vision.explanation}</div>}
    {f.support.note && <div className="small">{f.support.note}</div>}
    <div className="small">{cur ? `${f.investigator?.by || "An investigator"} ${cur === "agree" ? "agreed with" : cur === "disagree" ? "rejected" : "was unsure about"} this observation.` : "Does this match what you see?"}</div>
    <div className="find-actions">
      <button className={cur === "agree" ? "on" : ""} disabled={busy} onClick={() => decide("agree")}><Icon name="check" sm />Agree</button>
      <button className={cur === "disagree" ? "on" : ""} disabled={busy} onClick={() => decide("disagree")}><Icon name="x" sm />Reject</button>
      <button className="ghost" disabled={busy} onClick={() => setOpen(!open)}>Add a note</button>
    </div>
    {open && <div className="row"><input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="What do you see instead? (optional)" style={{ flex: 1 }} />
      <button disabled={busy} onClick={() => decide("unsure")}>Save as unsure</button></div>}
    {err && <div className="err">{err}</div>}
  </div>;
}

// ---------------------------------------------------------------- investigator decision
export function DecisionPanel({ recId, inc, onSaved }: { recId: string; inc: Incident; onSaved: () => void }) {
  const [choice, setChoice] = useState<string | null>(inc.review?.decision ?? null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const changed = choice && (choice !== inc.review?.decision || comment.trim());
  const save = async () => {
    setBusy(true); setErr(null);
    try { await api.post(`/api/recordings/${recId}/fight-detection/reviews`, { run_id: inc.run_id, start: inc.start, end: inc.end, decision: choice, comment: comment || null }); setComment(""); onSaved(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return <div className="card">
    <div className="card-title"><h2>Your decision</h2>{inc.review && <span className={`state ${inc.state}`}>{STATE_LABEL[inc.state]}</span>}</div>
    <div className="decide" role="radiogroup" aria-label="Decision">
      {DECISIONS.map((d) => <button key={d.id} role="radio" aria-checked={choice === d.id} className={`${d.id}${choice === d.id ? " on" : ""}`} onClick={() => setChoice(d.id)}>
        <span><b style={{ display: "block", fontWeight: 600 }}>{d.label}</b><span className="small">{d.hint}</span></span></button>)}
    </div>
    <div className="row" style={{ marginTop: 10 }}>
      <button className={`ghost${choice === "under_review" ? " on" : ""}`} onClick={() => setChoice("under_review")}>Mark as under review</button>
    </div>
    <label className="f" style={{ marginTop: 10 }}>Comment (optional)
      <textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="What you saw, or why you decided this" /></label>
    <div className="row" style={{ marginTop: 12 }}>
      <button className="manila" disabled={!changed || busy} onClick={save}>{busy ? "Saving…" : "Save decision"}</button>
      {err && <span className="err">{err}</span>}
    </div>
    <p className="note" style={{ marginTop: 12 }}>Saving never changes the detector's original score. Every decision is kept, with your name and the time.</p>
    {inc.history.length > 0 && <details className="advanced" style={{ marginTop: 10 }}><summary>Decision history ({inc.history.length})</summary>
      {inc.history.slice().reverse().map((h) => <div key={h.id} className="small" style={{ padding: "6px 0", borderTop: "1px solid var(--line)" }}>
        <b style={{ color: "var(--text)" }}>{h.decision_label}</b> · {h.by} · {new Date(h.at).toLocaleString()}{h.comment ? <div>“{h.comment}”</div> : null}
        <div>Original detector score then: {h.model_snapshot.max_score.toFixed(2)}</div></div>)}</details>}
  </div>;
}

// ---------------------------------------------------------------- report a missed fight
export function MissedForm({ recId, now, duration, onSaved, onCancel }: { recId: string; now: number; duration: number; onSaved: () => void; onCancel: () => void }) {
  const [a, setA] = useState(Math.max(0, Math.floor(now)));
  const [b, setB] = useState(Math.min(duration || now + 8, Math.floor(now) + 8));
  const [comment, setComment] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true); setErr(null);
    try { await api.post(`/api/recordings/${recId}/fight-detection/missed`, { start: a, end: b, comment: comment || null }); onSaved(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  return <div className="card">
    <div className="card-title"><h2>Report a fight the system missed</h2></div>
    <p className="note">Mark when the fight happens. The AI Detection Analyst will then look at why the detector scored it low. Your report becomes part of the evaluation dataset; the detector itself is never retrained or changed.</p>
    <div className="row" style={{ marginTop: 12, flexWrap: "nowrap" }}>
      <label className="f" style={{ flex: 1 }}>Starts at (seconds)<input type="number" min={0} step={0.5} value={a} onChange={(e) => setA(+e.target.value)} /></label>
      <label className="f" style={{ flex: 1 }}>Ends at (seconds)<input type="number" min={0} step={0.5} value={b} onChange={(e) => setB(+e.target.value)} /></label>
    </div>
    <div className="small" style={{ marginTop: 6 }}>{span(a, b)} · use the player to find the moment, then adjust.</div>
    <label className="f" style={{ marginTop: 10 }}>What happens (optional)<textarea value={comment} onChange={(e) => setComment(e.target.value)} placeholder="e.g. two people exchange blows by the counter" /></label>
    <div className="row" style={{ marginTop: 12 }}>
      <button className="manila" disabled={busy || !(b > a)} onClick={save}><Icon name="flag" sm />{busy ? "Saving…" : "Report missed fight"}</button>
      <button className="ghost" onClick={onCancel}>Cancel</button>{err && <span className="err">{err}</span>}
    </div>
  </div>;
}

export function Skeleton({ h = 120 }: { h?: number }) { return <div className="skeleton" style={{ height: h }} aria-hidden="true" />; }
