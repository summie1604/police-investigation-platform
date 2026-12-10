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
      <PageHead eyebrow="Administration" title="User Management" sub="Administrators manage accounts but do not get access to case data." />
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
      <PageHead eyebrow="Administration" title="System Settings" sub="Platform-wide switches. Changes are recorded in the audit log." />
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
      <div className="grid g2">
        <FightSettings value={data.experimental_x3d} onChange={reload} />
        <AnalystSettings value={data.detection_analyst} onChange={reload} />
      </div>
      {data.verification && <><div style={{ height: 14 }} /><VerificationSettings value={data.verification} onChange={reload} /></>}
      {data.experimental_detectors && <>
        <div style={{ height: 14 }} />
        <div className="grid g2">{Object.entries(data.experimental_detectors).map(([key, v]: [string, any]) =>
          <ExperimentalDetectorSettings key={key} settingKey={key} value={v} onChange={reload} />)}</div>
      </>}
      <div style={{ height: 14 }} />
      <Panel title="Recent audit log" flush><table><tbody>{audit?.map((a) => <tr key={a.id}><td className="mono faint">{fmtTime(a.at)}</td><td>{a.actor || "system"}</td><td>{label(a.action)}</td><td className="faint">{a.object_type}</td><td><Badge value={a.outcome} tone={a.outcome === "success" ? "" : "bad"} /></td><td className="faint">{a.ip}</td></tr>)}</tbody></table></Panel>
    </div>
  );
}

function FightSettings({ value, onChange }: { value: any; onChange: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const av = value?.availability || {};
  const save = async (enabled: boolean) => {
    setErr(null);
    try { await api.put("/api/settings/experimental_x3d", { value: { enabled } }); onChange(); } catch (x: any) { setErr(x.message); }
  };
  return <Panel title="Fight detection (X3D-M)">
    <dl className="kv">
      <dt>Status</dt><dd>{value?.enabled ? <Badge value="on" tone="ok" /> : <Badge value="switched off" />}</dd>
      <dt>Model</dt><dd>{av.model_version} · {av.available ? <Badge value="available" tone="ok" /> : <Badge value={`unavailable: ${(av.problems || []).join("; ")}`} tone="bad" />}</dd>
      <dt>Isolated runtime</dt><dd>{av.runtime ? `torch ${av.runtime.torch} · OpenCV ${av.runtime.opencv}` : "—"}</dd>
      <dt>Pipeline</dt><dd>Original, fixed: centre crop, 32 frames per 4 s, every 2 s, threshold 0.7</dd>
    </dl>
    <p className="note" style={{ marginTop: 10 }}>The platform's only fight detector. Runs automatically after a recording is analysed, on its own worker (<code>PIP_WORKER_JOB_TYPES=x3d_analyse</code>). Licence: the weights' model card says research and non-commercial use, and the RWF-2000 training data forbids commercial use without approval (docs/18 §2). Not yet validated on independently labelled CCTV.</p>
    <div style={{ marginTop: 10 }}>{value?.enabled ? <button onClick={() => save(false)}>Switch fight detection off</button> : <button className="manila" onClick={() => save(true)}>Switch fight detection on</button>}</div>
    {err && <div className="err">{err}</div>}
  </Panel>;
}

function AnalystSettings({ value, onChange }: { value: any; onChange: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const save = async (v: { enabled: boolean; vision_enabled: boolean }) => {
    setErr(null);
    try { await api.put("/api/settings/detection_analyst", { value: v }); onChange(); } catch (x: any) { setErr(x.message); }
  };
  return <Panel title="AI Detection Analyst">
    <dl className="kv">
      <dt>Footage measurements</dt><dd>{value?.enabled ? <Badge value="on" tone="ok" /> : <Badge value="switched off" />}</dd>
      <dt>Local vision model</dt><dd><Badge value="not used" /> <span className="small">Gemma is used only for firearm verification</span></dd>
    </dl>
    <p className="note" style={{ marginTop: 10 }}>Explains where the fight detector may be struggling, from measurements of the footage only; it never detects fights and never changes the detector.</p>
    <div className="row" style={{ marginTop: 10 }}>
      {value?.enabled ? <button onClick={() => save({ enabled: false, vision_enabled: false })}>Switch analyst off</button> : <button className="manila" onClick={() => save({ enabled: true, vision_enabled: false })}>Switch analyst on</button>}
    </div>
    {err && <div className="err">{err}</div>}
  </Panel>;
}

function ExperimentalDetectorSettings({ settingKey, value, onChange }: { settingKey: string; value: any; onChange: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const st = value?.setting || {};
  const hasThr = typeof st.min_score === "number";
  const [thr, setThr] = useState<string>(hasThr ? String(st.min_score) : "");
  const hasVer = typeof st.config_version === "number" && value.config_versions;
  const save = async (v: { enabled: boolean; vision_enabled: boolean; min_score?: number; config_version?: number }) => {
    setErr(null);
    // keep the current display threshold and configuration version unless this save changes them
    const body = { ...(hasThr ? { min_score: st.min_score } : {}), ...(hasVer ? { config_version: st.config_version } : {}), ...v };
    try { await api.put(`/api/settings/${settingKey}`, { value: body }); onChange(); } catch (x: any) { setErr(x.message); }
  };
  return <Panel title={value.title}>
    <dl className="kv">
      <dt>Status</dt><dd>{st.enabled ? <Badge value="on (experimental)" tone="warn" /> : <Badge value="off (default)" />}</dd>
      <dt>Method</dt><dd>{value.model_version} · {value.available ? <Badge value="available" tone="ok" /> : <Badge value={`unavailable: ${(value.problems || []).join("; ")}`} tone="bad" />}</dd>
      <dt>Local vision model</dt><dd><Badge value="not used" /> <span className="small">{settingKey === "experimental_weapon" ? "Gemma checks firearm detections in the second-stage verification below" : "Gemma is used only for firearm verification"}</span></dd>
      {hasThr && <><dt>Display threshold</dt><dd>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <input type="number" min={0.4} max={1} step={0.01} value={thr} onChange={(e) => setThr(e.target.value)} style={{ width: 96 }} aria-label="Display threshold (0 to 1)" />
          <button disabled={thr === String(st.min_score) || thr === ""} onClick={() => save({ enabled: !!st.enabled, vision_enabled: false, min_score: Number(thr) })}>Save threshold</button>
        </div>
        <div className="small" style={{ marginTop: 4 }}>Episodes whose highest detector score (0–1, not a percentage) is below {st.min_score} are kept for audit but not shown, counted or described. Default 0.77.</div>
      </dd></>}
      {hasVer && <><dt>Configuration</dt><dd>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {Object.keys(value.config_versions).map((k) => <button key={k} className={Number(k) === st.config_version ? "manila" : "ghost"}
            aria-pressed={Number(k) === st.config_version}
            onClick={() => Number(k) !== st.config_version && save({ enabled: !!st.enabled, vision_enabled: false, config_version: Number(k) })}>
            Version {k}{k === "1" ? " (original)" : ""}</button>)}
        </div>
        <div className="small" style={{ marginTop: 4 }}>{value.config_versions[String(st.config_version)]?.model_version}. Applies to new runs only; every run records the version it used. Version 2 is experimental: see docs/26 for its measured before/after results.</div>
      </dd></>}
      {value.weights_sha256 && <><dt>Weights</dt><dd className="mono small" style={{ overflowWrap: "anywhere" }}>sha256 {value.weights_sha256.slice(0, 16)}… (pinned)</dd></>}
    </dl>
    <p className="note" style={{ marginTop: 10 }}>{value.summary} {value.disclaimer} When switched on, it runs after each analysis on its own worker (<code style={{ overflowWrap: "anywhere" }}>PIP_WORKER_JOB_TYPES={value.job_type}</code>). Fight detection is not affected.</p>
    <div className="row" style={{ marginTop: 10 }}>
      {st.enabled ? <button onClick={() => save({ enabled: false, vision_enabled: false })}>Switch off</button> : <button className="manila" onClick={() => save({ enabled: true, vision_enabled: false })}>Switch on (experimental)</button>}
    </div>
    {err && <div className="err">{err}</div>}
  </Panel>;
}

function VerificationSettings({ value, onChange }: { value: any; onChange: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const av = value.availability || {};
  const [model, setModel] = useState<string>(value.model);
  const [conc, setConc] = useState<number>(value.max_concurrent);
  const [timeout, setTimeoutS] = useState<number>(value.timeout_s);
  // Send only what changed: the server merges it into the stored setting, so quick successive edits never clobber
  // each other with stale values.
  const save = async (v: Record<string, any>) => {
    setErr(null);
    try { await api.put("/api/settings/verification", { value: v }); onChange(); } catch (x: any) { setErr(x.message); }
  };
  const labels: Record<string, string> = { firearm: "Firearm (PAWS detector, experimental)" };
  return <Panel title="Second-stage firearm verification">
    <dl className="kv">
      <dt>Status</dt><dd>{value.enabled ? <Badge value="on" tone="warn" /> : <Badge value="off (default)" />}</dd>
      <dt>Vision model</dt><dd><div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <select value={model} onChange={(e) => setModel(e.target.value)} aria-label="Vision model" style={{ maxWidth: 240 }}>
          {Array.from(new Set([value.model, ...(av.installed_vision_models || [])])).map((m: string) => <option key={m} value={m}>{m}</option>)}
        </select>
        <button disabled={model === value.model} onClick={() => save({ model })}>Use this model</button></div>
        <div className="small" style={{ marginTop: 4 }}>{av.available ? <Badge value={`ready at ${av.endpoint}`} tone="ok" /> : <Badge value={av.problem || "not checked"} tone="bad" />} Only vision models installed in the local Ollama are listed.</div></dd>
      <dt>Checks</dt><dd>{Object.keys(labels).map((c) => <label key={c} className="row" style={{ gap: 6 }}>
        <input type="checkbox" style={{ width: "auto" }} checked={!!value.categories?.[c]} onChange={(e) => save({ categories: { [c]: e.target.checked } })} />{labels[c]}</label>)}</dd>
      <dt>Resources</dt><dd><div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        <label className="row" style={{ gap: 6 }}>At most <input type="number" min={1} max={8} value={conc} onChange={(e) => setConc(+e.target.value)} style={{ width: 64 }} /> at once</label>
        <label className="row" style={{ gap: 6 }}>timeout <input type="number" min={30} max={3600} value={timeout} onChange={(e) => setTimeoutS(+e.target.value)} style={{ width: 80 }} /> s</label>
        <button disabled={conc === value.max_concurrent && timeout === value.timeout_s} onClick={() => save({ max_concurrent: conc, timeout_s: timeout })}>Save</button></div>
        <div className="small" style={{ marginTop: 4 }}>{value.max_attempts} attempts per check; new automatic checks pause when {value.max_backlog} are waiting.</div></dd>
    </dl>
    <p className="note" style={{ marginTop: 10 }}>Firearm detections only. Fight (X3D-M) and item-handling detections are never sent to this check. After the firearm detector flags something, a local vision model looks at the actual frames and says whether they visibly support it: corroborated, uncertain, not supported, insufficient evidence, or verification failed. It never changes the detection or anyone's review, and "corroborated" is not confirmation. Frames go only to the local Ollama. Runs on its own worker (<code style={{ overflowWrap: "anywhere" }}>PIP_WORKER_JOB_TYPES=verify_detection</code>). On an 8-core CPU one check takes minutes (docs/23).</p>
    <div style={{ marginTop: 10 }}>{value.enabled ? <button onClick={() => save({ enabled: false })}>Switch verification off</button> : <button className="manila" disabled={!av.available} onClick={() => save({ enabled: true })}>Switch verification on</button>}</div>
    {err && <div className="err">{err}</div>}
  </Panel>;
}
