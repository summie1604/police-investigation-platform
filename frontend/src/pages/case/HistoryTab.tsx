import { api } from "../../api/client";
import { fmtTime, label } from "../../api/format";
import type { Case } from "../../api/types";
import { Badge, Empty, Loading, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

export default function HistoryTab({ c }: { c: Case }) {
  const { data, error } = useData(() => api.get<any[]>(`/api/cases/${c.id}/history`), [c.id]);
  return (
    <Panel title="Complete investigation history (tamper-evident audit log)" flush>
      {!data ? <Loading error={error} /> : !data.length ? <Empty>No recorded actions on this case yet.</Empty> : <table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Object</th><th>Outcome</th><th>Details</th></tr></thead><tbody>
        {data.map((h) => <tr key={h.id}><td className="mono faint" style={{ whiteSpace: "nowrap" }}>{fmtTime(h.at)}</td><td>{h.actor || "system"}</td><td>{label(h.action)}</td>
          <td className="faint">{h.object_type}</td><td><Badge value={h.outcome} tone={h.outcome === "success" ? "" : "bad"} /></td>
          <td className="faint mono" style={{ maxWidth: 420, overflowWrap: "anywhere" }}>{h.details ? JSON.stringify(h.details).slice(0, 240) : ""}</td></tr>)}
      </tbody></table>}
    </Panel>
  );
}
