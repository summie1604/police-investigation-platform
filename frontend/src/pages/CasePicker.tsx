import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Case } from "../api/types";
import { Badge, Empty, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";
import { Glyph } from "../components/fx";

const TITLES: Record<string, string> = { timeline: "Timeline", people: "Person Search", assistant: "AI Investigation Assistant", reports: "Reports" };

/** Case-scoped tools always work inside one case; this page picks the case. */
export default function CasePicker() {
  const { tab = "timeline" } = useParams();
  const { data, error } = useData(() => api.get<Case[]>("/api/cases"), []);
  return (
    <div className="page">
      <PageHead eyebrow="Choose an investigation" title={TITLES[tab] || tab} sub="These tools only ever operate within a single case. Pick the one you want to work in." />
      <Panel flush title="Your investigations">{!data ? <Loading error={error} /> : data.length ? data.map((c) =>
        <Link key={c.id} to={`/cases/${c.id}/${tab}`} className="case-row">
          <span className="glyph"><Glyph name="folder" sm /></span>
          <span style={{ minWidth: 0 }}><div className="t">{c.title}</div><div className="s">{c.case_number}</div></span>
          <span className="row" style={{ gap: 10 }}><Badge value={c.status} /><Glyph name="arrow" sm /></span>
        </Link>)
        : <Empty>You are not assigned to any investigations.</Empty>}</Panel>
    </div>
  );
}
