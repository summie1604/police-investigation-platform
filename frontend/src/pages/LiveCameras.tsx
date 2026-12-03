import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { fmtTime } from "../api/format";
import type { Camera, Case } from "../api/types";
import { Badge, Empty, Field, Loading, PageHead, Panel } from "../components/ui";
import { useData } from "../state/useData";

export default function LiveCameras() {
  const { data: cams, error, reload } = useData(() => api.get<Camera[]>("/api/cameras"), [], 5000);
  const { data: cases } = useData(() => api.get<Case[]>("/api/cases"), []);
  const [adding, setAdding] = useState(false);
  return (
    <div className="page">
      <PageHead eyebrow="Live CCTV" title="Live Cameras" sub="Viewing, recording and AI analysis are separate, individually authorised operations."
        actions={<button className="primary" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "Register camera"}</button>} />
      {adding && <AddCamera cases={cases || []} onDone={() => { setAdding(false); reload(); }} />}
      {!cams ? <Loading error={error} /> : cams.length ? <div className="grid g2">{cams.map((c) => <CameraCard key={c.id} cam={c} cases={cases || []} onChange={reload} />)}</div>
        : <Empty>No cameras available. Cameras appear here once linked to one of your investigations.</Empty>}
    </div>
  );
}

function AddCamera({ cases, onDone }: { cases: Case[]; onDone: () => void }) {
  const [f, setF] = useState({ name: "", location: "", rtsp_url: "", clock_note: "", case_id: "" }); const [err, setErr] = useState<string | null>(null);
  const go = async () => {
    try {
      const cam = await api.post<Camera>("/api/cameras", { name: f.name, location: f.location || null, rtsp_url: f.rtsp_url || null, clock_note: f.clock_note || null });
      if (f.case_id) await api.post(`/api/cases/${f.case_id}/cameras/${cam.id}`);
      onDone();
    } catch (x: any) { setErr(x.message); }
  };
  return <Panel title="Register camera"><div className="grid g3">
    <Field label="Name *"><input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
    <Field label="Location"><input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} /></Field>
    <Field label="RTSP URL (stored encrypted; never sent to browsers)"><input value={f.rtsp_url} placeholder="rtsp://user:pass@10.0.0.20:554/stream1" onChange={(e) => setF({ ...f, rtsp_url: e.target.value })} /></Field>
    <Field label="Clock note"><input value={f.clock_note} placeholder="e.g. DVR clock not NTP-synced" onChange={(e) => setF({ ...f, clock_note: e.target.value })} /></Field>
    <Field label="Link to investigation"><select value={f.case_id} onChange={(e) => setF({ ...f, case_id: e.target.value })}><option value="">—</option>{cases.map((c) => <option key={c.id} value={c.id}>{c.case_number}</option>)}</select></Field>
  </div>{err && <div className="err">{err}</div>}<div style={{ marginTop: 10 }}><button className="primary" disabled={!f.name} onClick={go}>Save</button></div></Panel>;
}

function CameraCard({ cam, cases, onChange }: { cam: Camera; cases: Case[]; onChange: () => void }) {
  const [viewing, setViewing] = useState(false);
  const [caseId, setCaseId] = useState(""); const [dur, setDur] = useState(300); const [auth, setAuth] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (fn: () => Promise<any>, ok: string) => { setMsg(null); try { await fn(); setMsg(ok); onChange(); } catch (x: any) { setMsg(x.message); } };
  return (
    <Panel title={<>{cam.name} <span className="faint">{cam.location}</span></>} actions={<Badge value={cam.status} />}>
      {viewing ? <LiveView cam={cam} onClose={() => setViewing(false)} /> : <div className="player" style={{ height: 200, display: "grid", placeItems: "center" }}><span className="faint">Live view off</span></div>}
      <div className="faint" style={{ marginTop: 6 }}>{cam.rtsp_url_redacted || "no stream URL"} · checked {cam.last_checked_at ? fmtTime(cam.last_checked_at) : "never"}{cam.last_error && ` · ${cam.last_error}`}
        {cam.stream_info?.width && ` · ${cam.stream_info.width}×${cam.stream_info.height}`}</div>
      {cam.clock_note && <div className="faint">Clock: {cam.clock_note}</div>}
      <div className="row" style={{ marginTop: 8 }}>
        <button onClick={() => act(() => api.post(`/api/cameras/${cam.id}/probe`), "Connection tested.")}>Test connection</button>
        <button onClick={() => setViewing(!viewing)}>{viewing ? "Stop viewing" : "View live"}</button>
      </div>
      <div className="grid g3" style={{ marginTop: 10, alignItems: "end" }}>
        <Field label="Investigation"><select value={caseId} onChange={(e) => setCaseId(e.target.value)}><option value="">Select…</option>{cases.map((c) => <option key={c.id} value={c.id}>{c.case_number}</option>)}</select></Field>
        <Field label="Duration (s)"><input type="number" min={5} max={14400} value={dur} onChange={(e) => setDur(+e.target.value)} /></Field>
        <Field label="Authorisation ref"><input value={auth} onChange={(e) => setAuth(e.target.value)} placeholder="warrant / authority ref" /></Field>
      </div>
      <div className="row" style={{ marginTop: 8 }}>
        {cam.recording_active ? <button className="danger" onClick={() => act(() => api.post(`/api/cameras/${cam.id}/recording/stop`), "Stopping; captured footage is kept.")}>Stop recording</button>
          : <button disabled={!caseId || auth.length < 3} onClick={() => act(() => api.post(`/api/cameras/${cam.id}/recording/start`, { case_id: caseId, duration_s: dur, authorisation: auth }), "Recording queued — footage becomes new evidence with its own hash.")}>Record to evidence</button>}
        {cam.analysis_active ? <button className="danger" onClick={() => act(() => api.post(`/api/cameras/${cam.id}/analysis/stop`), "Stopping analysis.")}>Stop analysis</button>
          : <button disabled={!caseId} onClick={() => act(() => api.post(`/api/cameras/${cam.id}/analysis/start`, { case_id: caseId, duration_s: dur }), "Analysis queued — events go to the case; footage is not stored.")}>Start AI analysis</button>}
        {cam.recording_active && <Badge value="recording" tone="bad" />}{cam.analysis_active && <Badge value="analysing" tone="warn" />}
      </div>
      {msg && <div className="faint" style={{ marginTop: 6 }}>{msg}</div>}
    </Panel>
  );
}

/** WebRTC (WHEP) playback from MediaMTX using a short-lived, camera-scoped token. */
function LiveView({ cam, onClose }: { cam: Camera; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let pc: RTCPeerConnection | null = null;
    (async () => {
      try {
        const t = await api.post<any>(`/api/cameras/${cam.id}/live-token`);
        pc = new RTCPeerConnection();
        pc.addTransceiver("video", { direction: "recvonly" });
        pc.ontrack = (e) => { if (video.current) video.current.srcObject = e.streams[0]; };
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        const res = await fetch(t.webrtc_url, { method: "POST", headers: { "Content-Type": "application/sdp" }, body: offer.sdp });
        if (!res.ok) throw new Error(`gateway refused (${res.status})`);
        await pc.setRemoteDescription({ type: "answer", sdp: await res.text() });
      } catch (x: any) { setErr(`Live view unavailable: ${x.message}`); }
    })();
    return () => { pc?.close(); };
  }, [cam.id]);
  return <div className="player">{err ? <div className="banner red" style={{ margin: 10 }}>{err} <button onClick={onClose}>Close</button></div> : <video ref={video} autoPlay muted playsInline />}</div>;
}
