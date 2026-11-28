import { useState } from "react";
import { api } from "../api/client";
import { fmtTime, label } from "../api/format";
import type { User } from "../api/types";
import { Badge, Field, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";

export function Users() {
  const { data, error, reload } = useData(() => api.get<User[]>("/api/users"), []);
  const [f, setF] = useState({ username: "", full_name: "", role: "investigator", badge_number: "", rank_title: "", unit: "", initial_password: "" });
  const [err, setErr] = useState<string | null>(null);
  const [activity, setActivity] = useState<{ user: User; rows: any[] } | null>(null);
  const create = async () => { setErr(null); try { await api.post("/api/users", f); setF({ ...f, username: "", full_name: "", initial_password: "", badge_number: "" }); reload(); } catch (x: any) { setErr(x.message); } };
  const update = async (u: User, patch: any) => { try { await api.patch(`/api/users/${u.id}`, patch); reload(); } catch (x: any) { setErr(x.message); } };
  return (
    <div className="page">
      <PageHead title="User Management" sub="Administrators manage accounts but do not get access to case data." />
      <Panel title="Add user"><div className="grid g4">
        <Field label="Username"><input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
        <Field label="Full name"><input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Role"><select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{["investigator", "supervisor", "admin"].map((r) => <option key={r}>{r}</option>)}</select></Field>
        <Field label="Badge number"><input value={f.badge_number} onChange={(e) => setF({ ...f, badge_number: e.target.value })} /></Field>
        <Field label="Rank / title"><input value={f.rank_title} onChange={(e) => setF({ ...f, rank_title: e.target.value })} /></Field>
        <Field label="Unit"><input value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} /></Field>
        <Field label="Initial password (must be changed at first login)"><input type="password" autoComplete="new-password" value={f.initial_password} onChange={(e) => setF({ ...f, initial_password: e.target.value })} /></Field>
      </div>{err && <div className="err">{err}</div>}<div style={{ marginTop: 10 }}><button className="primary" onClick={create}>Create user</button></div></Panel>
      <div style={{ height: 14 }} />
      <Panel flush>{!data ? <Loading error={error} /> : <table><thead><tr><th>User</th><th>Badge</th><th>Role</th><th>Status</th><th>Last login</th><th /></tr></thead><tbody>
        {data.map((u) => <tr key={u.id}><td>{u.full_name}<div className="faint">{u.username}</div></td><td>{u.badge_number}</td>
          <td><select value={u.role} onChange={(e) => update(u, { role: e.target.value })} style={{ width: 140 }}>{["investigator", "supervisor", "admin"].map((r) => <option key={r}>{r}</option>)}</select></td>
          <td>{u.is_active ? <Badge value="active" tone="ok" /> : <Badge value="disabled" tone="bad" />}{u.must_change_password && <Badge value="password change due" tone="warn" />}</td>
          <td className="faint">{u.last_login_at ? fmtTime(u.last_login_at) : "never"}</td>
          <td className="row"><button onClick={() => update(u, { is_active: !u.is_active })}>{u.is_active ? "Disable" : "Enable"}</button>
            <button onClick={async () => setActivity({ user: u, rows: await api.get<any[]>(`/api/users/${u.id}/activity`) })}>Activity</button></td></tr>)}
      </tbody></table>}</Panel>
      {activity && <Panel title={`Activity: ${activity.user.full_name}`} actions={<button onClick={() => setActivity(null)}>Close</button>} flush>
        <table><tbody>{activity.rows.map((r, i) => <tr key={i}><td className="mono faint">{fmtTime(r.at)}</td><td>{label(r.action)}</td><td className="faint">{r.object_type}</td><td><Badge value={r.outcome} tone={r.outcome === "success" ? "" : "bad"} /></td><td className="faint">{r.ip}</td></tr>)}</tbody></table></Panel>}
    </div>
  );
}

export function SystemSettings() {
  const { data, reload } = useData(() => api.get<any>("/api/settings"), []);
  const { data: audit } = useData(() => api.get<any[]>("/api/audit", { limit: 100 }), []);
  const [verify, setVerify] = useState<any>(null); const [err, setErr] = useState<string | null>(null);
  const [ack, setAck] = useState(false);
  if (!data) return <div className="page"><Loading /></div>;
  const save = async (value: any) => { setErr(null); try { await api.put("/api/settings/llm", { value }); reload(); } catch (x: any) { setErr(x.message); } };
  return (
    <div className="page">
      <PageHead title="System Settings" />
      <div className="grid g2">
        <Panel title="AI assistant language model">
          <dl className="kv"><dt>Provider</dt><dd><Badge value={data.llm.provider} /></dd><dt>Local Ollama</dt><dd>{data.ollama_reachable ? <Badge value="reachable" tone="ok" /> : <Badge value="not reachable" tone="warn" />} {data.ollama_model}</dd>
            <dt>External endpoint</dt><dd>{data.external_configured ? "configured in server environment" : "not configured"}</dd></dl>
          <div className="row" style={{ marginTop: 10 }}>
            <button onClick={() => save({ provider: "none" })}>Deterministic only</button>
            <button onClick={() => save({ provider: "auto" })}>Local (Ollama) when available</button>
          </div>
          <div className="banner red" style={{ marginTop: 12 }}>External LLM sends minimised case text (event, appearance and recording descriptions; no media, no filenames, no notes) to a third-party service. Use only with legal approval.</div>
          <label className="row"><input type="checkbox" style={{ width: "auto" }} checked={ack} onChange={(e) => setAck(e.target.checked)} />I understand and have authority to enable external processing</label>
          <div style={{ marginTop: 8 }}><button className="danger" disabled={!ack || !data.external_configured} onClick={() => save({ provider: "external", external_enabled: true, external_include_notes: false })}>Enable external LLM</button></div>
          {err && <div className="err">{err}</div>}
        </Panel>
        <Panel title="Platform configuration"><dl className="kv">
          <dt>Detector</dt><dd>{data.yolo_model}</dd><dt>Sampling</dt><dd>{data.sample_fps} fps default</dd><dt>Appearance</dt><dd>{data.appearance_backend}</dd><dt>Display timezone</dt><dd>{data.display_timezone}</dd></dl>
          <div className="faint" style={{ marginTop: 8 }}>Changed via server environment variables (see deployment guide).</div>
          <div style={{ marginTop: 12 }}><button onClick={async () => setVerify(await api.post("/api/audit/verify"))}>Verify audit-log hash chain</button>
            {verify && (verify.ok ? <Badge value={`intact · ${verify.entries_checked} entries`} tone="ok" /> : <Badge value={`BROKEN at #${verify.broken_at_id}: ${verify.reason}`} tone="bad" />)}</div>
        </Panel>
      </div>
      <div style={{ height: 14 }} />
      <Panel title="Recent audit log" flush><table><tbody>{audit?.map((a) => <tr key={a.id}><td className="mono faint">{fmtTime(a.at)}</td><td>{a.actor || "system"}</td><td>{label(a.action)}</td><td className="faint">{a.object_type}</td><td><Badge value={a.outcome} tone={a.outcome === "success" ? "" : "bad"} /></td><td className="faint">{a.ip}</td></tr>)}</tbody></table></Panel>
    </div>
  );
}
