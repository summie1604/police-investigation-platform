import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Case } from "../api/types";
import { Badge, Empty, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";

const TITLES: Record<string, string> = { timeline: "Timeline", people: "Person Search", assistant: "AI Investigation Assistant", reports: "Reports" };

/** Case-scoped tools always work inside one case; this page picks the case. */
export default function CasePicker() {
  const { tab = "timeline" } = useParams();
  const { data, error } = useData(() => api.get<Case[]>("/api/cases"), []);
  return (
    <div className="page">
      <PageHead title={TITLES[tab] || tab} sub="Choose an investigation — these tools only ever operate within a single case." />
      <Panel flush>{!data ? <Loading error={error} /> : data.length ? <table><tbody>{data.map((c) => <tr key={c.id}>
        <td><Link className="mono" to={`/cases/${c.id}/${tab}`}>{c.case_number}</Link></td><td>{c.title}</td><td><Badge value={c.status} /></td></tr>)}</tbody></table>
        : <Empty>You are not assigned to any investigations.</Empty>}</Panel>
    </div>
  );
}
