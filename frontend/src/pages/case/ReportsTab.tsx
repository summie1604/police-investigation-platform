import { useState } from "react";
import { api } from "../../api/client";
import { fmtTime } from "../../api/format";
import type { Case } from "../../api/types";
import { Empty, Field, Hash, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

export default function ReportsTab({ c }: { c: Case }) {
  const { data, reload } = useData(() => api.get<any[]>(`/api/cases/${c.id}/reports`), [c.id]);
  const [title, setTitle] = useState("Investigation report");
  const [sel, setSel] = useState<string | null>(null);
  const [f, setF] = useState({ investigator_summary: "", investigator_conclusions: "", include_ai_observations: true, include_rejected_events: false });
  const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const canEdit = c.my_role === "lead" || c.my_role === "investigator";
  const create = async () => { const r = await api.post<any>(`/api/cases/${c.id}/reports`, { title }); setSel(r.id); reload(); };
  const gen = async () => { setBusy(true); setErr(null); try { await api.post(`/api/reports/${sel}/versions`, f); reload(); } catch (x: any) { setErr(x.message); } finally { setBusy(false); } };
  const report = data?.find((r) => r.id === sel);
  return (
    <div className="split">
      <div className="grid">
        {data?.length ? data.map((r) => <Panel key={r.id} title={r.title} actions={<button onClick={() => setSel(r.id)}>New version</button>}>
          {r.versions.length ? <table><thead><tr><th>Version</th><th>Generated</th><th>By</th><th>PDF SHA-256</th><th /></tr></thead><tbody>
            {r.versions.map((v: any) => <tr key={v.id}><td>v{v.version}</td><td>{fmtTime(v.generated_at)}</td><td>{v.generated_by}</td><td>{v.pdf_sha256 && <Hash value={v.pdf_sha256} />}</td>
              <td><a href={`/api/report-versions/${v.id}/pdf`}><button>Export PDF</button></a></td></tr>)}</tbody></table> : <Empty>No versions yet.</Empty>}
        </Panel>) : <Empty>No reports yet.</Empty>}
      </div>
      {canEdit && <Panel title={report ? `New version of “${report.title}”` : "Create report"}>
        {!report ? <div className="form"><Field label="Title"><input value={title} onChange={(e) => setTitle(e.target.value)} /></Field><div><button className="primary" onClick={create}>Create</button></div></div> :
          <div className="form">
            <div className="faint">Each version is an immutable snapshot of the case. Investigator text (blue in the PDF) is kept separate from machine-generated observations (amber).</div>
            <Field label="Investigation summary (investigator-authored)"><textarea rows={6} value={f.investigator_summary} onChange={(e) => setF({ ...f, investigator_summary: e.target.value })} /></Field>
            <Field label="Investigator conclusions"><textarea rows={6} value={f.investigator_conclusions} onChange={(e) => setF({ ...f, investigator_conclusions: e.target.value })} /></Field>
            <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={f.include_ai_observations} onChange={(e) => setF({ ...f, include_ai_observations: e.target.checked })} />Include automated observations section</label>
            <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={f.include_rejected_events} onChange={(e) => setF({ ...f, include_rejected_events: e.target.checked })} />Include rejected events</label>
            {err && <div className="err">{err}</div>}
            <div className="row"><button className="primary" disabled={busy} onClick={gen}>{busy ? "Generating…" : "Generate version + PDF"}</button><button onClick={() => setSel(null)}>Cancel</button></div>
          </div>}
      </Panel>}
    </div>
  );
}
