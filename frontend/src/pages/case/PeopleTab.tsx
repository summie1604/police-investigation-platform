import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../../api/client";
import { fmtMedia, fmtTime } from "../../api/format";
import type { Case, Track } from "../../api/types";
import { Badge, Empty, Loading, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

export default function PeopleTab({ c }: { c: Case }) {
  const [sp, setSp] = useSearchParams();
  const selected = sp.get("track");
  const { data: tracks, error } = useData(() => api.get<Track[]>(`/api/cases/${c.id}/tracks`, { class_name: "person" }), [c.id]);
  const [result, setResult] = useState<any>(null); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const q = tracks?.find((t) => t.id === selected);
  const search = async () => { setBusy(true); setErr(null); try { setResult(await api.post(`/api/tracks/${selected}/similar`, { limit: 24 })); } catch (x: any) { setErr(x.message); } finally { setBusy(false); } };
  const decide = async (id: string, decision: string) => { await api.post(`/api/reid-candidates/${id}/decision`, { decision }); search(); };
  const byRec = (tracks || []).reduce<Record<string, Track[]>>((m, t) => { const k = `${t.source?.evidence_number} · ${t.source?.camera}`; (m[k] ||= []).push(t); return m; }, {});
  return (
    <div className="grid">
      <div className="banner">Person search ranks appearances by <b>visual similarity</b> (clothing colour, texture, pose) using generic ImageNet ResNet50 features. It is not facial recognition and not identification. Every candidate requires your judgement; nothing is matched automatically.</div>
      <div className="split">
        <Panel title="1 · Select a person appearance">
          {!tracks ? <Loading error={error} /> : !tracks.length ? <Empty>No analysed person tracks yet. Run analysis on a recording first.</Empty> :
            Object.entries(byRec).map(([k, ts]) => <div key={k} style={{ marginBottom: 14 }}><h3>{k}</h3>
              <div className="thumbs">{ts.map((t) => <div key={t.id} className={`thumb ${t.id === selected ? "sel" : ""}`} onClick={() => { setSp({ track: t.id }); setResult(null); }}>
                {t.has_thumbnail ? <img src={`/api/tracks/${t.id}/thumbnail`} alt="" loading="lazy" /> : <div style={{ height: 150 }} />}
                <div><b>#{t.track_number}</b> {fmtMedia(t.first_media_t)}–{fmtMedia(t.last_media_t)}<br /><span className="faint">{t.time?.time_known ? fmtTime(t.time.effective_time) : "time unknown"}</span></div></div>)}</div></div>)}
        </Panel>
        <Panel title="2 · Candidate appearances">
          {!q ? <Empty>Select a person on the left.</Empty> : <>
            <div className="row" style={{ marginBottom: 10 }}>
              {q.has_thumbnail && <img src={`/api/tracks/${q.id}/thumbnail`} alt="" style={{ height: 120, background: "#000", borderRadius: 4 }} />}
              <div><b>{q.source?.camera}</b> · track #{q.track_number}<div className="faint">{q.source?.evidence_number} @ {fmtMedia(q.first_media_t)}</div>
                <div className="row" style={{ marginTop: 6 }}><button className="primary" disabled={busy} onClick={search}>{busy ? "Searching…" : "Find similar appearances"}</button>
                  <Link to={`/cases/${c.id}/evidence/${q.source?.evidence_id}?t=${q.first_media_t}&track=${q.id}`}><button>Open footage</button></Link></div></div>
            </div>
            {err && <div className="err">{err}</div>}
            {result && (result.candidates.length ? <table><thead><tr><th>Candidate</th><th>Source</th><th>Similarity</th><th>Your decision</th></tr></thead><tbody>
              {result.candidates.map((r: any) => <tr key={r.candidate_id}>
                <td style={{ width: 90 }}>{r.track.has_thumbnail && <img src={`/api/tracks/${r.track.id}/thumbnail`} alt="" style={{ height: 90, background: "#000" }} />}</td>
                <td>{r.track.source.camera}<div className="faint">{r.track.source.evidence_number} #{r.track.track_number} @ <Link to={`/cases/${c.id}/evidence/${r.track.source.evidence_id}?t=${r.track.first_media_t}&track=${r.track.id}`}>{fmtMedia(r.track.first_media_t)}</Link></div>
                  <div className="faint">{r.track.time?.time_known ? fmtTime(r.track.time.effective_time) : "time unknown"}</div></td>
                <td className="num"><b>{r.score.toFixed(3)}</b><div className="faint">{r.backend}</div></td>
                <td><Badge value={r.decision} /><div className="row" style={{ marginTop: 4 }}>
                  <button onClick={() => decide(r.candidate_id, "likely_same")}>Likely same</button><button onClick={() => decide(r.candidate_id, "not_same")}>Not same</button><button onClick={() => decide(r.candidate_id, "uncertain")}>Uncertain</button></div></td>
              </tr>)}</tbody></table> : <Empty>No candidates in other recordings of this case.</Empty>)}
            {result && <div className="faint" style={{ marginTop: 8 }}>{result.disclaimer}</div>}
          </>}
        </Panel>
      </div>
    </div>
  );
}
