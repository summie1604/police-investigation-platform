import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, uploadEvidence } from "../../api/client";
import { fmtBytes, fmtTime } from "../../api/format";
import type { Camera, Case, Evidence } from "../../api/types";
import { Badge, Empty, Field, Hash, Loading, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

const busy = (e: Evidence[]) => e.some((x) => ["queued", "processing"].includes(x.processing_status));

export default function EvidenceTab({ c }: { c: Case }) {
  const { data, error, reload } = useData(() => api.get<Evidence[]>(`/api/cases/${c.id}/evidence`), [c.id], 3000, busy);
  const canEdit = c.my_role === "lead" || c.my_role === "investigator";
  return (
    <div className="grid">
      {canEdit && <Uploader c={c} onDone={reload} />}
      <Panel title="Evidence register" flush>
        {!data ? <Loading error={error} /> : data.length ? <table><thead><tr><th>No.</th><th>File</th><th>Type</th><th>Camera / recording start</th><th>Size</th><th>SHA-256</th><th>Integrity</th><th>Processing</th></tr></thead><tbody>
          {data.map((e) => <tr key={e.id}>
            <td className="mono">{e.evidence_number}</td>
            <td><Link to={`/cases/${c.id}/evidence/${e.id}`}>{e.original_filename}</Link><div className="faint">{fmtTime(e.uploaded_at)} · {e.acquisition.replace("_", " ")}</div></td>
            <td>{e.kind}</td>
            <td>{e.recording ? <>{e.recording.camera_label || (e.recording.camera_id ? "registered camera" : <span className="faint">unattributed</span>)}
              <div className="faint">{e.recording.reported_start ? fmtTime(e.recording.corrected_start) + (e.recording.active_offset_seconds ? " (corrected)" : "") : "start time unknown"} · {e.recording.duration_s?.toFixed(0)}s</div></> : "—"}</td>
            <td className="num">{fmtBytes(e.size_bytes)}</td>
            <td><Hash value={e.sha256} /></td>
            <td>{e.last_verified_ok === null ? <Badge value="not verified" tone="" /> : e.last_verified_ok ? <Badge value="verified" tone="ok" /> : <Badge value="MISMATCH" tone="bad" />}</td>
            <td><Badge value={e.processing_status} />{e.status_message && <div className="faint" style={{ maxWidth: 260 }}>{e.status_message}</div>}</td>
          </tr>)}
        </tbody></table> : <Empty>No evidence yet.</Empty>}
      </Panel>
    </div>
  );
}

function Uploader({ c, onDone }: { c: Case; onDone: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const { data: cams } = useData(() => api.get<Camera[]>("/api/cameras/registry"), []);
  const [files, setFiles] = useState<File[]>([]);
  const [meta, setMeta] = useState({ description: "", source_description: "", camera_id: "", camera_label: "" });
  const [progress, setProgress] = useState<Record<string, number>>({});
  const [errors, setErrors] = useState<string[]>([]);
  const [working, setWorking] = useState(false);
  const go = async () => {
    setWorking(true); setErrors([]);
    for (const f of files) {
      try {
        await uploadEvidence(c.id, f, meta, (p) => setProgress((s) => ({ ...s, [f.name]: p })));
        if (meta.camera_id) await api.post(`/api/cases/${c.id}/cameras/${meta.camera_id}`).catch(() => null);
      } catch (x: any) { setErrors((e) => [...e, `${f.name}: ${x.message}`]); }
    }
    setWorking(false); setFiles([]); setProgress({}); onDone();
  };
  return (
    <Panel title="Add evidence">
      <div className="grid g4">
        <Field label="Files (video, image, document)"><input ref={input} type="file" multiple onChange={(e) => setFiles(Array.from(e.target.files || []))} /></Field>
        <Field label="Source / provenance"><input placeholder="e.g. Shop DVR, exported by owner" value={meta.source_description} onChange={(e) => setMeta({ ...meta, source_description: e.target.value })} /></Field>
        <Field label="Registered camera (optional)"><select value={meta.camera_id} onChange={(e) => setMeta({ ...meta, camera_id: e.target.value })}><option value="">—</option>{cams?.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</select></Field>
        <Field label="Camera label if not registered"><input value={meta.camera_label} onChange={(e) => setMeta({ ...meta, camera_label: e.target.value })} /></Field>
      </div>
      <div style={{ marginTop: 10 }}><Field label="Description"><input value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} /></Field></div>
      {files.map((f) => <div key={f.name} className="row" style={{ marginTop: 8 }}><span style={{ minWidth: 260 }}>{f.name} <span className="faint">{fmtBytes(f.size)}</span></span>
        <div className="progress" style={{ flex: 1 }}><i style={{ width: `${(progress[f.name] || 0) * 100}%` }} /></div></div>)}
      {errors.map((e) => <div key={e} className="err">{e}</div>)}
      <div className="row" style={{ marginTop: 10 }}>
        <button className="primary" disabled={!files.length || working} onClick={go}>{working ? "Uploading & hashing…" : `Upload ${files.length || ""}`}</button>
        <span className="faint">Originals are stored unchanged and read-only; SHA-256 is computed during upload.</span>
      </div>
    </Panel>
  );
}
