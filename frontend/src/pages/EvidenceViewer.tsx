import { useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { fmtBytes, fmtMedia, fmtTime, fromLocalInput, label, toLocalInput } from "../api/format";
import type { CaseEvent, Evidence, Job, Track, UserBrief } from "../api/types";
import { Badge, Field, Hash, Loading, PageHead, Panel } from "../components/ui";
import VideoPlayer, { PlayerHandle } from "../components/VideoPlayer";
import { useData } from "../state/useData";

export default function EvidenceViewer() {
  const { caseId, evidenceId } = useParams();
  const [sp] = useSearchParams();
  const player = useRef<PlayerHandle>(null);
  const [now, setNow] = useState(0);
  const [overlay, setOverlay] = useState(true);
  const [sel, setSel] = useState<[number, number] | null>(null);
  const { data: ev, error, reload } = useData(() => api.get<Evidence>(`/api/evidence/${evidenceId}`), [evidenceId], 3000,
    (e) => ["queued", "processing"].includes(e.processing_status) || e.recording?.playback_status === "pending");
  const rec = ev?.recording;
  const { data: events, reload: reloadEvents } = useData(() => rec ? api.get<CaseEvent[]>(`/api/cases/${caseId}/events`, { recording_id: rec.id }) : Promise.resolve([]), [rec?.id, rec?.analysed_at]);
  const { data: tracks } = useData(() => rec ? api.get<Track[]>(`/api/recordings/${rec.id}/tracks`) : Promise.resolve([]), [rec?.id, rec?.analysed_at]);
  if (!ev) return <div className="page"><Loading error={error} /></div>;
  const playable = rec ? `/api/recordings/${rec.id}/playback` : ev.kind === "image" ? `/api/evidence/${ev.id}/content` : null;
  const startT = Number(sp.get("t") || 0);
  return (
    <div className="page">
      <PageHead title={<>{ev.evidence_number} · {ev.original_filename}</>} sub={<Link to={`/cases/${caseId}/evidence`}>← Evidence register</Link>}
        actions={<><Badge value={ev.processing_status} /><a href={`/api/evidence/${ev.id}/content?download=true`}><button>Download original</button></a></>} />
      {ev.status_message && <div className={`banner ${ev.processing_status === "failed" || ev.processing_status === "invalid" ? "red" : ""}`}>{ev.status_message}</div>}
      <div className="split">
        <div className="grid">
          {ev.kind === "video" && rec ? <Panel>
            {["original", "ready"].includes(rec.playback_status) ?
              <VideoPlayer ref={player} src={playable!} recordingId={rec.id} duration={rec.duration_s} showOverlay={overlay}
                highlightTrack={sp.get("track")} selection={sel}
                markers={(events || []).filter((e) => e.media_start !== null).map((e) => ({ id: e.id, start: e.media_start!, end: e.media_end, label: e.label, status: e.review_status }))}
                onTime={setNow} />
              : <div className="banner">{rec.playback_status === "failed" ? "A browser playback copy could not be made. Download the original to view it."
                : "Preparing a browser-playable copy (H.264). The original file is not modified."}</div>}
            <div className="row" style={{ marginTop: 8 }}>
              <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={overlay} onChange={(e) => setOverlay(e.target.checked)} /> Detection overlay</label>
              <button onClick={() => setSel([now, sel ? sel[1] : now + 5])}>Clip start @ {fmtMedia(now)}</button>
              <button disabled={!sel} onClick={() => sel && setSel([sel[0], Math.max(now, sel[0] + 0.5)])}>Clip end @ {fmtMedia(now)}</button>
              {startT > 0 && <button onClick={() => player.current?.seek(startT)}>Jump to {fmtMedia(startT)}</button>}
            </div>
            {sel && <ClipRequest ev={ev} sel={sel} onDone={() => setSel(null)} />}
          </Panel> : ev.kind === "image" ? <Panel><img src={playable!} style={{ maxWidth: "100%" }} alt={ev.original_filename} /></Panel> : <Panel><div className="muted">No preview for this file type. Download the original to view.</div></Panel>}
          {rec && <Panel title={`Events in this recording (${events?.length ?? 0})`} flush>
            <table><tbody>{events?.map((e) => <tr key={e.id} className="click" onClick={() => player.current?.seek(e.media_start || 0)}>
              <td className="mono">{fmtMedia(e.media_start)}</td><td>{e.label}<div className="faint">{e.description}</div></td>
              <td><Badge value={e.certainty} /></td><td><Badge value={e.review_status} /></td></tr>)}</tbody></table>
            {rec && ev.processing_status !== "analysed" && <Analyse recId={rec.id} onQueued={() => { reload(); reloadEvents(); }} disabled={!["ready", "failed", "analysed"].includes(ev.processing_status)} />}
          </Panel>}
          {rec && tracks && tracks.length > 0 && <Panel title={`Tracks (${tracks.length})`}>
            <div className="faint" style={{ marginBottom: 8 }}>Track numbers are only valid within this recording. They are not identities.</div>
            <div className="thumbs">{tracks.slice(0, 120).map((t) => <div key={t.id} className="thumb" onClick={() => player.current?.seek(t.best_media_t ?? t.first_media_t)}>
              {t.has_thumbnail ? <img src={`/api/tracks/${t.id}/thumbnail`} alt="" loading="lazy" /> : <div style={{ height: 150 }} />}
              <div><b>{t.class_name} #{t.track_number}</b><br />{fmtMedia(t.first_media_t)}–{fmtMedia(t.last_media_t)}<br /><span className="faint">conf ≤ {t.max_confidence.toFixed(2)} · {t.dominant_color}</span></div></div>)}</div>
          </Panel>}
        </div>
        <div className="grid">
          <Panel title="Evidence record"><dl className="kv">
            <dt>Case</dt><dd>{ev.case_number || caseId}</dd><dt>Type</dt><dd>{ev.kind} · {ev.mime_type}</dd>
            <dt>Size</dt><dd>{fmtBytes(ev.size_bytes)}</dd><dt>SHA-256</dt><dd><code style={{ overflowWrap: "anywhere" }}>{ev.sha256}</code></dd>
            <dt>Uploaded</dt><dd>{fmtTime(ev.uploaded_at)} ({label(ev.acquisition)})</dd><dt>Source</dt><dd>{ev.source_description || "—"}</dd>
            <dt>Description</dt><dd>{ev.description || "—"}</dd>
            <dt>Last verified</dt><dd>{ev.last_verified_at ? <>{fmtTime(ev.last_verified_at)} {ev.last_verified_ok ? <Badge value="match" tone="ok" /> : <Badge value="MISMATCH" tone="bad" />}</> : "never"}</dd>
          </dl>
            <div className="row" style={{ marginTop: 10 }}><Verify id={ev.id} onDone={reload} /><Transfer id={ev.id} /></div>
          </Panel>
          {rec && <RecordingTime ev={ev} onChange={reload} />}
          {rec?.model_info && <Panel title="Analysis provenance"><dl className="kv">
            <dt>Detector</dt><dd>{rec.model_info.detector?.model} on {rec.model_info.detector?.device}, conf ≥ {rec.model_info.detector?.confidence_threshold}</dd>
            <dt>Tracker</dt><dd>ByteTrack, {rec.analysis_params?.sample_fps} fps sampling</dd>
            <dt>Appearance</dt><dd>{rec.model_info.appearance?.backend}</dd>
            <dt>Analysers</dt><dd>{(rec.model_info.event_analysers || []).join(", ")}</dd>
            <dt>Analysed</dt><dd>{fmtTime(rec.analysed_at)}</dd>
          </dl><div className="faint" style={{ marginTop: 8 }}>{rec.model_info.appearance?.limitation}</div></Panel>}
          <Custody id={ev.id} />
        </div>
      </div>
    </div>
  );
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
    <table><tbody>{data?.map((c) => <tr key={c.id}><td className="faint mono" style={{ whiteSpace: "nowrap" }}>{fmtTime(c.at)}</td><td>{label(c.action)}<div className="faint">{c.actor?.full_name || "system"}</div></td>
      <td>{c.sha256_observed && <Hash value={c.sha256_observed} />}</td></tr>)}</tbody></table>
  </Panel>;
}
