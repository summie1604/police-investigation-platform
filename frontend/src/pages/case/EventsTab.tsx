import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtMedia, fmtTime } from "../../api/format";
import type { Case, CaseEvent } from "../../api/types";
import { Badge, Empty, Loading, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

export default function EventsTab({ c }: { c: Case }) {
  const [status, setStatus] = useState("pending"); const [type, setType] = useState("");
  const { data, error, reload } = useData(() => api.get<CaseEvent[]>(`/api/cases/${c.id}/events`, { review_status: status, event_type: type }), [c.id, status, type]);
  const canReview = c.my_role !== "viewer";
  return (
    <div className="grid">
      <div className="banner">Events marked <b>suspected</b> come from rule-based heuristics, not trained behaviour models, and are unverified. Confirm only after viewing the footage. Rejecting is recorded and shown in reports.</div>
      <div className="row">
        <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ maxWidth: 180 }}><option value="">All review states</option>{["pending", "confirmed", "rejected", "flagged"].map((s) => <option key={s}>{s}</option>)}</select>
        <select value={type} onChange={(e) => setType(e.target.value)} style={{ maxWidth: 180 }}><option value="">All types</option>{["running", "fall", "altercation", "loitering", "line_crossing", "occupancy"].map((s) => <option key={s}>{s}</option>)}</select>
      </div>
      {!data ? <Loading error={error} /> : data.length ? data.map((e) => <EventCard key={e.id} e={e} caseId={c.id} canReview={canReview} onChange={reload} />) : <Empty>No events in this view.</Empty>}
    </div>
  );
}

function EventCard({ e, caseId, canReview, onChange }: { e: CaseEvent; caseId: string; canReview: boolean; onChange: () => void }) {
  const [comment, setComment] = useState(e.review_comment || ""); const [err, setErr] = useState<string | null>(null);
  const review = async (decision: string) => { try { await api.post(`/api/events/${e.id}/review`, { decision, comment }); onChange(); } catch (x: any) { setErr(x.message); } };
  const link = e.source?.evidence_id ? `/cases/${caseId}/evidence/${e.source.evidence_id}?t=${Math.max(0, (e.media_start || 0) - 2)}${e.track_ids[0] ? `&track=${e.track_ids[0]}` : ""}` : null;
  return (
    <Panel>
      <div className="spread">
        <div><b>{e.label}</b> <span className="muted">· {e.source?.camera || "live camera"} · {e.time?.time_known ? fmtTime(e.time.effective_time) : e.occurred_at ? fmtTime(e.occurred_at) : "time unknown"}</span>
          {e.media_start !== null && <span className="faint mono"> · {e.source.evidence_number} @ {fmtMedia(e.media_start)}–{fmtMedia(e.media_end)}</span>}</div>
        <div className="row"><Badge value={e.certainty} /><Badge value={e.detection_method} />{e.confidence_class && <Badge value={`margin ${e.confidence_class}`} tone="" />}<Badge value={e.review_status} /></div>
      </div>
      <div style={{ marginTop: 6 }}>{e.description}</div>
      <div className="faint" style={{ marginTop: 4 }}>Tracks {e.track_numbers.map((n) => `#${n}`).join(", ") || "—"} (within this recording) · measurements: <code>{JSON.stringify(e.measurements)}</code></div>
      <div className="faint">"Margin" reflects how far the measurement exceeded the rule threshold; it is not a probability.</div>
      <div className="row" style={{ marginTop: 8 }}>
        {link && <Link to={link}><button>View footage</button></Link>}
        {canReview && <><input placeholder="Reviewer comment" value={comment} onChange={(x) => setComment(x.target.value)} style={{ flex: 1, minWidth: 200 }} />
          <button onClick={() => review("confirmed")}>Confirm</button><button onClick={() => review("rejected")}>Reject</button><button onClick={() => review("flagged")}>Flag for further review</button></>}
      </div>
      {err && <div className="err">{err}</div>}
    </Panel>
  );
}
