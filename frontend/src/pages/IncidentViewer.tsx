// Incident viewer (docs/19): the footage owns the stage; detector windows, AI analyst observations and the
// investigator's decision sit beside it.
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Evidence } from "../api/types";
import { Analysis, clock, clockPrecise, FightOverview, frameUrl, span, STATE_LABEL } from "../api/fight";
import { DecisionPanel, FindingCard, Icon, Skeleton } from "../components/fight";
import { Loading } from "../components/ui";
import VideoPlayer, { PlayerHandle } from "../components/VideoPlayer";
import { useData } from "../state/useData";

const RATES = [0.25, 0.5, 1, 2];
const LEAD = 6; // seconds shown before and after the incident on the close-up timeline

export default function IncidentViewer() {
  const { caseId, evidenceId, n } = useParams();
  const nav = useNavigate();
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [rate, setRate] = useState(1);
  const [playing, setPlaying] = useState(false);
  const { data: ev, error } = useData(() => api.get<Evidence>(`/api/evidence/${evidenceId}`), [evidenceId]);
  const rec = ev?.recording;
  const { data: ov, reload } = useData(() => rec ? api.get<FightOverview>(`/api/recordings/${rec.id}/fight-detection`) : Promise.resolve(null), [rec?.id]);
  const { data: an, reload: reloadAn } = useData(() => rec ? api.get<Analysis>(`/api/recordings/${rec.id}/detection-analysis`) : Promise.resolve(null), [rec?.id, ov?.analysis?.run_id], 4000,
    (a) => !!a?.pending && ["queued", "running"].includes(a.pending.status));
  const inc = ov?.incidents.find((i) => i.number === Number(n));
  const started = useRef(false);
  useEffect(() => { started.current = false; }, [n]);
  useEffect(() => {
    if (!inc || started.current) return;
    const t = window.setTimeout(() => { player.current?.seek(Math.max(0, inc.start)); started.current = true; }, 300);
    return () => window.clearTimeout(t);
  }, [inc]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.closest("input, textarea, select")) return;
      if (e.key === " ") { e.preventDefault(); player.current?.toggle(); }
      if (e.key === ",") player.current?.step(-1);
      if (e.key === ".") player.current?.step(1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  if (!ev || !rec) return <div className="page"><Loading error={error} /></div>;
  if (!ov) return <div className="page"><Skeleton h={480} /></div>;
  if (!inc) return <div className="page"><div className="hero-empty"><h2>This incident no longer exists</h2>
    <p>Fight detection may have been run again, which can change how incidents are grouped. Earlier decisions are kept in the history.</p>
    <Link to={`/cases/${caseId}/evidence/${evidenceId}`}>Back to the recording</Link></div></div>;
  const seek = (t: number) => player.current?.seek(t);
  const lo = Math.max(0, inc.start - LEAD), hi = Math.min(rec.duration_s || inc.end + LEAD, inc.end + LEAD);
  const wins = ov.windows.filter((w) => w.end > lo && w.start < hi);
  const pct = (t: number) => `${((t - lo) / (hi - lo)) * 100}%`;
  const findings = (an?.findings || []).filter((f) => f.subject === "incident" && f.media_start < inc.end && f.media_end > inc.start);
  const stills: [string, number][] = [["Before", Math.max(0, inc.start - 3)], ["During (strongest)", Math.min(inc.end, inc.peak_start + 2)], ["After", Math.min(rec.duration_s || inc.end, inc.end + 2)]];
  const others = ov.incidents.filter((i) => i.number !== inc.number);
  const phase = now < inc.start - 0.1 ? "before" : now > inc.end + 0.1 ? "after" : "during";
  return <div className="page">
    <div className="crumbs"><Link to={`/cases/${caseId}/evidence/${evidenceId}?tab=fight`}>{ev.evidence_number} · Fight detection</Link><span aria-hidden="true">/</span><span>Incident {inc.number}</span></div>
    <div className="rec-head">
      <div><h1>Incident {inc.number} · {inc.indication.label}</h1>
        <div className="rec-meta"><span><Icon name="timer" sm />{span(inc.start, inc.end)} ({Math.round(inc.duration)} s)</span>
          <span className={`state ${inc.state}`}>{STATE_LABEL[inc.state]}</span>
          <span>Highest detector score {inc.peak.toFixed(2)}</span></div></div>
      <div className="row">
        {others.length > 0 && others.map((o) => <button key={o.number} className="ghost" onClick={() => nav(`/cases/${caseId}/evidence/${evidenceId}/incidents/${o.number}`)}>Incident {o.number}</button>)}
      </div>
    </div>
    <div className="viewer">
      <div className="stack">
        <div className="card" style={{ padding: 12 }}>
          <VideoPlayer ref={player} src={`/api/recordings/${rec.id}/playback`} recordingId={rec.id} duration={rec.duration_s} showOverlay={false} hideScrub
            fps={rec.fps} onTime={setNow} onPlayState={setPlaying} />
          <div className="transport">
            <div className="row" style={{ gap: 6 }}>
              <button onClick={() => player.current?.step(-1)} aria-label="Previous frame" title="Previous frame (,)"><Icon name="prevf" sm /></button>
              <button className="primary" onClick={() => player.current?.toggle()} aria-label={playing ? "Pause" : "Play"} title="Play / pause (space)"><Icon name={playing ? "pause" : "play"} sm />{playing ? "Pause" : "Play"}</button>
              <button onClick={() => player.current?.step(1)} aria-label="Next frame" title="Next frame (.)"><Icon name="nextf" sm /></button>
              <span className="clock" aria-live="off">{clockPrecise(now)}</span>
            </div>
            <div className="seg-control" role="group" aria-label="Jump within the incident">
              <button className={phase === "before" ? "on" : ""} onClick={() => seek(Math.max(0, inc.start - LEAD))}>Before</button>
              <button className={phase === "during" ? "on" : ""} onClick={() => seek(inc.start)}>Start of incident</button>
              <button onClick={() => seek(inc.peak_start)}>Strongest moment</button>
              <button className={phase === "after" ? "on" : ""} onClick={() => seek(inc.end)}>After</button>
            </div>
            <div className="seg-control" role="group" aria-label="Playback speed">
              {RATES.map((r) => <button key={r} className={rate === r ? "on" : ""} onClick={() => { setRate(r); player.current?.setRate(r); }}>{r}×</button>)}
            </div>
          </div>
        </div>

        <div className="card">
          <div className="card-title"><h2>What the detector saw, second by second</h2><span className="small">{clock(lo)} – {clock(hi)}</span></div>
          <div style={{ position: "relative" }}>
            <div className="windows" aria-label="Detector score for each 4-second window">
              {wins.map((w) => <button key={w.start} className={`${w.score >= ov.thresholds.incident ? "hi" : ""}${now >= w.start && now < w.start + 2 ? " cur" : ""}`}
                style={{ height: `${Math.max(4, w.score * 100)}%` }} onClick={() => seek(w.start)}
                title={`${span(w.start, w.end)}: score ${w.score.toFixed(2)}`} aria-label={`${span(w.start, w.end)}, score ${w.score.toFixed(2)}`} />)}
            </div>
            <div style={{ position: "absolute", top: 0, bottom: 0, left: pct(inc.start), width: `calc(${pct(inc.end)} - ${pct(inc.start)})`, boxShadow: "inset 0 0 0 1.5px var(--manila-line)", borderRadius: 6, pointerEvents: "none" }} />
            {now >= lo && now <= hi && <div className="playhead" style={{ left: pct(now), top: -4, bottom: -4 }} />}
          </div>
          <div className="spread small" style={{ marginTop: 8 }}><span>Each bar is one 4-second stretch the detector scored. Gold bars reached {ov.thresholds.incident}, the level that raises an incident.</span></div>
        </div>

        <div className="card">
          <div className="card-title"><h2>Before, during and after</h2><span className="small">Same camera, same scale</span></div>
          <div className="registered">{stills.map(([l, t]) => <figure key={l}>
            <button className={Math.abs(now - t) < 1 ? "cur" : ""} onClick={() => seek(t)} aria-label={`${l}, ${clock(t)}`}><img src={frameUrl(rec.id, t, 640)} alt={`${l} at ${clock(t)}`} /></button>
            <figcaption><span>{l}</span><span>{clock(t)}</span></figcaption></figure>)}</div>
        </div>
      </div>

      <aside className="stack">
        <DecisionPanel key={inc.key + (inc.review?.id || "")} recId={rec.id} inc={inc} onSaved={() => { reload(); reloadAn(); }} />
        <div className="card">
          <div className="card-title"><h2>AI analyst observations</h2><span className="small">{findings.length}</span></div>
          {an?.pending && ["queued", "running"].includes(an.pending.status) && <p className="note"><span className="status-dot live" /> The analyst is looking at this recording now.</p>}
          {findings.length === 0 ? <p className="note">{an?.run ? "The analyst measured nothing unusual about this incident's footage." : "No analysis yet."}</p>
            : <div className="finds">{findings.map((f) => <FindingCard key={f.id} f={f} recId={rec.id} onSeek={seek} onChanged={reloadAn} />)}</div>}
          <p className="note" style={{ marginTop: 10 }}>“Measured” comes straight from the footage. “AI-suggested” is the analyst's unverified reading. Neither confirms or rules out a fight.</p>
        </div>
        <details className="card advanced"><summary><Icon name="grid" sm />Exact detector output</summary>
          <table><thead><tr><th>Window</th><th>Score</th></tr></thead><tbody>
            {inc.windows.map((w) => <tr key={w.start} className="click" onClick={() => seek(w.start)}><td>{span(w.start, w.end)}</td><td className="num">{w.score.toFixed(4)}{w.flagged ? " · reached threshold" : ""}</td></tr>)}</tbody></table>
          <p className="note" style={{ marginTop: 8 }}>Run {inc.run_id.slice(0, 8)} · grouped by the original rule (windows ≥ {ov.thresholds.incident}, within {ov.thresholds.merge_s} s).</p>
        </details>
      </aside>
    </div>
  </div>;
}
