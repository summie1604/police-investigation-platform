// Experimental detectors tab (docs/20). Shown only when an administrator has switched at least one detector on.
// Each detector has its own section, data and review workflow; nothing here touches fight detection.
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { Evidence } from "../api/types";
import { clock, EV_LABEL, frameUrl, span } from "../api/fight";
import { Box, Detection, DETECTOR_DECISIONS, DETECTOR_META, DETECTOR_STATE, DetectorListItem, DetectorOverview, DetectorState } from "../api/detectors";
import { Icon, Skeleton } from "../components/fight";
import VideoPlayer, { PlayerHandle } from "../components/VideoPlayer";
import { useData } from "../state/useData";

export default function ExperimentalDetections({ ev, enabled }: { ev: Evidence; enabled: DetectorListItem[] }) {
  const rec = ev.recording!;
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const playable = ["original", "ready"].includes(rec.playback_status);
  const seek = (t: number) => { player.current?.seek(t); document.querySelector(".player")?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  return <div className="ws">
    <div className="stack">
      <div className="banner"><Icon name="info" sm />&nbsp;Experimental detectors, switched on by an administrator. They are not validated: every result is a pointer to footage, never a finding.</div>
      {playable ? <div className="card" style={{ padding: 12 }}>
        <VideoPlayer ref={player} src={`/api/recordings/${rec.id}/playback`} recordingId={rec.id} duration={rec.duration_s} showOverlay={false} hideScrub fps={rec.fps} onTime={setNow} />
        <div className="small" style={{ padding: "10px 4px 2px" }}>At {clock(now)} of {clock(rec.duration_s)}</div>
      </div> : <div className="banner">Preparing a browser-playable copy. The original file is not modified.</div>}
      {enabled.map((d) => <DetectorSection key={d.detector} detector={d.detector} ev={ev} onSeek={seek} />)}
    </div>
    <aside className="stack">
      {enabled.map((d) => <div className="card" key={d.detector}>
        <div className="card-title"><h2>{d.title}</h2></div>
        <p className="note">{d.summary}</p>
      </div>)}
    </aside>
  </div>;
}

function DetectorSection({ detector, ev, onSeek }: { detector: DetectorListItem["detector"]; ev: Evidence; onSeek: (t: number) => void }) {
  const rec = ev.recording!;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [started, setStarted] = useState(0);  // bumping it restarts polling after a run is queued
  const live = (o: DetectorOverview) => !!o.pending;
  const { data: ov, reload, error } = useData(() => api.get<DetectorOverview>(`/api/recordings/${rec.id}/experimental-detectors/${detector}`), [rec.id, detector, started], 3000, live);
  if (!ov) return error ? <div className="err">{error}</div> : <Skeleton h={220} />;
  const run = async () => { setBusy(true); setErr(null); try { await api.post(`/api/recordings/${rec.id}/experimental-detectors/${detector}/run`); setStarted((n) => n + 1); } catch (e: any) { setErr(e.message); } finally { setBusy(false); } };
  const analysed = ev.processing_status === "analysed";
  return <section className="stack" aria-label={ov.title}>
    <div className="spread"><h2 style={{ margin: 0 }}>{ov.title}</h2>
      {ov.run && !ov.pending && <button disabled={busy || !analysed} onClick={run}><Icon name="refresh" sm />Run again</button>}</div>
    {err && <div className="err">{err}</div>}
    {ov.pending && <div className="banner"><span className="status-dot live" style={{ marginRight: 8 }} />{ov.pending.status === "queued" ? "Waiting for the detector's worker to start." : "Checking this recording now. Results appear here automatically."}</div>}
    {ov.last_attempt?.status === "failed" && !ov.pending && <div className="err">The last run failed: {ov.last_attempt.message}</div>}
    {!ov.run && !ov.pending && <div className="hero-empty">
      <h2>Not run on this recording yet</h2>
      <p>{ov.summary}</p>
      {!analysed ? <p>Analyse the recording first: this detector uses the people and vehicles tracked by the analysis.</p>
        : !ov.available ? <p>Not available on this server: {ov.problems.join("; ")}</p>
          : <button className="manila" disabled={busy} onClick={run}>{DETECTOR_META[detector].runLabel}</button>}
    </div>}
    {ov.run && <>
      <div className="counts">{([[ov.counts.identified, ov.counts.identified === 1 ? "episode to review" : "episodes to review", "lead"], [ov.counts.awaiting_review, "awaiting investigator review", ""],
        [ov.counts.confirmed, "confirmed by investigator", "ok"], [ov.counts.rejected, "rejected by investigator", "bad"]] as [number, string, string][]).map(([n, l, tone]) =>
        <div key={l} className={`count ${n === 0 ? "zero" : tone}`}><b>{n}</b><span>{l}</span></div>)}</div>
      {ov.hidden_below_threshold > 0 && <p className="note">{ov.hidden_below_threshold} lower-scoring episode{ov.hidden_below_threshold === 1 ? "" : "s"} (highest detector score below {ov.display_threshold}) {ov.hidden_below_threshold === 1 ? "is" : "are"} kept for audit but not shown. An administrator sets this threshold.</p>}
      {ov.detections.length === 0 ? <div className="card"><p className="note">{ov.hidden_below_threshold > 0 ? `No episode reached the display threshold of ${ov.display_threshold}.` : DETECTOR_META[detector].empty(ov.run.stats)}</p></div>
        : ov.detections.map((d) => <DetectionCard key={d.id} d={d} recId={rec.id} w={rec.width || 1280} h={rec.height || 720} onSeek={onSeek} onSaved={reload} />)}
      <details className="card advanced"><summary><Icon name="grid" sm />How this works and technical details</summary>
        <p className="note">{ov.disclaimer}</p>
        <dl className="kv" style={{ marginTop: 8 }}>
          <dt>Method</dt><dd>{ov.model_name} ({ov.model_version}). {DETECTOR_META[detector].method}</dd>
          <dt>Run</dt><dd>{ov.run.id.slice(0, 8)} · {new Date(ov.run.created_at).toLocaleString()} · config {ov.run.config_hash.slice(0, 10)}</dd>
          <dt>Vision model</dt><dd>not used{ov.run.vision_model ? " (descriptions from this earlier run are not shown: Gemma is used only for firearm verification)" : ""}</dd>
          <dt>Rules</dt><dd className="mono small">{Object.entries(ov.config).filter(([k]) => k !== "version").map(([k, v]) => `${k}=${Array.isArray(v) ? v.join("/") : v}`).join(" · ")}</dd>
        </dl></details>
    </>}
  </section>;
}

function Still({ recId, t, boxes, w, h, onSeek, label }: { recId: string; t: number; boxes?: Box[]; w: number; h: number; onSeek: (t: number) => void; label: string }) {
  return <figure style={{ margin: 0 }}>
    <button onClick={() => onSeek(t)} aria-label={`${label}, ${clock(t)}: show in the player`}
      style={{ position: "relative", padding: 0, border: 0, width: "100%", aspectRatio: `${w} / ${h}`, background: "#0b0b0c", borderRadius: 8, overflow: "hidden", display: "block" }}>
      <img src={frameUrl(recId, t, 480)} alt={`${label} at ${clock(t)}`} loading="lazy" style={{ width: "100%", height: "100%", objectFit: "contain", display: "block" }} />
      {boxes && boxes.length > 0 && <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true" style={{ position: "absolute", inset: 0, width: "100%", height: "100%" }}>
        {boxes.map((b, i) => <g key={i}>
          {/* dark underlay keeps the outline readable on bright footage */}
          <rect x={b.x1} y={b.y1} width={b.x2 - b.x1} height={b.y2 - b.y1} fill="none" stroke="rgba(0,0,0,.75)" strokeWidth={4} vectorEffect="non-scaling-stroke" />
          <rect x={b.x1} y={b.y1} width={b.x2 - b.x1} height={b.y2 - b.y1} fill="none"
            stroke={b.role === "weapon" ? "var(--brick)" : "#f7f4ee"} strokeWidth={2} vectorEffect="non-scaling-stroke" strokeDasharray={b.role === "person" ? "5 3" : undefined} /></g>)}
      </svg>}
    </button>
    <figcaption className="small" style={{ display: "flex", justifyContent: "space-between", paddingTop: 4 }}><span>{label}</span><span>{clock(t)}</span></figcaption>
  </figure>;
}

// A crop of the ORIGINAL frame around the person at the moment the detector reacted most strongly. Same pixels,
// only enlarged on screen; nothing is sharpened or enhanced.
function CloseUp({ d, recId, w, h, onSeek }: { d: Detection; recId: string; w: number; h: number; onSeek: (t: number) => void }) {
  const t = d.frame_times[1];
  const bs = d.boxes?.[t?.toFixed(1)] || [];
  const person = bs.find((b) => b.role === "person");
  const target = bs.find((b) => b.role === "weapon") || person;   // theft: the person alone
  if (!target || !person) return null;
  const x1 = Math.min(person.x1, target.x1), y1 = Math.min(person.y1, target.y1), x2 = Math.max(person.x2, target.x2), y2 = Math.max(person.y2, target.y2);
  const side = Math.max(x2 - x1, y2 - y1) * 1.3;
  const cx = (x1 + x2) / 2, cy = (y1 + y2) / 2;
  const vx = Math.max(0, Math.min(w - side, cx - side / 2)), vy = Math.max(0, Math.min(h - side, cy - side / 2));
  const scale = Math.round(Math.min(Math.max(1, 300 / side), 12) * 10) / 10;
  return <figure style={{ margin: "10px 0 0", display: "flex", gap: 12, alignItems: "flex-start", flexWrap: "wrap" }}>
    <button onClick={() => onSeek(t)} aria-label={`Close-up at ${clock(t)}: show in the player`}
      style={{ padding: 0, border: 0, width: "min(300px, 100%)", aspectRatio: "1 / 1", background: "#0b0c0d", borderRadius: 8, overflow: "hidden" }}>
      <svg viewBox={`${vx} ${vy} ${side} ${side}`} width="100%" height="100%" aria-hidden="true">
        <image href={frameUrl(recId, t, 1280)} x={0} y={0} width={w} height={h} preserveAspectRatio="none" style={{ imageRendering: "pixelated" }} />
        {(target === person ? [person] : [person, target]).map((b, i) => <g key={i}>
          <rect x={b.x1} y={b.y1} width={b.x2 - b.x1} height={b.y2 - b.y1} fill="none" stroke="rgba(0,0,0,.75)" strokeWidth={4} vectorEffect="non-scaling-stroke" />
          <rect x={b.x1} y={b.y1} width={b.x2 - b.x1} height={b.y2 - b.y1} fill="none" stroke={b.role === "weapon" ? "var(--brick)" : "#f7f4ee"} strokeWidth={2}
            vectorEffect="non-scaling-stroke" strokeDasharray={b.role === "person" ? "5 3" : undefined} /></g>)}
      </svg>
    </button>
    <figcaption className="small" style={{ flex: "1 1 200px" }}>Close-up at {clock(t)}, {d.detector === "weapon" ? "the moment the detector reacted most strongly" : "the middle of the episode"}. The original pixels enlarged about {scale}× on screen;
      nothing is sharpened or enhanced, so small objects stay blurred. Click to open this moment in the player.</figcaption>
  </figure>;
}

function DetectionCard({ d, recId, w, h, onSeek, onSaved }: { d: Detection; recId: string; w: number; h: number; onSeek: (t: number) => void; onSaved: () => void }) {
  const [choice, setChoice] = useState<DetectorState | null>(d.review?.decision ?? null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const changed = choice && (choice !== d.review?.decision || comment.trim());
  const save = async () => {
    setBusy(true); setErr(null);
    try { await api.post(`/api/experimental-detectors/${d.detector}/detections/${d.id}/reviews`, { decision: choice, comment: comment || null }); setComment(""); onSaved(); }
    catch (e: any) { setErr(e.message); } finally { setBusy(false); }
  };
  const st = DETECTOR_STATE[d.state];
  const labels = ["Before", "During", "After"];
  const vis = d.vision;
  return <article className="card">
    <div className="card-title" style={{ alignItems: "flex-start" }}>
      <div><span className={`num-tab ${st.css}`} style={{ position: "static", display: "inline-block", marginBottom: 6 }}>EPISODE {d.number}</span>
        <h2 style={{ margin: 0 }}>{d.title}</h2>
        <div className="small">{span(d.start, d.end)} · {DETECTOR_META[d.detector].subtitle(d)}</div></div>
      <span className={`state ${st.css}`}>{st.label}{d.review?.by ? <span className="small" style={{ fontWeight: 400 }}>&nbsp;· {d.review.by}</span> : null}</span>
    </div>
    <div className="registered" style={{ marginTop: 4 }}>{d.frame_times.map((t, i) =>
      <Still key={t} recId={recId} t={t} w={w} h={h} boxes={d.boxes?.[t.toFixed(1)]} onSeek={onSeek} label={labels[i] || clock(t)} />)}</div>
    <CloseUp d={d} recId={recId} w={w} h={h} onSeek={onSeek} />
    <div className="small" style={{ marginTop: 6 }}>{DETECTOR_META[d.detector].legend.map(([c, l], i) => <span key={l}>{i > 0 ? " · " : ""}<span style={{ color: c }}>{l}</span></span>)}</div>
    <p style={{ marginTop: 10 }}>{d.explanation}</p>
    <ul className="cues" style={{ listStyle: "none", padding: 0, margin: "8px 0 0", display: "grid", gap: 6 }}>
      {d.cues.map((c) => <li key={c.key} className="row" style={{ gap: 8, flexWrap: "nowrap", alignItems: "flex-start" }}>
        <span style={{ color: c.met ? "var(--manila)" : "var(--ink-faint, #8a857a)", marginTop: 2 }} aria-label={c.met ? "sign met" : "sign not met"}><Icon name={c.met ? "check" : "x"} sm /></span>
        <span style={{ flex: 1 }} className={c.met ? "" : "small"}>{c.text}</span>
        <span className={`ev ${c.evidence_status}`}>{EV_LABEL[c.evidence_status]}</span></li>)}
    </ul>
    {vis && <details className="advanced" style={{ marginTop: 10 }}><summary>What the local vision model describes</summary>
      {vis.problem ? <p className="note">No description: {vis.problem}</p> : <>
        <p><span className="ev ai_suggested" style={{ marginRight: 6 }}>AI-suggested</span>{vis.description}</p>
        <div className="small">{DETECTOR_META[d.detector].vision(vis)}
          {vis.visibility_issues?.length ? ` · visibility: ${vis.visibility_issues.join(", ")}` : ""}</div>
        <p className="note" style={{ marginTop: 6 }}>Unverified description from {vis.model} running on this server. It can be wrong and never changes the episode.</p></>}
    </details>}
    <div className="decide" role="radiogroup" aria-label="Decision" style={{ marginTop: 12 }}>
      {DETECTOR_DECISIONS[d.detector].map((o) => <button key={o.id} role="radio" aria-checked={choice === o.id} className={`${o.css}${choice === o.id ? " on" : ""}`} onClick={() => setChoice(o.id)}>
        <span><b style={{ display: "block", fontWeight: 600 }}>{o.label}</b><span className="small">{o.hint}</span></span></button>)}
    </div>
    <div className="row" style={{ marginTop: 10 }}>
      <button className={`ghost${choice === "under_review" ? " on" : ""}`} onClick={() => setChoice("under_review")}>Mark as under review</button>
      <input value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Comment (optional)" style={{ flex: 1, minWidth: 180 }} aria-label="Comment" />
      <button className="manila" disabled={!changed || busy} onClick={save}>{busy ? "Saving…" : "Save decision"}</button>
    </div>
    {err && <div className="err">{err}</div>}
    {d.history.length > 0 && <details className="advanced" style={{ marginTop: 10 }}><summary>Decision history ({d.history.length})</summary>
      {d.history.slice().reverse().map((r) => <div key={r.id} className="small" style={{ padding: "6px 0", borderTop: "1px solid var(--line)" }}>
        <b style={{ color: "var(--text)" }}>{DETECTOR_STATE[r.decision]?.label || r.decision}</b> · {r.by} · {new Date(r.at).toLocaleString()}{r.comment ? <div>“{r.comment}”</div> : null}</div>)}</details>}
  </article>;
}
