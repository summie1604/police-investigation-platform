import { Link } from "react-router-dom";
import { motion } from "motion/react";
import { api } from "../api/client";
import { fmtTime, label } from "../api/format";
import { Badge, Empty, Loading, Panel } from "../components/ui";
import { CountUp, Glyph, Item, Reveal, RingMeter } from "../components/fx";
import { useAuth } from "../state/auth";
import { useData } from "../state/useData";

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening"; };

export default function Dashboard() {
  const { user } = useAuth();
  const { data, error } = useData(() => api.get<any>("/api/dashboard"), [], 5000);
  if (!data) return <div className="page"><Loading error={error} /></div>;
  const pending = data.pending_reviews.reduce((a: number, p: any) => a + p.count, 0);
  const camRatio = data.cameras.total ? data.cameras.online / data.cameras.total : 0;
  const stats: { v: number; of?: number; l: string; icon: string; tone: string; to: string }[] = [
    { v: data.active_cases.length, l: "Active investigations", icon: "folder", tone: "v", to: "/cases" },
    { v: data.jobs.length, l: "Processing jobs running or queued", icon: "cpu", tone: "", to: "/evidence" },
    { v: pending, l: "Machine-flagged events awaiting review", icon: "alert", tone: "w", to: data.pending_reviews[0] ? `/cases/${data.pending_reviews[0].case_id}/events` : "/cases" },
    { v: data.cameras.online, of: data.cameras.total, l: `Cameras online · ${data.cameras.recording} recording · ${data.cameras.analysing} analysing`, icon: "camera", tone: "t", to: "/cameras" },
  ];
  return (
    <div className="page">
      <Reveal className="hero-strip">
        <Item>
          <div className="eyebrow">{new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</div>
          <h1 style={{ marginTop: 12 }}>{greeting()}, <span className="grad-text">{user?.full_name.split(" ")[0]}</span></h1>
          <div className="sub muted" style={{ marginTop: 8 }}>Your investigations, evidence processing and review queue.</div>
        </Item>
        <Item><Link to="/cases" className="btn primary"><Glyph name="plus" sm />New investigation</Link></Item>
      </Reveal>

      <Reveal className="grid g4 stats" delay={0.1} stagger={0.07}>
        {stats.map((s) => <Item key={s.l}>
          <Link to={s.to} style={{ textDecoration: "none", color: "inherit", display: "block", height: "100%" }}>
            <motion.div className="panel stat-card sheen" style={{ height: "100%" }} whileHover={{ y: -4 }} transition={{ type: "spring", stiffness: 300, damping: 22 }}>
              <span className="sheen-bar" />
              <div className="stat-top"><span className={`stat-ico ${s.tone}`}><Glyph name={s.icon} /></span>
                <Glyph name="arrow" sm /></div>
              <div className="stat-val"><CountUp value={s.v} />{s.of !== undefined && <small> / {s.of}</small>}</div>
              <div className="stat-lbl" style={{ maxWidth: "70%" }}>{s.l}</div>
            </motion.div>
          </Link>
        </Item>)}
      </Reveal>

      <Reveal className="grid g2" delay={0.25} stagger={0.08}>
        <Item><Panel title="Active investigations" flush actions={<Link to="/cases" className="faint" style={{ marginRight: 14 }}>View all</Link>}>
          {data.active_cases.length ? data.active_cases.map((c: any) =>
            <Link key={c.id} to={`/cases/${c.id}`} className="case-row">
              <span className="glyph"><Glyph name="folder" sm /></span>
              <span style={{ minWidth: 0 }}><div className="t">{c.title}</div><div className="s">{c.case_number} · updated {fmtTime(c.updated_at)}</div></span>
              <Badge value={c.status} />
            </Link>) : <Empty>No active investigations.</Empty>}
        </Panel></Item>

        <Item><Panel title="Evidence processing" flush>
          {data.jobs.length + data.processing.length ? <table><thead><tr><th>Item</th><th>Status</th><th>Progress</th></tr></thead><tbody>
            {data.jobs.map((j: any) => <tr key={j.id}><td>{label(j.type)} <div className="faint">{j.message}</div></td><td><Badge value={j.status} /></td>
              <td style={{ width: 160 }}><div className="progress"><i style={{ width: `${Math.max(4, Math.round(j.progress * 100))}%` }} /></div>
                <div className="faint mono" style={{ marginTop: 4 }}>{Math.round(j.progress * 100)}%</div></td></tr>)}
            {data.processing.filter((e: any) => e.status === "failed").map((e: any) => <tr key={e.id}><td><Link to={`/cases/${e.case_id}/evidence/${e.id}`}>{e.evidence_number} {e.filename}</Link><div className="faint">{e.message}</div></td><td><Badge value={e.status} /></td><td /></tr>)}
          </tbody></table> : <Empty>No processing in progress.</Empty>}
        </Panel></Item>

        <Item><Panel title="Recently accessed" flush>
          {data.recent_cases.length ? data.recent_cases.map((c: any) =>
            <Link key={c.id} to={`/cases/${c.id}`} className="case-row">
              <span className="glyph" style={{ color: "var(--cyan)" }}><Glyph name="clock" sm /></span>
              <span style={{ minWidth: 0 }}><div className="t">{c.title}</div><div className="s">{c.case_number}</div></span>
              <span className="faint">{fmtTime(c.last_accessed_at)}</span>
            </Link>) : <Empty>Nothing yet.</Empty>}
        </Panel></Item>

        <Item><Panel title="Review queue & cameras">
          <div className="row" style={{ gap: 18, alignItems: "center", marginBottom: 14 }}>
            <RingMeter value={camRatio} label="Cameras online" />
            <div><div style={{ fontWeight: 650 }}>{data.cameras.online} of {data.cameras.total} cameras online</div>
              <div className="faint">{data.cameras.recording} recording · {data.cameras.analysing} analysing</div></div>
          </div>
          {data.pending_reviews.length ? <div className="grid" style={{ gap: 8 }}>{data.pending_reviews.map((p: any) =>
            <Link key={p.case_id} to={`/cases/${p.case_id}/events`} className="case-row" style={{ border: "1px solid var(--line)", borderRadius: 12 }}>
              <span className="glyph" style={{ color: "var(--warn)", background: "color-mix(in srgb, var(--warn) 12%, transparent)" }}><Glyph name="alert" sm /></span>
              <span className="mono">{p.case_number || "case"}</span>
              <Badge value={`${p.count} to review`} tone="warn" />
            </Link>)}</div> : <Empty>Review queue is empty.</Empty>}
        </Panel></Item>
      </Reveal>
    </div>
  );
}
