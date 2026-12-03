import { useState } from "react";
import { api } from "../../api/client";
import { fmtTime, fromLocalInput, label, toLocalInput } from "../../api/format";
import type { Case, UserBrief } from "../../api/types";
import { Badge, Field, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

const NEXT: Record<string, string[]> = {
  open: ["under_investigation", "pending_review", "closed"], under_investigation: ["open", "pending_review", "closed"],
  pending_review: ["under_investigation", "closed"], closed: ["under_investigation", "archived"], archived: ["closed"],
};

export default function Overview({ c, reload }: { c: Case; reload: () => void }) {
  const canEdit = c.my_role === "lead" || c.my_role === "investigator";
  const [editing, setEditing] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState({ title: c.title, description: c.description, incident_location: c.incident_location || "",
    incident_start: toLocalInput(c.incident_start), incident_end: toLocalInput(c.incident_end) });
  const save = async () => {
    try {
      await api.patch(`/api/cases/${c.id}`, { ...f, incident_start: fromLocalInput(f.incident_start), incident_end: fromLocalInput(f.incident_end) });
      setEditing(false); reload();
    } catch (x: any) { setErr(x.message); }
  };
  const setStatus = async (s: string) => { try { await api.patch(`/api/cases/${c.id}`, { status: s }); reload(); } catch (x: any) { setErr(x.message); } };
  return (
    <div className="split">
      <div className="grid">
        <Panel title="Case details" actions={canEdit && !editing && <button onClick={() => setEditing(true)}>Edit</button>}>
          {editing ? <div className="form">
            <Field label="Title"><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>
            <Field label="Incident location"><input value={f.incident_location} onChange={(e) => setF({ ...f, incident_location: e.target.value })} /></Field>
            <div className="grid g2">
              <Field label="Incident start"><input type="datetime-local" step="1" value={f.incident_start} onChange={(e) => setF({ ...f, incident_start: e.target.value })} /></Field>
              <Field label="Incident end"><input type="datetime-local" step="1" value={f.incident_end} onChange={(e) => setF({ ...f, incident_end: e.target.value })} /></Field>
            </div>
            <Field label="Description"><textarea value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></Field>
            <div className="row"><button className="primary" onClick={save}>Save</button><button onClick={() => setEditing(false)}>Cancel</button></div>
          </div> : <dl className="kv">
            <dt>Description</dt><dd style={{ whiteSpace: "pre-wrap" }}>{c.description || "—"}</dd>
            <dt>Location</dt><dd>{c.incident_location || "—"}</dd>
            <dt>Incident time</dt><dd>{c.incident_start ? fmtTime(c.incident_start) : "unknown"} – {c.incident_end ? fmtTime(c.incident_end) : "unknown"} {c.incident_time_approximate && <span className="faint">(approximate)</span>}</dd>
            <dt>Created</dt><dd>{fmtTime(c.created_at)}</dd>
            <dt>Evidence items</dt><dd>{c.evidence_count}</dd>
            <dt>Events to review</dt><dd>{c.pending_reviews}</dd>
          </dl>}
          {err && <div className="err">{err}</div>}
        </Panel>
        <Notes c={c} />
      </div>
      <div className="grid">
        <Panel title="Status">
          <div className="row"><Badge value={c.status} />{NEXT[c.status].map((s) => <button key={s} onClick={() => setStatus(s)}>→ {label(s)}</button>)}</div>
          <div className="faint" style={{ marginTop: 8 }}>Archiving and re-opening closed cases require the case lead.</div>
        </Panel>
        <Members c={c} />
      </div>
    </div>
  );
}

function Members({ c }: { c: Case }) {
  const { data, reload } = useData(() => api.get<any[]>(`/api/cases/${c.id}/members`), [c.id]);
  const { data: dir } = useData(() => api.get<UserBrief[]>("/api/users/directory"), []);
  const [uid, setUid] = useState(""); const [role, setRole] = useState("investigator"); const [err, setErr] = useState<string | null>(null);
  const add = async () => { try { await api.post(`/api/cases/${c.id}/members`, { user_id: uid, case_role: role }); setUid(""); reload(); } catch (x: any) { setErr(x.message); } };
  const remove = async (id: string) => { try { await api.del(`/api/cases/${c.id}/members/${id}`); reload(); } catch (x: any) { setErr(x.message); } };
  return (
    <Panel title="Assigned investigators" flush>
      <table><tbody>{data?.map((m) => <tr key={m.user.id}><td>{m.user.full_name}<div className="faint">{m.user.badge_number}</div></td><td>{m.case_role}</td>
        <td style={{ textAlign: "right" }}>{c.my_role === "lead" && <button className="ghost" onClick={() => remove(m.user.id)}>Remove</button>}</td></tr>)}</tbody></table>
      {c.my_role === "lead" && <div className="row" style={{ padding: "12px 20px 18px", flexWrap: "nowrap" }}>
        <select value={uid} onChange={(e) => setUid(e.target.value)} style={{ flex: "1 1 150px", minWidth: 0 }}><option value="">Add user…</option>{dir?.map((u) => <option key={u.id} value={u.id}>{u.full_name} ({u.username})</option>)}</select>
        <select value={role} onChange={(e) => setRole(e.target.value)} style={{ flex: "0 0 128px" }}>{["lead", "investigator", "reviewer", "viewer"].map((r) => <option key={r}>{r}</option>)}</select>
        <button disabled={!uid} onClick={add}>Add</button>
      </div>}
      {err && <div className="err" style={{ padding: "0 20px 16px" }}>{err}</div>}
    </Panel>
  );
}

function Notes({ c }: { c: Case }) {
  const { data, reload } = useData(() => api.get<any[]>(`/api/cases/${c.id}/notes`), [c.id]);
  const [body, setBody] = useState("");
  const add = async () => { await api.post(`/api/cases/${c.id}/notes`, { body }); setBody(""); reload(); };
  return (
    <Panel title="Investigation notes">
      {c.my_role !== "viewer" && <div className="form" style={{ marginBottom: 12 }}>
        <textarea placeholder="Notes are permanent and attributed to you. To correct a note, add a new one." value={body} onChange={(e) => setBody(e.target.value)} />
        <div><button className="primary" disabled={!body.trim()} onClick={add}>Add note</button></div>
      </div>}
      {data?.map((n) => <div key={n.id} className="inv-box" style={{ marginBottom: 8 }}>
        <div className="faint">{n.author.full_name} · {fmtTime(n.created_at)}{n.related_media_t != null && ` · at media ${n.related_media_t.toFixed(1)}s`}</div>
        <div style={{ whiteSpace: "pre-wrap", marginTop: 4 }}>{n.body}</div></div>)}
      {!data?.length && <div className="faint">No notes yet.</div>}
    </Panel>
  );
}
