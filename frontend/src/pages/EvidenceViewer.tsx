import { useRef, useState } from "react";
import { motion } from "motion/react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { fmtBytes, fmtMedia, fmtTime, fromLocalInput, label, toLocalInput } from "../api/format";
import type { CaseEvent, Evidence, Job, Track, UserBrief } from "../api/types";
import { Analysis, clock, FightOverview, Incident, secs } from "../api/fight";
import { Badge, Field, Hash, Loading, Panel } from "../components/ui";
import VideoPlayer, { PlayerHandle } from "../components/VideoPlayer";
import { Counts, ExhibitTimeline, FindingCard, Icon, IncidentCard, MissedForm, Skeleton } from "../components/fight";
import { useData } from "../state/useData";
import { ease, Glyph, PillTabs, Swap, Window } from "../components/fx";
import type { DetectorList } from "../api/detectors";
import ExperimentalDetections from "./ExperimentalDetections";
import InvestigationResults from "./InvestigationResults";

export default function EvidenceViewer() {
  const { caseId, evidenceId } = useParams();
  const [sp, setSp] = useSearchParams();
  const tab = sp.get("tab") || "investigation";
  const { data: ev, error, reload } = useData(() => api.get<Evidence>(`/api/evidence/${evidenceId}`), [evidenceId], 3000,
    (e) => ["queued", "processing"].includes(e.processing_status) || e.recording?.playback_status === "pending");
  // Experimental detectors (docs/20): the tab exists only while an administrator has switched one on.
  const { data: dl } = useData(() => api.get<DetectorList>("/api/experimental-detectors"), []);
  const expOn = (dl?.detectors || []).filter((d) => d.enabled);
  if (!ev) return <div className="page"><Loading error={error} /></div>;
  const rec = ev.recording;
  const isVideo = ev.kind === "video" && !!rec;
  const setTab = (t: string) => { const n = new URLSearchParams(sp); n.set("tab", t); setSp(n, { replace: true }); };
  return (
    <div className="page">
      <div className="crumbs"><Link to={`/cases/${caseId}/evidence`}>{ev.case_number ? `${ev.case_number} · ` : ""}Evidence register</Link><span aria-hidden="true">/</span><span>{ev.evidence_number}</span></div>
      <motion.div className="rec-head" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, ease }}>
        <div>
          <div className="eyebrow">{isVideo ? "CCTV recording" : label(ev.kind)} · {ev.evidence_number}</div>
          <h1 style={{ marginTop: 10 }}>{ev.description?.split(/[.:(]/)[0]?.trim() && ev.description.length < 90 ? ev.description.split(/[.:(]/)[0].trim() : ev.original_filename}</h1>
          <div className="rec-meta">
            <span>{ev.evidence_number}</span>
            {rec?.camera_label && <span><Icon name="scan" sm />{rec.camera_label}</span>}
            {rec?.duration_s ? <span><Icon name="timer" sm />{secs(rec.duration_s)}</span> : null}
            <span title={ev.original_filename} style={{ maxWidth: "min(420px, 100%)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", display: "inline-block" }}>{ev.original_filename}</span>
          </div>
        </div>
        <div className="row"><a className="btn" href={`/api/evidence/${ev.id}/content?download=true`}><Icon name="download" sm />Download original</a></div>
      </motion.div>
      {ev.status_message && ["failed", "invalid"].includes(ev.processing_status) && <div className="banner red">{ev.status_message}</div>}
      {isVideo && <PillTabs id="rec-tabs" label="Recording sections" value={tab} onChange={setTab} items={[
        ["investigation", "Investigation results"], ["fight", "Fight detection"], ["record", "Evidence record & custody"],
        ["other", "People, objects & other detections"], ...(expOn.length > 0 ? [["experimental", "Experimental detections"] as [string, string]] : [])]} />}
      <Swap k={isVideo ? tab : "record"}>
      {isVideo && tab === "investigation" ? <InvestigationResults ev={ev} onOpen={(t) => { setTab(t); window.scrollTo({ top: 0 }); }} />
        : isVideo && tab === "fight" ? <FightWorkspace ev={ev} caseId={caseId!} />
        : isVideo && tab === "other" ? <OtherAnalysis ev={ev} caseId={caseId!} onChange={reload} />
        : isVideo && tab === "experimental" && expOn.length > 0 ? <ExperimentalDetections ev={ev} enabled={expOn} />
          : <RecordTab ev={ev} caseId={caseId!} onChange={reload} />}
      </Swap>
    </div>
  );
}

// ---------------------------------------------------------------- fight investigation (X3D-M + AI Detection Analyst)
function FightWorkspace({ ev, caseId }: { ev: Evidence; caseId: string }) {
  const rec = ev.recording!;
  const nav = useNavigate();
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [missedOpen, setMissedOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const live = (o: FightOverview) => ["queued", "running"].includes(o.detector.status) || ["queued", "running"].includes(o.analysis?.status || "");
  const { data: ov, reload, error } = useData(() => api.get<FightOverview>(`/api/recordings/${rec.id}/fight-detection`), [rec.id], 3000, live);
  const { data: an, reload: reloadAn } = useData(() => api.get<Analysis>(`/api/recordings/${rec.id}/detection-analysis`), [rec.id, ov?.analysis?.status, ov?.analysis?.run_id], 3000,
    (a) => !!a.pending && ["queued", "running"].includes(a.pending.status));
  if (!ov) return error ? <div className="err">{error}</div> : <div className="stack"><Skeleton h={96} /><Skeleton h={150} /><Skeleton h={360} /></div>;
  const seek = (t: number) => { player.current?.seek(t); document.querySelector(".player")?.scrollIntoView({ behavior: "smooth", block: "center" }); };
  const view = (i: Incident) => nav(`/cases/${caseId}/evidence/${ev.id}/incidents/${i.number}`);
  const act = async (what: string, fn: () => Promise<any>) => { setBusy(what); setErr(null); try { await fn(); reload(); reloadAn(); } catch (e: any) { setErr(e.message); } finally { setBusy(null); } };
  const runDetector = () => act("detector", () => api.post(`/api/recordings/${rec.id}/fight-detection/run`));
  const runAnalyst = () => act("analyst", () => api.post(`/api/recordings/${rec.id}/detection-analysis`));
  const makeReport = () => act("report", async () => { const r = await api.post<any>(`/api/recordings/${rec.id}/detection-reports`); nav(`/detection-reports/${r.id}`); });
  const d = ov.detector;
  const running = ["queued", "running"].includes(d.status);
  const playable = ["original", "ready"].includes(rec.playback_status);
  const recFindings = (an?.findings || []).filter((f) => f.subject !== "incident");
  const overview = recFindings.find((f) => f.category === "footage_profile");
  const misses = recFindings.filter((f) => f.subject === "missed_report");
  const candidates = recFindings.filter((f) => f.subject === "unflagged_activity" && f.category === "unflagged_activity");
  const visionFor = (f: { media_start: number; subject: string }) => recFindings.find((v) => v.category === "visual_description" && v.subject === f.subject && Math.abs(v.media_start - f.media_start) < 0.01);
  const pend = an?.pending;
  return <>
    {err && <div className="banner red">{err}</div>}
    {d.status === "not_run" || (d.status === "failed" && !d.run_id) ? <div className="hero-empty" style={{ marginBottom: 16 }}>
      <h2>Fight detection has not run on this recording yet</h2>
      <p>The X3D-M fight detector looks at the whole recording in short overlapping stretches and highlights any it reacts to. It usually takes under a minute per minute of footage.</p>
      {d.last_failed && <p className="err">The last attempt failed: {d.last_failed}</p>}
      {!ov.settings.detector_enabled ? <p>Fight detection is switched off by the administrator.</p>
        : !ov.settings.detector_available ? <p>Fight detection is not available on this server: {ov.settings.detector_problems.join("; ")}.</p>
          : <button className="manila" disabled={!!busy} onClick={runDetector}>Run fight detection</button>}
    </div> : <>
      {running && <div className="banner"><span className="status-dot live" style={{ marginRight: 8 }} />Fight detection is analysing this recording. Results appear here automatically.</div>}
      <Counts c={ov.counts} />
      <ExhibitTimeline ov={ov} now={now} onPick={view} onSeek={seek} onMissed={(m) => seek(m.media_start)} />
    </>}
    <div className="ws">
      <div className="stack">
        {playable ? <Window title={<span className="mono">{rec.camera_label || ev.evidence_number} · {clock(now)} / {clock(rec.duration_s)}</span>} live={running ? true : undefined}
          right={<button className="ghost" style={{ padding: "4px 10px", fontSize: 12.5 }} onClick={() => setMissedOpen(true)}><Icon name="flag" sm />Report a missed fight here</button>}>
          <div className="hud"><span className="hud-tag">{ev.evidence_number}</span><span className="hud-time">{clock(now)}</span>
          <VideoPlayer ref={player} src={`/api/recordings/${rec.id}/playback`} recordingId={rec.id} duration={rec.duration_s} showOverlay={false} hideScrub fps={rec.fps} onTime={setNow} /></div>
        </Window> : <div className="banner">{rec.playback_status === "failed" ? "A browser playback copy could not be made. Download the original to view it." : "Preparing a browser-playable copy. The original file is not modified."}</div>}
        {missedOpen && <MissedForm recId={rec.id} now={now} duration={rec.duration_s || 0} onCancel={() => setMissedOpen(false)} onSaved={() => { setMissedOpen(false); reload(); reloadAn(); }} />}
        {d.run_id && <section className="stack" aria-label="Potential incidents">
          <div className="spread"><h2 style={{ margin: 0 }}>{ov.incidents.length ? "Potential fight incidents" : "No potential fight incidents"}</h2>
            {ov.incidents.length > 0 && <span className="small">Model scores, not findings. Only your review confirms an incident.</span>}</div>
          {ov.incidents.length === 0 && <div className="card"><p className="note">Fight detection only: X3D-M did not score any part of this recording {ov.thresholds.incident} or more. This says nothing about other kinds of incident (see Investigation results), and it does not prove no fight happened: watch the footage, and report a missed fight if you see one.</p></div>}
          {ov.incidents.map((i) => <IncidentCard key={i.key} i={i} recId={rec.id} onView={() => view(i)} onSeek={() => seek(i.start)} />)}
        </section>}
      </div>
      <aside className="stack" aria-label="AI Detection Analyst">
        <div className="card analyst-card">
          <div className="card-title"><h2 style={{ display: "flex", alignItems: "center", gap: 10 }}><span className="ai-orb"><Glyph name="radar" sm /></span>AI Detection Analyst</h2>
            {an?.run && <span className="small">Measurements only</span>}</div>
          <p className="note">It doesn't detect fights. It checks the footage for conditions that make the detector struggle, and explains what the detector may have missed. Every statement says whether it was measured or only suggested.</p>
          {pend && ["queued", "running"].includes(pend.status) && <div style={{ marginTop: 12 }}><div className="small" style={{ marginBottom: 6 }}><span className="status-dot live" /> {pend.status === "queued" ? "Waiting to start" : pend.progress_message || "Analysing"}</div>
            <div className="progress"><i style={{ width: `${Math.round((pend.progress || 0) * 100)}%` }} /></div></div>}
          {pend?.status === "failed" && <div className="err" style={{ marginTop: 10 }}>The last analysis failed: {pend.message}</div>}
          {!an?.run && !(pend && ["queued", "running"].includes(pend.status)) && <p className="note" style={{ marginTop: 10 }}>{d.run_id ? "No analysis yet." : "The analyst starts after fight detection finishes."}</p>}
          {ov.analysis?.stale && an?.run && <p className="note" style={{ marginTop: 10 }}>New decisions or reports since the last analysis.</p>}
          <div className="row" style={{ marginTop: 12 }}>
            {d.run_id && ov.settings.analyst_enabled && <button disabled={!!busy || !!(pend && ["queued", "running"].includes(pend.status))} onClick={runAnalyst}><Icon name="refresh" sm />{an?.run ? "Re-run analysis" : "Run analysis"}</button>}
            <button disabled={!!busy || !d.run_id} onClick={makeReport}><Icon name="doc" sm />{busy === "report" ? "Generating…" : "Generate Detection Analysis Report"}</button>
          </div>
        </div>
        {overview && <FindingCard f={overview} recId={rec.id} onSeek={seek} onChanged={reloadAn} compact />}
        {misses.length > 0 && <div className="card"><div className="card-title"><h2>Reported missed fights</h2><span className="small">{ov.missed_reports.length}</span></div>
          <div className="finds">{misses.filter((f) => f.category !== "visual_description").map((f) => <FindingCard key={f.id} f={f} recId={rec.id} onSeek={seek} onChanged={reloadAn} vision={f.category === "unflagged_activity" ? visionFor(f) : undefined} />)}</div></div>}
        {ov.missed_reports.length > 0 && misses.length === 0 && <div className="card"><h2>Reported missed fights</h2>
          {ov.missed_reports.map((m) => <div key={m.id} className="small" style={{ padding: "6px 0" }}>{clock(m.media_start)} – {clock(m.media_end)} · reported by {m.by}{m.comment ? ` · “${m.comment}”` : ""}</div>)}
          <p className="note">The analyst will examine these on its next run.</p></div>}
        {candidates.length > 0 && <div className="card"><div className="card-title"><h2>Worth a second look</h2></div>
          <p className="note" style={{ marginBottom: 10 }}>Busy stretches the detector scored low. Not missed fights: places to check.</p>
          <div className="finds">{candidates.slice(0, showAll ? undefined : 2).map((f) => <FindingCard key={f.id} f={f} recId={rec.id} onSeek={seek} onChanged={reloadAn} vision={visionFor(f)} />)}</div>
          {candidates.length > 2 && <button className="ghost" style={{ marginTop: 8 }} onClick={() => setShowAll(!showAll)}>{showAll ? "Show fewer" : `Show ${candidates.length - 2} more`}</button>}</div>}
        <details className="card advanced"><summary><Icon name="info" sm />How to read the scores</summary>
          <p className="note">{ov.explain}</p>
          <p className="note" style={{ marginTop: 8 }}>“Strong fight indication” means a score of {ov.thresholds.strong_wording} or more; “Possible fight activity” means {ov.thresholds.incident} to {ov.thresholds.strong_wording}. Only stretches scoring {ov.thresholds.incident} or more become incidents; nearby ones within {ov.thresholds.merge_s} s are grouped.</p></details>
        <details className="card advanced"><summary><Icon name="grid" sm />Technical details</summary>
          <dl className="kv">
            <dt>Detector</dt><dd>{ov.technical.model_name}<div className="small">{ov.technical.model_version}</div></dd>
            <dt>Weights</dt><dd>{ov.technical.weights_sha256 ? <Hash value={ov.technical.weights_sha256} /> : "—"}</dd>
            <dt>Runtime</dt><dd>{ov.technical.runtime ? Object.entries(ov.technical.runtime).map(([k, v]) => `${k} ${v}`).join(" · ") : "—"}</dd>
            <dt>Pipeline (fixed)</dt><dd>{ov.technical.config.num_frames} frames per {ov.technical.config.window_s} s window, every {ov.technical.config.stride_s} s · {ov.technical.config.size} px {ov.technical.config.crop} crop · threshold {ov.technical.config.review_threshold}</dd>
            <dt>Windows scored</dt><dd>{d.windows_scored}{d.finished_at ? ` · ${fmtTime(d.finished_at)}` : ""}</dd>
            <dt>Analyst</dt><dd>{an?.run ? `measurements only · ${fmtTime(an.run.finished_at)}` : "—"}</dd>
          </dl>
          <p className="note" style={{ marginTop: 8 }}>The centre crop means X3D-M sees only the central square of a wide frame; the left and right edges never reach it.</p>
          {ov.settings.detector_enabled && ov.settings.detector_available && d.run_id && <button style={{ marginTop: 10 }} disabled={!!busy || running} onClick={runDetector}>Run fight detection again</button>}
        </details>
      </aside>
    </div>
  </>;
}

// ---------------------------------------------------------------- other analysis (tracks, rule-based detections)
function OtherAnalysis({ ev, caseId, onChange }: { ev: Evidence; caseId: string; onChange: () => void }) {
  const rec = ev.recording!;
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [overlay, setOverlay] = useState(true);
  const [sel, setSel] = useState<[number, number] | null>(null);
  const [sp] = useSearchParams();
  const { data: events, reload: reloadEvents } = useData(() => api.get<CaseEvent[]>(`/api/cases/${caseId}/events`, { recording_id: rec.id }), [rec.id, rec.analysed_at]);
  const { data: tracks } = useData(() => api.get<Track[]>(`/api/recordings/${rec.id}/tracks`), [rec.id, rec.analysed_at]);
  // Fight detection is X3D-M only; the rule-based "altercation" heuristic is not shown as a fight detector.
  const other = (events || []).filter((e) => e.event_type !== "altercation");
  const startT = Number(sp.get("t") || 0);
  return <div className="split">
    <div className="grid">
      <Panel>
        {["original", "ready"].includes(rec.playback_status) ?
          <VideoPlayer ref={player} src={`/api/recordings/${rec.id}/playback`} recordingId={rec.id} duration={rec.duration_s} showOverlay={overlay}
            highlightTrack={sp.get("track")} selection={sel}
            markers={other.filter((e) => e.media_start !== null).map((e) => ({ id: e.id, start: e.media_start!, end: e.media_end, label: e.label, status: e.review_status }))}
            onTime={setNow} />
          : <div className="banner">Preparing a browser-playable copy. The original file is not modified.</div>}
        <div className="row" style={{ marginTop: 10 }}>
          <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={overlay} onChange={(e) => setOverlay(e.target.checked)} /> Show detected people and vehicles</label>
          <button onClick={() => setSel([now, sel ? sel[1] : now + 5])}>Clip start at {fmtMedia(now)}</button>
          <button disabled={!sel} onClick={() => sel && setSel([sel[0], Math.max(now, sel[0] + 0.5)])}>Clip end at {fmtMedia(now)}</button>
          {startT > 0 && <button onClick={() => player.current?.seek(startT)}>Jump to {fmtMedia(startT)}</button>}
        </div>
        {sel && <ClipRequest ev={ev} sel={sel} onDone={() => setSel(null)} />}
      </Panel>
      <Panel title={`Other detections (${other.length})`} flush>
        <div className="faint" style={{ padding: "0 14px 8px" }}>Rule-based detections (running, falls, loitering). Fight detection (X3D-M) has its own tab; every capability is summarised under Investigation results.</div>
        <table><tbody>{other.map((e) => <tr key={e.id} className="click" onClick={() => player.current?.seek(e.media_start || 0)}>
          <td className="mono">{fmtMedia(e.media_start)}</td><td>{e.label}<div className="faint">{e.description}</div></td>
          <td><Badge value={e.certainty} /></td><td><Badge value={e.review_status} /></td></tr>)}</tbody></table>
        {ev.processing_status !== "analysed" && <Analyse recId={rec.id} onQueued={() => { onChange(); reloadEvents(); }} disabled={!["ready", "failed", "analysed"].includes(ev.processing_status)} />}
      </Panel>
    </div>
    <div className="grid">
      {tracks && tracks.length > 0 && <Panel title={`People and vehicles (${tracks.length})`}>
        <div className="faint" style={{ marginBottom: 8 }}>Track numbers are only valid within this recording. They are not identities.</div>
        <div className="thumbs">{tracks.slice(0, 120).map((t) => <div key={t.id} className="thumb" onClick={() => player.current?.seek(t.best_media_t ?? t.first_media_t)}>
          {t.has_thumbnail ? <img src={`/api/tracks/${t.id}/thumbnail`} alt="" loading="lazy" /> : <div style={{ height: 150 }} />}
          <div><b>{t.class_name} #{t.track_number}</b><br />{fmtMedia(t.first_media_t)}–{fmtMedia(t.last_media_t)}</div></div>)}</div>
      </Panel>}
      {rec.model_info && <Panel title="Analysis provenance"><dl className="kv">
        <dt>Detector</dt><dd>{rec.model_info.detector?.model} on {rec.model_info.detector?.device}, conf ≥ {rec.model_info.detector?.confidence_threshold}</dd>
        <dt>Tracker</dt><dd>ByteTrack, {rec.analysis_params?.sample_fps} fps sampling</dd>
        <dt>Appearance</dt><dd>{rec.model_info.appearance?.backend}</dd>
        <dt>Analysed</dt><dd>{fmtTime(rec.analysed_at)}</dd>
      </dl></Panel>}
    </div>
  </div>;
}

// ---------------------------------------------------------------- evidence record, time, custody
function RecordTab({ ev, caseId, onChange }: { ev: Evidence; caseId: string; onChange: () => void }) {
  const rec = ev.recording;
  return <div className="split">
    <div className="grid">
      {ev.kind === "image" && <Panel><img src={`/api/evidence/${ev.id}/content`} style={{ maxWidth: "100%" }} alt={ev.original_filename} /></Panel>}
      {ev.kind !== "image" && ev.kind !== "video" && <Panel><div className="muted">No preview for this file type. Download the original to view it.</div></Panel>}
      <Panel title="Evidence record"><dl className="kv">
        <dt>Case</dt><dd>{ev.case_number || caseId}</dd><dt>Type</dt><dd>{ev.kind} · {ev.mime_type}</dd>
        <dt>Size</dt><dd>{fmtBytes(ev.size_bytes)}</dd><dt>SHA-256</dt><dd><code style={{ overflowWrap: "anywhere" }}>{ev.sha256}</code></dd>
        <dt>Uploaded</dt><dd>{fmtTime(ev.uploaded_at)} ({label(ev.acquisition)})</dd><dt>Source</dt><dd>{ev.source_description || "—"}</dd>
        <dt>Description</dt><dd>{ev.description || "—"}</dd>
        <dt>Last verified</dt><dd>{ev.last_verified_at ? <>{fmtTime(ev.last_verified_at)} {ev.last_verified_ok ? <Badge value="match" tone="ok" /> : <Badge value="MISMATCH" tone="bad" />}</> : "never"}</dd>
      </dl>
        <div className="row" style={{ marginTop: 12 }}><Verify id={ev.id} onDone={onChange} /><Transfer id={ev.id} /></div>
      </Panel>
      {rec && <RecordingTime ev={ev} onChange={onChange} />}
    </div>
    <div className="grid"><Custody id={ev.id} /></div>
  </div>;
}

function Analyse({ recId, onQueued, disabled }: { recId: string; onQueued: () => void; disabled: boolean }) {
  const [evs, setEvs] = useState(["running", "fall", "altercation", "loitering"]);
  const [fps, setFps] = useState(5); const [dwell, setDwell] = useState(60);
  const [job, setJob] = useState<Job | null>(null); const [err, setErr] = useState<string | null>(null);
  const toggle = (e: string) => setEvs(evs.includes(e) ? evs.filter((x) => x !== e) : [...evs, e]);
  const go = async () => { try { setJob(await api.post<Job>(`/api/recordings/${recId}/analyse`, { sample_fps: fps, events: evs, loitering_seconds: dwell })); onQueued(); } catch (x: any) { setErr(x.message); } };
  return <div style={{ padding: 12, borderTop: "1px solid var(--line)" }} className="form">
    <h3>Run AI analysis</h3>
    <div className="row">{["running", "fall", "altercation", "loitering"].map((e) => <label key={e} className="row"><input type="checkbox" style={{ width: "auto" }} checked={evs.includes(e)} onChange={() => toggle(e)} />{e}</label>)}</div>
    <div className="row"><Field label="Sampling fps"><input type="number" min={1} max={30} value={fps} onChange={(e) => setFps(+e.target.value)} /></Field>
      <Field label="Loitering threshold (s)"><input type="number" min={5} value={dwell} onChange={(e) => setDwell(+e.target.value)} /></Field></div>
    <div className="row"><button className="primary" disabled={disabled || !!job} onClick={go}>Queue analysis</button>{job && <span className="faint">Queued — progress updates automatically.</span>}{err && <span className="err">{err}</span>}</div>
    <div className="faint">Running, fall and altercation are rule-based heuristics; their output is "suspected" and needs review.</div>
  </div>;
}

function ClipRequest({ ev, sel, onDone }: { ev: Evidence; sel: [number, number]; onDone: () => void }) {
  const [reason, setReason] = useState(""); const [msg, setMsg] = useState<string | null>(null);
  const go = async () => { try { await api.post(`/api/evidence/${ev.id}/clips`, { media_start: sel[0], media_end: sel[1], reason }); setMsg("Clip queued; it will appear with its own SHA-256 and a link to this source."); setTimeout(onDone, 2500); } catch (x: any) { setMsg(x.message); } };
  return <div className="row" style={{ marginTop: 8 }}><span className="mono">{fmtMedia(sel[0])} → {fmtMedia(sel[1])}</span><input placeholder="Reason for clip" value={reason} onChange={(e) => setReason(e.target.value)} style={{ flex: 1 }} /><button className="primary" onClick={go}>Extract clip</button><button onClick={onDone}>Cancel</button>{msg && <span className="faint">{msg}</span>}</div>;
}

function Verify({ id, onDone }: { id: string; onDone: () => void }) {
  const [r, setR] = useState<any>(null);
  return <><button onClick={async () => { setR(await api.post(`/api/evidence/${id}/verify`)); onDone(); }}>Re-verify SHA-256</button>{r && (r.ok ? <Badge value="hash matches" tone="ok" /> : <Badge value="HASH MISMATCH" tone="bad" />)}</>;
}

function Transfer({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const { data: dir } = useData(() => open ? api.get<UserBrief[]>("/api/users/directory") : Promise.resolve([]), [open]);
  const [f, setF] = useState({ to_user_id: "", to_external: "", purpose: "" }); const [msg, setMsg] = useState<string | null>(null);
  if (!open) return <button onClick={() => setOpen(true)}>Record transfer</button>;
  const go = async () => { try { await api.post(`/api/evidence/${id}/transfer`, { to_user_id: f.to_user_id || null, to_external: f.to_external || null, purpose: f.purpose }); setMsg("Transfer recorded in chain of custody."); } catch (x: any) { setMsg(x.message); } };
  return <div className="form" style={{ width: "100%", marginTop: 8 }}>
    <select value={f.to_user_id} onChange={(e) => setF({ ...f, to_user_id: e.target.value })}><option value="">Internal recipient…</option>{dir?.map((u) => <option key={u.id} value={u.id}>{u.full_name}</option>)}</select>
    <input placeholder="or external recipient (e.g. Forensic Lab ref)" value={f.to_external} onChange={(e) => setF({ ...f, to_external: e.target.value })} />
    <input placeholder="Purpose *" value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} />
    <div className="row"><button className="primary" disabled={!f.purpose} onClick={go}>Record</button><button onClick={() => setOpen(false)}>Close</button>{msg && <span className="faint">{msg}</span>}</div></div>;
}

function RecordingTime({ ev, onChange }: { ev: Evidence; onChange: () => void }) {
  const rec = ev.recording!;
  const { data: corr, reload } = useData(() => api.get<any[]>(`/api/recordings/${rec.id}/timestamp-corrections`), [rec.id]);
  const [start, setStart] = useState(toLocalInput(rec.reported_start)); const [off, setOff] = useState(0); const [reason, setReason] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const setReported = async () => { try { await api.patch(`/api/evidence/${ev.id}/metadata`, { reported_start: fromLocalInput(start) }); onChange(); } catch (x: any) { setErr(x.message); } };
  const addCorr = async () => { try { await api.post(`/api/recordings/${rec.id}/timestamp-corrections`, { offset_seconds: off, reason }); setReason(""); reload(); onChange(); } catch (x: any) { setErr(x.message); } };
  return <Panel title="Recording time">
    <dl className="kv">
      <dt>Embedded metadata</dt><dd>{rec.metadata_start ? fmtTime(rec.metadata_start) : "none"}</dd>
      <dt>Reported start</dt><dd>{rec.reported_start ? fmtTime(rec.reported_start) : "unknown"} <span className="faint">({rec.start_source})</span></dd>
      <dt>Active offset</dt><dd>{rec.active_offset_seconds ? `${rec.active_offset_seconds > 0 ? "+" : ""}${rec.active_offset_seconds}s` : "none"}</dd>
      <dt>Corrected start</dt><dd>{rec.corrected_start ? fmtTime(rec.corrected_start) : "—"}</dd>
      <dt>Video</dt><dd>{rec.width}×{rec.height} · {rec.fps?.toFixed(2)} fps · {rec.codec} · {rec.duration_s?.toFixed(1)}s</dd>
    </dl>
    {!rec.start_locked ? <div className="form" style={{ marginTop: 10 }}>
      <Field label="Set the camera's on-screen start time (as recorded, not corrected)"><input type="datetime-local" step="1" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
      <div><button disabled={!start} onClick={setReported}>Set start time</button></div></div>
      : <div className="form" style={{ marginTop: 10 }}>
        <div className="faint">The reported start is locked. Record a clock correction instead — the original value is kept.</div>
        <div className="row"><Field label="Offset seconds (+/-)"><input type="number" value={off} onChange={(e) => setOff(+e.target.value)} /></Field>
          <Field label="Reason / basis *"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. DVR clock 95 s fast vs NTP" /></Field></div>
        <div><button disabled={reason.length < 5} onClick={addCorr}>Record correction</button></div></div>}
    {corr?.map((c) => <div key={c.id} className="faint" style={{ marginTop: 6 }}>{fmtTime(c.created_at)} · {c.offset_seconds > 0 ? "+" : ""}{c.offset_seconds}s · {c.status} · {c.reason}</div>)}
    {err && <div className="err">{err}</div>}
  </Panel>;
}

function Custody({ id }: { id: string }) {
  const { data } = useData(() => api.get<any[]>(`/api/evidence/${id}/custody`), [id]);
  return <Panel title="Chain of custody" flush>
    <div className="custody">{data?.map((c) => <div key={c.id} className="custody-row">
      <span className="custody-dot" aria-hidden="true" />
      <div style={{ minWidth: 0 }}>
        <div className="spread" style={{ gap: 10 }}><b>{label(c.action)}</b><span className="faint mono" style={{ fontSize: 12 }}>{fmtTime(c.at)}</span></div>
        <div className="faint">{c.actor?.full_name || "system"}</div>
        {c.sha256_observed && <div style={{ marginTop: 6 }}><Hash value={c.sha256_observed} /></div>}
      </div></div>)}</div>
  </Panel>;
}
