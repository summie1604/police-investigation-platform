import { NavLink, Route, Routes, useLocation, useParams } from "react-router-dom";
import { AnimatePresence, LayoutGroup, motion } from "motion/react";
import { ease, Glyph } from "../components/fx";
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
  const loc = useLocation();
  const base = `/cases/${caseId}`;
  const sub = loc.pathname.slice(base.length).replace(/^\//, "").split("/")[0];
  if (!c) return <div className="page"><Loading error={error} /></div>;
  return (
    <div className="page">
      <motion.div className="page-head" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, ease }}>
        <div>
          <div className="eyebrow">{c.case_number}</div>
          <h1 style={{ marginTop: 12 }}>{c.title}</h1>
          <div className="sub row"><Badge value={c.status} /><span className="faint">Your role: <b style={{ color: "var(--text)" }}>{c.my_role}</b></span>
            {c.incident_location && <span className="faint" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><Glyph name="radar" sm />{c.incident_location}</span>}</div>
        </div>
      </motion.div>
      {c.status === "archived" && <div className="banner">This case is archived and read-only.</div>}
      <LayoutGroup id="case-tabs">
        <nav className="tabs" aria-label="Case sections">{TABS.map(([p, n]) => <NavLink key={p} end to={`${base}${p ? "/" + p : ""}`}>
          {sub === p && <motion.span layoutId="tab-pill" className="tab-pill" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}{n}</NavLink>)}</nav>
      </LayoutGroup>
      <AnimatePresence mode="wait" initial={false}>
      <motion.div key={sub} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.25, ease }}>
      <Routes location={loc}>
        <Route index element={<Overview c={c} reload={reload} />} />
        <Route path="evidence" element={<EvidenceTab c={c} />} />
        <Route path="timeline" element={<TimelineTab c={c} />} />
        <Route path="events" element={<EventsTab c={c} />} />
        <Route path="people" element={<PeopleTab c={c} />} />
        <Route path="assistant" element={<AssistantTab c={c} />} />
        <Route path="reports" element={<ReportsTab c={c} />} />
        <Route path="history" element={<HistoryTab c={c} />} />
      </Routes>
      </motion.div>
      </AnimatePresence>
    </div>
  );
}
