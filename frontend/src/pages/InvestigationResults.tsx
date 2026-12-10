// Investigation results (docs/21): every detection capability for one recording, what each checked and found, and
// one timeline of all results. Built only from stored results; it never runs or rescales a model.
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { Evidence } from "../api/types";
import { clock, frameUrl } from "../api/fight";
import { Capability, InvestigationOverview, OVERALL, Result, STATE_WORDS, STATUS_TONE, Trail, Verification, VERIFY_TONE } from "../api/investigation";
import { Icon, Skeleton } from "../components/fight";
import VideoPlayer, { PlayerHandle } from "../components/VideoPlayer";
import { useData } from "../state/useData";


// Display rule (the user's choice): results an investigator rejected are not listed here at all (they stay in the
// detector tabs, reports and audit log). Every other result is shown, whatever its review state: firearm detections
// (already limited to the 0.77 display threshold by the backend), fight incidents and item-handling episodes. Each card
// shows its review state ("Awaiting review" until an investigator decides). The firearm visual check is a note on the
// card and never hides anything (docs/23). Display only: nothing is deleted or changed.

export default function InvestigationResults({ ev, onOpen }: { ev: Evidence; onOpen: (tab: string) => void }) {
  const rec = ev.recording!;
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [started, setStarted] = useState(0);
  const [only, setOnly] = useState<string | null>(null);
  const { data: o, error } = useData(() => api.get<InvestigationOverview>(`/api/recordings/${rec.id}/investigation`), [rec.id, started], 3000,
    (x) => x.status === "in_progress" || (x.verification?.pending || 0) > 0);
  if (!o) return error ? <div className="err">{error}</div> : <div className="stack"><Skeleton h={120} /><Skeleton h={320} /></div>;
  const playable = ["original", "ready"].includes(rec.playback_status);
  const seek = (t: number) => { player.current?.seek(t); document.querySelector(".inv-player")?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const startable = o.capabilities.some((c) => c.status === "not_run" || (c.status === "failed" && ["people", "fight"].includes(c.key)));
  const start = async () => { setBusy(true); setErr(null); try { await api.post(`/api/recordings/${rec.id}/investigation/run`); setStarted((n) => n + 1); } catch (e: any) { setErr(e.message); } finally { setBusy(false); } };
  const verify = async (body: Record<string, any>) => { setErr(null); try { await api.post(`/api/recordings/${rec.id}/verifications`, body); setStarted((n) => n + 1); } catch (e: any) { setErr(e.message); } };
  const checkable = o.timeline.filter((r) => r.source === "weapon");      // the visual check is firearm only
  const unverified = checkable.filter((r) => !r.verification || r.verification.state === "verification_failed").length;
  const overall = OVERALL[o.status];
  const listed = o.timeline.filter((r) => r.state !== "rejected");
  const rejectedCount = o.timeline.length - listed.length;
  const visible = listed;
  const visibleIds = new Set(visible.map((r) => r.id));
  const srcOf = new Map(listed.map((r) => [r.id, r.source]));
  const moments = o.moments.filter((m) => new Set(m.item_ids.filter((id) => visibleIds.has(id)).map((id) => srcOf.get(id))).size > 1);
  const shown = only ? visible.filter((r) => r.source === only) : visible;
  const sources = Array.from(new Map(visible.map((r) => [r.source, r.source_label])).entries());

  return <div className="stack">
    {err && <div className="banner red">{err}</div>}
    <section className="card inv-head" aria-label="Investigation status">
      <div className="spread" style={{ alignItems: "flex-start", gap: 16, flexWrap: "wrap" }}>
        <div>
          <div className="row" style={{ gap: 10, marginBottom: 6 }}>
            <h2 style={{ margin: 0 }}>Investigation results</h2>
            <span className={`badge ${overall.tone}`}>{o.status === "in_progress" && <span className="status-dot live" />}{overall.label}</span>
          </div>
          <p className="note">{o.counts.checked} of {o.counts.capabilities} capabilities checked this footage · {listed.length} result{listed.length === 1 ? "" : "s"} shown{rejectedCount ? ` · ${rejectedCount} rejected (not listed)` : ""} · {o.counts.awaiting_review} awaiting review · {o.counts.confirmed_by_investigator} confirmed by an investigator</p>
        </div>
        {startable && <button className="manila" disabled={busy || o.status === "in_progress"} onClick={start}>
          {o.status === "not_started" ? "Start investigation" : "Run the capabilities that have not checked this footage"}</button>}
      </div>
      {o.analysis.progress !== null && <div style={{ marginTop: 12 }}><div className="small" style={{ marginBottom: 6 }}>{o.analysis.progress_message || "Detecting and tracking people and vehicles"}</div>
        <div className="progress"><i style={{ width: `${Math.round((o.analysis.progress || 0) * 100)}%` }} /></div></div>}
      {o.verification.enabled && unverified > 0 && <div className="row" style={{ gap: 10, marginTop: 10, flexWrap: "wrap" }}>
        <span className="small">{unverified} firearm detection{unverified === 1 ? " has" : "s have"} no visual check yet.</span>
        <button className="ghost" onClick={() => verify({})}>Check {unverified === 1 ? "it" : "them"} with {o.verification.model}</button>
      </div>}
      {o.summary.lines.length > 1 && <ul className="inv-summary">{o.summary.lines.slice(1).map((l, i) => <li key={i}>{l}</li>)}</ul>}
    </section>

    <div className="ws">
      <div className="stack">
        {playable ? <div className="card inv-player" style={{ padding: 12 }}>
          <VideoPlayer ref={player} src={`/api/recordings/${rec.id}/playback`} recordingId={rec.id} duration={rec.duration_s} showOverlay={false} hideScrub fps={rec.fps} onTime={setNow} />
          <div className="small" style={{ padding: "10px 4px 2px" }}>At {clock(now)} of {clock(rec.duration_s)}</div>
        </div> : <div className="banner">Preparing a browser-playable copy. The original file is not modified.</div>}

        <section className="stack" aria-label="All results">
          <div className="spread" style={{ flexWrap: "wrap", gap: 8 }}>
            <h2 style={{ margin: 0 }}>{visible.length ? `Results, in time order (${visible.length})` : o.timeline.length ? "No results to show" : "No results from any capability"}</h2>
            {sources.length > 1 && <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
              <button className={`chip ${only === null ? "on" : ""}`} onClick={() => setOnly(null)}>All</button>
              {sources.map(([k, l]) => <button key={k} className={`chip ${only === k ? "on" : ""}`} onClick={() => setOnly(only === k ? null : k)}>{l.replace(/ \(.*\)$/, "")}</button>)}
            </div>}
          </div>
          {o.timeline.length === 0 && <div className="card"><p className="note">{o.counts.checked ? "None of the capabilities that checked this footage produced a result. That does not show that nothing happened: watch the footage." : "Nothing has checked this footage yet."}</p></div>}
          {moments.length > 0 && !only && <div className="card inv-moments">
            <h3>Results from different capabilities at the same time</h3>
            {moments.map((m, i) => <button key={i} className="inv-moment" onClick={() => seek(m.start)}>
              <span className="mono">{clock(m.start)}–{clock(m.end)}</span>
              <span>{m.source_labels.join(" · ")}{m.shared_tracks.length ? ` · track #${m.shared_tracks.join(", #")} in more than one` : ""}</span>
            </button>)}
            <p className="note" style={{ marginTop: 6 }}>Overlap in time only. It does not show that the results describe the same act or person.</p>
          </div>}
          <div className="inv-results">{shown.map((r) => <ResultRow key={`${r.source}:${r.id}`} r={r} recId={rec.id} onSeek={seek} onOpen={onOpen} verifyOn={o.verification.enabled} onVerify={(force) => verify({ target_key: r.id, force })} />)}</div>
        </section>
      </div>

      <aside className="stack" aria-label="Capabilities">
        <div className="card">
          <div className="card-title"><h2>What checked this footage</h2></div>
          <div className="caps">{o.capabilities.map((c) => <CapRow key={c.key} c={c} onOpen={onOpen} />)}</div>
        </div>
        <details className="card advanced"><summary><Icon name="info" sm />Not available in this platform ({o.not_implemented.length})</summary>
          <div className="caps" style={{ marginTop: 10 }}>{o.not_implemented.map((n) => <div key={n.category} className="cap">
            <div className="cap-top"><b>{n.category}</b><span className="badge">Not available</span></div><p className="note">{n.note}</p></div>)}
            {o.excluded.map((n) => <div key={n.category} className="cap"><div className="cap-top"><b>{n.category}</b><span className="badge">Not used</span></div><p className="note">{n.note}</p></div>)}</div>
        </details>
        <div className="card"><h3>How to read this</h3>
          <ul className="inv-caveats">{o.summary.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul></div>
      </aside>
    </div>
  </div>;
}

function CapRow({ c, onOpen }: { c: Capability; onOpen: (tab: string) => void }) {
  return <div className="cap">
    <div className="cap-top">
      <b>{c.category}{c.experimental && <span className="badge exp" style={{ marginLeft: 8 }}>Experimental</span>}</b>
      <span className={`badge ${STATUS_TONE[c.status]}`}>{["queued", "running"].includes(c.status) && <span className="status-dot live" />}{c.status_label}</span>
    </div>
    <div className="cap-find">{c.finding}</div>
    {c.message && <div className="err small" style={{ overflowWrap: "anywhere" }}>{c.message}</div>}
    <div className="spread"><span className="small" style={{ overflowWrap: "anywhere" }}>{c.method}</span>
      {c.tab && c.checked && <button className="ghost" onClick={() => onOpen(c.tab!)}>Details</button>}</div>
  </div>;
}

function ResultRow({ r, recId, onSeek, onOpen, verifyOn, onVerify }: { r: Result; recId: string; onSeek: (t: number) => void; onOpen: (tab: string) => void; verifyOn: boolean; onVerify: (force: boolean) => void }) {
  const t = r.frame_t ?? (r.end !== null ? (r.start + r.end) / 2 : r.start);
  return <article className="inv-result">
    <button className="inv-thumb" onClick={() => onSeek(r.start)} aria-label={`Play from ${clock(r.start)}`}>
      <img src={frameUrl(recId, t, 320)} alt="" loading="lazy" /><span className="mono">{clock(r.start)}</span></button>
    <div className="inv-body">
      <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
        <span className={`badge ${r.experimental ? "exp" : "info"}`}>{r.source_label}</span>
        <span className="badge">{STATE_WORDS[r.state] || r.state}</span>
      </div>
      <b>{r.title}</b>
      <div className="small">{clock(r.start)}{r.end !== null && r.end !== r.start ? `–${clock(r.end)}` : ""}
        {r.score !== null && r.score_label ? ` · ${r.score_label} ${Number.isInteger(r.score) ? r.score : r.score.toFixed(2)}` : ""}
        {r.tracks.length ? ` · track #${r.tracks.slice(0, 6).join(", #")}${r.tracks.length > 6 ? "…" : ""}` : ""}</div>
      {r.description && <div className="small">{r.description}</div>}
      <div className="row" style={{ gap: 8 }}>
        <button className="ghost" onClick={() => onSeek(r.start)}><Icon name="play" sm />Play</button>
        <button className="ghost" onClick={() => onOpen(r.tab)}>Review in its tab</button>
      </div>
      {r.trail && <TrailPanel t={r.trail} onSeek={onSeek} />}
      {r.source === "weapon" && <VerifyPanel v={r.verification || null} r={r} on={verifyOn} onSeek={onSeek} onVerify={onVerify} />}
    </div>
  </article>;
}

// docs/25 phase 4: the evidence trail of one result. Measured observations, model predictions and the investigator's
// decision are kept in separate groups so a score is never read as a measurement, and nothing reads as a finding of fact.
function TrailPanel({ t, onSeek }: { t: Trail; onSeek: (s: number) => void }) {
  const [open, setOpen] = useState(false);
  const measured = t.observations.filter((o) => o.type === "measured");
  const predicted = t.observations.filter((o) => o.type === "model_prediction");
  const other = t.observations.filter((o) => o.type === "not_measured");
  const fmt = (v: number | null) => v === null ? "no score" : Number.isInteger(v) ? String(v) : v.toFixed(2);
  return <div className="trail">
    <button className="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} evidence trail</button>
    {open && <dl className="trail-grid">
      <dt>Original video</dt><dd>{t.video.evidence_number} · {t.video.original_filename}
        <div className="mono small" style={{ overflowWrap: "anywhere" }}>SHA-256 {t.video.sha256}</div></dd>
      <dt>Camera</dt><dd>{t.camera.label || (t.camera.id ? t.camera.id : "Not recorded for this upload")}</dd>
      <dt>Time in the video</dt><dd><button className="linklike" onClick={() => onSeek(t.start)}>{clock(t.start)}{t.end !== null && t.end !== t.start ? `–${clock(t.end)}` : ""}</button> (opens the original footage at this point)</dd>
      <dt>People</dt><dd>{t.people.length ? <>track #{t.people.slice(0, 12).join(", #")}{t.people.length > 12 ? "…" : ""}<div className="small">{t.people_basis}</div></> : "No tracked person linked"}</dd>
      <dt>Model</dt><dd>{t.model ? <>{t.model.name}{t.model.version ? ` · ${t.model.version}` : ""}
        {t.model.threshold !== null && t.model.threshold !== undefined ? <div className="small">threshold {t.model.threshold}</div> : null}
        {t.model.config_hash && <div className="mono small">config {t.model.config_hash.slice(0, 12)}</div>}</> : "not recorded"}</dd>
      <dt>Model confidence</dt><dd>{fmt(t.confidence.value)}{t.confidence.scale ? ` (${t.confidence.scale})` : ""}</dd>
      <dt>Measured</dt><dd>{measured.length ? <ul>{measured.map((o, i) => <li key={i}>{o.met === false ? "✗ " : o.met ? "✓ " : ""}{o.text}</li>)}</ul> : "None recorded"}</dd>
      <dt>{/rule/i.test(t.model?.name || "") ? "Rule outcome" : "Model prediction"}</dt><dd>{predicted.length ? <ul>{predicted.map((o, i) => <li key={i}>{o.text}</li>)}</ul> : `Score ${fmt(t.confidence.value)}`}</dd>
      {other.length > 0 && <><dt>Could not measure</dt><dd><ul>{other.map((o, i) => <li key={i}>{o.text}</li>)}</ul></dd></>}
      <dt>Investigator decision</dt><dd>{t.review.label}</dd>
      <dt>Status</dt><dd>An {t.classification}.</dd>
    </dl>}
  </div>;
}

// Original detection vs the independent visual check, side by side. The check never changes the detection or its review.
function VerifyPanel({ v, r, on, onSeek, onVerify }: { v: Verification | null; r: Result; on: boolean; onSeek: (t: number) => void; onVerify: (force: boolean) => void }) {
  const [open, setOpen] = useState(false);
  if (!v) return on ? <div className="vcheck"><span className="badge">Not visually checked</span>
    <button className="ghost" onClick={() => onVerify(false)}>Check now</button></div> : null;
  const live = ["queued", "running"].includes(v.state);
  return <div className="vcheck">
    <div className="vcompare">
      <div><div className="small">Original detection</div><b>{r.source_label}</b>
        <div className="small">{r.score !== null && r.score_label ? `${r.score_label} ${Number.isInteger(r.score) ? r.score : r.score.toFixed(2)}` : "no score"} · {STATE_WORDS[r.state] || r.state}</div></div>
      <div><div className="small">Independent visual check ({v.model})</div>
        <span className={`badge ${VERIFY_TONE[v.state] ?? ""}`}>{live && <span className="status-dot live" />}{v.state_label}</span>
        {v.latency_s !== null && <span className="small"> · {v.latency_s} s</span>}</div>
    </div>
    {v.explanation && <p className="vexpl">“{v.explanation}”</p>}
    {v.message && v.state === "verification_failed" && <div className="err small" style={{ overflowWrap: "anywhere" }}>{v.message}</div>}
    {v.frames.length > 0 && <button className="ghost" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} the {v.frames.length} frames it examined{v.supporting_frames.length ? ` (${v.supporting_frames.length} cited)` : ""}</button>}
    {open && <div className="vframes">{v.frames.map((f) => <button key={f.n} className={`vframe ${f.supporting ? "cited" : ""}`} onClick={() => onSeek(f.t)} title={`Frame ${f.n} at ${clock(f.t)}`}>
      <img src={`/api/verifications/${v.id}/frames/${f.n}`} alt={`Frame ${f.n}, ${f.kind}, ${f.role}`} loading="lazy" />
      <span className="mono">{f.n} · {clock(f.t)}{f.kind === "close-up" ? " · close-up" : ""}{f.supporting ? " · cited" : ""}</span></button>)}</div>}
    {open && v.limitations.length > 0 && <ul className="inv-caveats" style={{ marginTop: 6 }}>{v.limitations.map((l, i) => <li key={i}>{l}</li>)}</ul>}
    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
      <span className="small">{v.note}{v.earlier_attempts ? ` ${v.earlier_attempts} earlier check${v.earlier_attempts === 1 ? "" : "s"} kept.` : ""}</span>
      {on && !live && <button className="ghost" onClick={() => onVerify(true)}>Check again</button>}
    </div>
  </div>;
}
