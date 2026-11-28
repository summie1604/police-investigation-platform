import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { fmtMedia, fmtTime } from "../../api/format";
import type { AssistantAnswer, Case, Citation, Track } from "../../api/types";
import { Badge, Empty, Panel } from "../../components/ui";
import { useData } from "../../state/useData";

const EXAMPLES = ["What events were recorded between 8 PM and 9 PM?", "Where was the selected person last seen?",
  "Which cameras recorded similar appearances?", "Was there any activity near the entrance before the incident?",
  "Construct a chronological summary of the available evidence.", "Show all events associated with this investigation.",
  "Are there contradictions between the available recordings?", "Which time periods have insufficient footage?"];

export default function AssistantTab({ c }: { c: Case }) {
  const { data: history, reload } = useData(() => api.get<AssistantAnswer[]>(`/api/cases/${c.id}/assistant/messages`), [c.id]);
  const { data: status } = useData(() => api.get<any>("/api/assistant/status"), []);
  const { data: tracks } = useData(() => api.get<Track[]>(`/api/cases/${c.id}/tracks`, { class_name: "person" }), [c.id]);
  const [q, setQ] = useState(""); const [focus, setFocus] = useState(""); const [busy, setBusy] = useState(false); const [err, setErr] = useState<string | null>(null);
  const ask = async (e?: FormEvent, text?: string) => {
    e?.preventDefault(); setBusy(true); setErr(null);
    try { await api.post(`/api/cases/${c.id}/assistant/ask`, { question: text || q, focus_track_id: focus || null }); setQ(""); reload(); }
    catch (x: any) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <div className="split">
      <div className="grid">
        {status?.warning && <div className="banner red">{status.warning}</div>}
        {!history?.length && <Empty>Ask a question about this case. Answers are built only from this case's records and cite them.</Empty>}
        {history?.slice().reverse().map((m) => <Answer key={m.id} m={m} caseId={c.id} />)}
      </div>
      <div className="grid" style={{ position: "sticky", top: 16 }}>
        <Panel title="Ask the investigation assistant">
          <form className="form" onSubmit={ask}>
            <textarea value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. What happened near the entrance between 20:00 and 20:30?" />
            <label className="f">Selected person (for "last seen" / "similar" questions)
              <select value={focus} onChange={(e) => setFocus(e.target.value)}><option value="">None</option>
                {tracks?.map((t) => <option key={t.id} value={t.id}>{t.source?.camera} · {t.source?.evidence_number} #{t.track_number} @ {fmtMedia(t.first_media_t)}</option>)}</select></label>
            <div className="row"><button className="primary" disabled={busy || q.trim().length < 2}>{busy ? "Working…" : "Ask"}</button>
              <span className="faint">LLM: {status?.provider === "none" ? "off (deterministic answers only)" : status?.provider}</span></div>
            {err && <div className="err">{err}</div>}
          </form>
        </Panel>
        <Panel title="Example questions">{EXAMPLES.map((x) => <div key={x}><button className="ghost" style={{ textAlign: "left", whiteSpace: "normal" }} onClick={() => ask(undefined, x)}>{x}</button></div>)}</Panel>
        <Panel title="Safeguards"><ul className="faint" style={{ margin: 0, paddingLeft: 18 }}>
          <li>Retrieval is limited to this case.</li><li>Findings come from structured records; every finding cites them.</li>
          <li>AI narrative is checked for invented citations, times, identities and guilt language.</li>
          <li>The assistant never determines guilt or identity.</li></ul></Panel>
      </div>
    </div>
  );
}

function Answer({ m, caseId }: { m: AssistantAnswer; caseId: string }) {
  const byId = Object.fromEntries(m.citations.map((c) => [c.id, c]));
  const [open, setOpen] = useState<Citation | null>(null);
  return (
    <Panel>
      <div className="spread"><b>{m.question}</b><span className="faint">{fmtTime(m.created_at)}</span></div>
      <div className="faint" style={{ margin: "2px 0 8px" }}>{m.summary} · mode {m.mode}{m.time_window && ` · window ${fmtTime(m.time_window[0])} – ${fmtTime(m.time_window[1])}`}</div>
      {m.findings.map((f, i) => <div key={i} className={`finding ${f.category}`}>
        <Badge value={f.category} tone={({ supporting: "ok", contradicting: "bad", insufficient: "warn", unverifiable: "ai" } as Record<string, string>)[f.category] || ""} /> {f.text}
        {f.citations.slice(0, 12).map((cid) => <span key={cid} className="cite" onClick={() => setOpen(byId[cid])}>{cid}</span>)}
        {f.citations.length > 12 && <span className="faint"> +{f.citations.length - 12} more</span>}
      </div>)}
      {open && <div className="inv-box" style={{ marginTop: 8 }}>
        <div className="spread"><b>[{open.id}] {open.kind}</b><button className="ghost" onClick={() => setOpen(null)}>close</button></div>
        <div className="faint">{open.camera} · {open.evidence_number} · {open.time || "time unknown"}{open.media_t !== null && ` · media ${fmtMedia(open.media_t)}`}{open.clock_corrected && " · clock corrected"}</div>
        <div style={{ marginTop: 4 }}>{open.summary}</div>
        {open.evidence_id && <Link to={`/cases/${caseId}/evidence/${open.evidence_id}?t=${open.media_t ?? 0}${open.track_id ? `&track=${open.track_id}` : ""}`}>Open source footage</Link>}
      </div>}
      {m.ai_narrative && <div className="ai-box" style={{ marginTop: 10 }}>
        <div className="row"><Badge value="AI-generated interpretation" tone="ai" /><span className="faint">{m.provider}</span>
          {m.grounding && (m.grounding.passed ? <Badge value="grounding checks passed" tone="ok" /> : <Badge value="grounding warnings" tone="bad" />)}</div>
        <div style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{m.ai_narrative}</div>
        {m.grounding && !m.grounding.passed && <div className="err" style={{ marginTop: 6 }}>
          {["unknown_citations", "times_not_in_cited_records", "claim_type_mismatches", "uncited_claims", "allegation_language", "identity_assertions"]
            .filter((k) => m.grounding[k]?.length).map((k) => <div key={k}>{k.replace(/_/g, " ")}: {JSON.stringify(m.grounding[k])}</div>)}</div>}
        <div className="faint" style={{ marginTop: 4 }}>Checks are deterministic pattern checks, not proof. Rely on the cited findings above.</div>
      </div>}
      {m.llm_error && <div className="faint">{m.llm_error} — deterministic findings shown.</div>}
    </Panel>
  );
}
