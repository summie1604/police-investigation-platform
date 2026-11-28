import { Link } from "react-router-dom";
import { api } from "../api/client";
import { fmtTime, label } from "../api/format";
import { Badge, Empty, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";

export default function Dashboard() {
  const { data, error } = useData(() => api.get<any>("/api/dashboard"), [], 5000);
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const pending = data.pending_reviews.reduce((a: number, p: any) => a + p.count, 0);
  return (
    <div className="page">
      <PageHead title="Dashboard" sub="Your investigations, evidence processing and review queue" actions={<Link to="/cases"><button className="primary">New investigation</button></Link>} />
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Panel><div className="stat"><b>{data.active_cases.length}</b><span>Active investigations</span></div></Panel>
        <Panel><div className="stat"><b>{data.jobs.length}</b><span>Processing jobs running/queued</span></div></Panel>
        <Panel><div className="stat"><b>{pending}</b><span>Machine-flagged events awaiting review</span></div></Panel>
        <Panel><div className="stat"><b>{data.cameras.online}/{data.cameras.total}</b><span>Cameras online · {data.cameras.recording} recording · {data.cameras.analysing} analysing</span></div></Panel>
      </div>
      <div className="grid g2">
        <Panel title="Active investigations" flush>
          {data.active_cases.length ? <table><thead><tr><th>Case</th><th>Title</th><th>Status</th><th>Updated</th></tr></thead><tbody>
            {data.active_cases.map((c: any) => <tr key={c.id}><td><Link to={`/cases/${c.id}`} className="mono">{c.case_number}</Link></td><td>{c.title}</td><td><Badge value={c.status} /></td><td className="faint">{fmtTime(c.updated_at)}</td></tr>)}
          </tbody></table> : <Empty>No active investigations.</Empty>}
        </Panel>
        <Panel title="Recently accessed" flush>
          {data.recent_cases.length ? <table><tbody>{data.recent_cases.map((c: any) => <tr key={c.id}><td><Link to={`/cases/${c.id}`} className="mono">{c.case_number}</Link></td><td>{c.title}</td><td className="faint">{fmtTime(c.last_accessed_at)}</td></tr>)}</tbody></table> : <Empty>Nothing yet.</Empty>}
        </Panel>
        <Panel title="Evidence processing" flush>
          {data.jobs.length + data.processing.length ? <table><thead><tr><th>Item</th><th>Status</th><th>Progress</th></tr></thead><tbody>
            {data.jobs.map((j: any) => <tr key={j.id}><td>{label(j.type)} <span className="faint">{j.message}</span></td><td><Badge value={j.status} /></td><td style={{ width: 140 }}><div className="progress"><i style={{ width: `${Math.round(j.progress * 100)}%` }} /></div></td></tr>)}
            {data.processing.filter((e: any) => e.status === "failed").map((e: any) => <tr key={e.id}><td><Link to={`/cases/${e.case_id}/evidence/${e.id}`}>{e.evidence_number} {e.filename}</Link><div className="faint">{e.message}</div></td><td><Badge value={e.status} /></td><td /></tr>)}
          </tbody></table> : <Empty>No processing in progress.</Empty>}
        </Panel>
        <Panel title="Pending event reviews" flush>
          {data.pending_reviews.length ? <table><tbody>{data.pending_reviews.map((p: any) => <tr key={p.case_id}><td><Link to={`/cases/${p.case_id}/events`}>{p.case_number || "case"}</Link></td><td className="num">{p.count} to review</td></tr>)}</tbody></table> : <Empty>Review queue is empty.</Empty>}
        </Panel>
      </div>
    </div>
  );
}
