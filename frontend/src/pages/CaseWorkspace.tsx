import { NavLink, Route, Routes, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Case } from "../api/types";
import { Badge, Loading } from "../components/ui";
import { useData } from "../state/useData";
import Overview from "./case/Overview";
import EvidenceTab from "./case/EvidenceTab";
import TimelineTab from "./case/TimelineTab";
import EventsTab from "./case/EventsTab";
import PeopleTab from "./case/PeopleTab";
import AssistantTab from "./case/AssistantTab";
import ReportsTab from "./case/ReportsTab";
import HistoryTab from "./case/HistoryTab";

const TABS = [["", "Overview"], ["evidence", "Evidence & recordings"], ["timeline", "Timeline"], ["events", "Events review"],
  ["people", "Person search"], ["assistant", "Investigation assistant"], ["reports", "Reports"], ["history", "History"]];

export default function CaseWorkspace() {
  const { caseId } = useParams();
  const { data: c, error, reload } = useData(() => api.get<Case>(`/api/cases/${caseId}`), [caseId]);
  if (!c) return <div className="page"><Loading error={error} /></div>;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="faint mono">{c.case_number}</div>
          <h1>{c.title}</h1>
          <div className="sub row"><Badge value={c.status} /> <span>your role: {c.my_role}</span>{c.incident_location && <span>· {c.incident_location}</span>}</div>
        </div>
      </div>
      {c.status === "archived" && <div className="banner">This case is archived and read-only.</div>}
      <nav className="tabs">{TABS.map(([p, n]) => <NavLink key={p} end to={`/cases/${caseId}${p ? "/" + p : ""}`}>{n}</NavLink>)}</nav>
      <Routes>
        <Route index element={<Overview c={c} reload={reload} />} />
        <Route path="evidence" element={<EvidenceTab c={c} />} />
        <Route path="timeline" element={<TimelineTab c={c} />} />
        <Route path="events" element={<EventsTab c={c} />} />
        <Route path="people" element={<PeopleTab c={c} />} />
        <Route path="assistant" element={<AssistantTab c={c} />} />
        <Route path="reports" element={<ReportsTab c={c} />} />
        <Route path="history" element={<HistoryTab c={c} />} />
      </Routes>
    </div>
  );
}
