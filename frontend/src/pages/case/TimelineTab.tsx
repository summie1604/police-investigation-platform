import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtMedia, fmtTime, fromLocalInput, label } from "../../api/format";
import type { Case, Evidence, TimelineItem } from "../../api/types";
import { Badge, Empty, Field, Loading, Panel } from "../../components/ui";
import VideoPlayer, { PlayerHandle } from "../../components/VideoPlayer";
import { useData } from "../../state/useData";

const KINDS = ["recording", "event", "appearance", "person_match", "note", "evidence_added", "case_action"];

export default function TimelineTab({ c }: { c: Case }) {
  const [f, setF] = useState({ start: "", end: "", camera_id: "", event_type: "", evidence_id: "", kinds: ["recording", "event", "person_match", "note"] });
  const { data: evidence } = useData(() => api.get<Evidence[]>(`/api/cases/${c.id}/evidence`), [c.id]);
  const { data: cams } = useData(() => api.get<any[]>(`/api/cases/${c.id}/cameras`), [c.id]);
  const { data, error } = useData(() => api.get<{ items: TimelineItem[]; notes: string[] }>(`/api/cases/${c.id}/timeline`, {
    start: fromLocalInput(f.start), end: fromLocalInput(f.end), camera_id: f.camera_id, event_type: f.event_type, evidence_id: f.evidence_id,
    kinds: f.kinds.join(","), include_tracks: f.kinds.includes("appearance"),
  }), [c.id, JSON.stringify(f)]);
  const videos = (evidence || []).filter((e) => e.recording && ["original", "ready"].includes(e.recording.playback_status));
  const toggle = (k: string) => setF({ ...f, kinds: f.kinds.includes(k) ? f.kinds.filter((x) => x !== k) : [...f.kinds, k] });
  return (
    <div className="grid">
      <Panel title="Filters">
        <div className="grid g4">
          <Field label="From (local)"><input type="datetime-local" step="1" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} /></Field>
          <Field label="To (local)"><input type="datetime-local" step="1" value={f.end} onChange={(e) => setF({ ...f, end: e.target.value })} /></Field>
          <Field label="Camera"><select value={f.camera_id} onChange={(e) => setF({ ...f, camera_id: e.target.value })}><option value="">All</option>{cams?.map((k) => <option key={k.camera_id} value={k.camera_id}>{k.name}</option>)}</select></Field>
          <Field label="Evidence source"><select value={f.evidence_id} onChange={(e) => setF({ ...f, evidence_id: e.target.value })}><option value="">All</option>{evidence?.filter((e) => e.recording).map((e) => <option key={e.id} value={e.id}>{e.evidence_number} {e.original_filename}</option>)}</select></Field>
          <Field label="Event type"><select value={f.event_type} onChange={(e) => setF({ ...f, event_type: e.target.value })}><option value="">All</option>{["running", "fall", "altercation", "loitering", "line_crossing", "occupancy"].map((t) => <option key={t}>{t}</option>)}</select></Field>
        </div>
        <div className="row" style={{ marginTop: 10 }}>{KINDS.map((k) => <label key={k} className="row"><input type="checkbox" style={{ width: "auto" }} checked={f.kinds.includes(k)} onChange={() => toggle(k)} />{label(k)}</label>)}</div>
        {data?.notes && <div className="faint" style={{ marginTop: 8 }}>{data.notes.join(" ")}</div>}
      </Panel>
      <div className="split">
        <div>{!data ? <Loading error={error} /> : data.items.length ? <div className="tl">{data.items.map((i, n) => <Item key={n} i={i} caseId={c.id} />)}</div> : <Empty>No timeline items for these filters.</Empty>}</div>
        <Compare videos={videos} />
      </div>
    </div>
  );
}

function Item({ i, caseId }: { i: TimelineItem; caseId: string }) {
  const link = i.source?.evidence_id ? `/cases/${caseId}/evidence/${i.source.evidence_id}?t=${i.media_t ?? 0}${i.track_id ? `&track=${i.track_id}` : ""}` : null;
  return (
    <div className={`tl-item ${i.kind} ${i.review_status || ""}`}>
      <div className="spread">
        <span className="tl-time">{i.time_known ? fmtTime(i.effective_time) : "time unknown"}{i.clock_corrected && <span title={`includes ${i.clock_offset_s}s approved correction`}> *</span>}
          {i.media_t !== null && i.source?.evidence_number && <span className="faint"> · {i.source.evidence_number} @ {fmtMedia(i.media_t)}</span>}</span>
        <span className="row">{i.certainty && <Badge value={i.certainty} />}{i.review_status && <Badge value={i.review_status} />}<Badge value={i.kind} tone="" /></span>
      </div>
      <div style={{ marginTop: 3 }}>{link ? <Link to={link}>{i.title || label(i.kind)}</Link> : i.title || label(i.kind)}
        {i.source?.camera && <span className="muted"> · {i.source.camera}</span>}</div>
      {(i.description || i.body) && <div className="faint" style={{ marginTop: 2 }}>{i.description || i.body}</div>}
    </div>
  );
}

/** Side-by-side comparison of two recordings, optionally locked together by effective (corrected) time. */
function Compare({ videos }: { videos: Evidence[] }) {
  const [a, setA] = useState(""); const [b, setB] = useState(""); const [sync, setSync] = useState(true);
  const pa = useRef<PlayerHandle>(null), pb = useRef<PlayerHandle>(null);
  const ea = videos.find((v) => v.id === a), eb = videos.find((v) => v.id === b);
  const startMs = (e?: Evidence) => e?.recording?.corrected_start ? new Date(e.recording.corrected_start).getTime() : null;
  const offset = startMs(ea) !== null && startMs(eb) !== null ? (startMs(ea)! - startMs(eb)!) / 1000 : null;
  const follow = (t: number) => { if (sync && offset !== null && pb.current && Math.abs(pb.current.time() - (t + offset)) > 0.5) pb.current.seek(Math.max(0, t + offset)); };
  return (
    <Panel title="Compare footage">
      <div className="form">
        <select value={a} onChange={(e) => setA(e.target.value)}><option value="">Recording A…</option>{videos.map((v) => <option key={v.id} value={v.id}>{v.evidence_number} {v.recording?.camera_label || v.original_filename}</option>)}</select>
        {ea && <VideoPlayer ref={pa} src={`/api/recordings/${ea.recording!.id}/playback`} recordingId={ea.recording!.id} duration={ea.recording!.duration_s} onTime={follow} />}
        <select value={b} onChange={(e) => setB(e.target.value)}><option value="">Recording B…</option>{videos.map((v) => <option key={v.id} value={v.id}>{v.evidence_number} {v.recording?.camera_label || v.original_filename}</option>)}</select>
        {eb && <VideoPlayer ref={pb} src={`/api/recordings/${eb.recording!.id}/playback`} recordingId={eb.recording!.id} duration={eb.recording!.duration_s} />}
        {ea && eb && <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={sync} disabled={offset === null} onChange={(e) => setSync(e.target.checked)} />
          Lock B to A by corrected wall-clock time {offset === null ? "(unavailable: a start time is unknown)" : `(B = A ${offset >= 0 ? "+" : ""}${offset.toFixed(1)}s)`}</label>}
        <div className="faint">Synchronisation relies on each recording's reported start and approved corrections; camera clocks may still differ.</div>
      </div>
    </Panel>
  );
}
