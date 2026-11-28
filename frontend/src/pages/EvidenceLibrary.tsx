import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { fmtBytes, fmtTime } from "../api/format";
import type { Evidence } from "../api/types";
import { Badge, Empty, Hash, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";

export default function EvidenceLibrary() {
  const [q, setQ] = useState(""); const [kind, setKind] = useState("");
  const { data, error } = useData(() => api.get<Evidence[]>("/api/evidence", { q, kind }), [q, kind]);
  return (
    <div className="page">
      <PageHead title="Evidence Library" sub="All evidence in the investigations you are assigned to" />
      <div className="row" style={{ marginBottom: 12 }}>
        <input placeholder="Filename, evidence number or SHA-256" value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 360 }} />
        <select value={kind} onChange={(e) => setKind(e.target.value)} style={{ maxWidth: 160 }}><option value="">All types</option>{["video", "image", "document"].map((k) => <option key={k}>{k}</option>)}</select>
      </div>
      <Panel flush>{!data ? <Loading error={error} /> : data.length ? <table><thead><tr><th>Case</th><th>No.</th><th>File</th><th>Type</th><th>Size</th><th>Uploaded</th><th>SHA-256</th><th>Status</th></tr></thead><tbody>
        {data.map((e) => <tr key={e.id}><td><Link className="mono" to={`/cases/${e.case_id}`}>{e.case_number}</Link></td><td className="mono">{e.evidence_number}</td>
          <td><Link to={`/cases/${e.case_id}/evidence/${e.id}`}>{e.original_filename}</Link></td><td>{e.kind}</td><td className="num">{fmtBytes(e.size_bytes)}</td>
          <td className="faint">{fmtTime(e.uploaded_at)}</td><td><Hash value={e.sha256} /></td><td><Badge value={e.processing_status} /></td></tr>)}
      </tbody></table> : <Empty>No evidence found.</Empty>}</Panel>
    </div>
  );
}
