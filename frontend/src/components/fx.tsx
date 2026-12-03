// Visual effects layer: living backdrop, cursor spotlight, adaptive quality, motion helpers.
// Purely presentational: no data, no network.
import { ReactNode, RefObject, useEffect } from "react";
import { animate, AnimatePresence, LayoutGroup, motion, useMotionValue, useReducedMotion, useScroll, useSpring, useTransform } from "motion/react";

// ---------------------------------------------------------------- theme
export type Theme = "light";
/** The interface is light-only. Kept as a hook so callers stay unchanged. */
export function useTheme(): [Theme, () => void] {
  useEffect(() => { document.documentElement.dataset.theme = "light"; localStorage.removeItem("pip-theme"); }, []);
  return ["light", () => {}];
}
// ---------------------------------------------------------------- backdrop + SVG defs
/** Fixed colour field behind every glass surface: drifting gradient orbs (transform-only), dot field, perspective grid floor. */
export function Backdrop() {
  return <>
    <div className="backdrop" aria-hidden="true">
      <div className="orb o1" /><div className="orb o2" /><div className="orb o3" /><div className="orb o4" /><div className="orb o5" />
      <div className="aurora" />
      <div className="dots" /><div className="horizon" /><div className="floor" />
    </div>
    <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true">
      <defs>
        <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="var(--cyan)" /><stop offset="55%" stopColor="var(--blue)" /><stop offset="100%" stopColor="var(--violet)" />
        </linearGradient>
        <linearGradient id="scoreGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--cyan)" stopOpacity=".55" /><stop offset="100%" stopColor="var(--violet)" stopOpacity=".04" />
        </linearGradient>
        <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#7ff0ff" /><stop offset="100%" stopColor="var(--violet)" />
        </linearGradient>
      </defs>
    </svg>
  </>;
}

// ---------------------------------------------------------------- adaptive quality
/** Measures real frame pacing once the page settles. On a machine that cannot hold ~50 fps with glass blur
 *  (software rendering, weak integrated GPUs) it sets data-perf="lite": background motion freezes and blur is
 *  replaced by a dense tint. A saved choice ("full" | "lite") in localStorage overrides the measurement. */
const PERF_KEY = "pip-perf";
export type Perf = "full" | "lite";
const setPerfAttr = (p: Perf) => { document.documentElement.dataset.perf = p; window.dispatchEvent(new Event("pip:perf")); };
export function usePerfMode() {
  useEffect(() => {
    const saved = localStorage.getItem(PERF_KEY);
    if (saved === "full" || saved === "lite") { setPerfAttr(saved); return; }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setPerfAttr("lite"); return; }
    setPerfAttr("full");
    let raf = 0, cancelled = false;
    // Count frames over a fixed 1.2 s window (a frame-count target would take seconds on a slow renderer).
    const t = window.setTimeout(() => {
      let frames = 0; const t0 = performance.now();
      const tick = (now: number) => {
        if (cancelled) return;
        frames++;
        if (now - t0 < 1200) { raf = requestAnimationFrame(tick); return; }
        const fps = (frames * 1000) / (now - t0);
        if (document.visibilityState === "visible" && fps < 45) setPerfAttr("lite");
      };
      raf = requestAnimationFrame(tick);
    }, 1800);
    return () => { cancelled = true; window.clearTimeout(t); cancelAnimationFrame(raf); };
  }, []);
}
/** Glowing scroll rail on the left edge of a scroll container (transform-only). */
export function ScrollRail({ target, left }: { target: RefObject<HTMLElement>; left: number }) {
  const { scrollYProgress } = useScroll({ container: target });
  const p = useSpring(scrollYProgress, { stiffness: 220, damping: 32, mass: 0.4 });
  const y = useTransform(p, (v) => `calc(${v * 100}vh - ${v * 10}px)`);
  return <div className="scroll-rail" style={{ left }} aria-hidden="true">
    <motion.i style={{ scaleY: p }} /><motion.b style={{ y }} />
  </div>;
}

/** NewVis-style app window: traffic-light dots, title, optional LIVE pill. */
export function Window({ title, live, right, children, bodyStyle }: { title: ReactNode; live?: boolean | "idle"; right?: ReactNode; children: ReactNode; bodyStyle?: React.CSSProperties }) {
  return <div className="window">
    <div className="window-bar"><span className="dots3"><i /><i /><i /></span><span>{title}</span>
      <span className="right">{right}{live !== undefined && <span className={`live-pill${live === "idle" ? " idle" : ""}`}>{live === "idle" ? "PAUSED" : "LIVE"}</span>}</span></div>
    <div className="window-body" style={bodyStyle}>{children}</div>
  </div>;
}

/** One document-level listener feeds --mx/--my to whichever glass surface the pointer is over (spotlight + rim light). */
const SPOT_SEL = ".panel, .card, .count, .inc, .inv-result, .exhibit, .stat-card, .login-form, .tl-item";
export function useSpotlight() {
  useEffect(() => {
    // At most one style write per frame, however fast the pointer events arrive.
    let raf = 0, ev: PointerEvent | null = null;
    const flush = () => {
      raf = 0; if (!ev) return;
      const el = (ev.target as Element | null)?.closest?.(SPOT_SEL) as HTMLElement | null;
      if (!el) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${ev.clientX - r.left}px`);
      el.style.setProperty("--my", `${ev.clientY - r.top}px`);
      if (!el.classList.contains("spot")) el.classList.add("spot");
    };
    const onMove = (e: PointerEvent) => { ev = e; if (!raf) raf = requestAnimationFrame(flush); };
    document.addEventListener("pointermove", onMove, { passive: true });
    return () => { document.removeEventListener("pointermove", onMove); cancelAnimationFrame(raf); };
  }, []);
}

// ---------------------------------------------------------------- motion helpers
export const ease = [0.16, 1, 0.3, 1] as const;

/** Fade/slide a block in; children with <Item> stagger. */
export function Reveal({ children, delay = 0, className, stagger = 0.06 }: { children: ReactNode; delay?: number; className?: string; stagger?: number }) {
  return <motion.div className={className} initial="hidden" animate="show"
    variants={{ hidden: {}, show: { transition: { staggerChildren: stagger, delayChildren: delay } } }}>{children}</motion.div>;
}
export function Item({ children, className, style }: { children: ReactNode; className?: string; style?: React.CSSProperties }) {
  return <motion.div className={className} style={style}
    variants={{ hidden: { opacity: 0, y: 14 }, show: { opacity: 1, y: 0, transition: { duration: 0.5, ease } } }}>{children}</motion.div>;
}

/** Animated number that counts up to `value` whenever it changes. */
export function CountUp({ value, duration = 1.1 }: { value: number; duration?: number }) {
  const reduce = useReducedMotion();
  const mv = useMotionValue(reduce ? value : 0);
  const shown = useTransform(mv, (v) => Math.round(v).toLocaleString());
  useEffect(() => {
    if (reduce) { mv.set(value); return; }
    const c = animate(mv, value, { duration, ease });
    return () => c.stop();
  }, [value, reduce, duration, mv]);
  return <motion.span>{shown}</motion.span>;
}

/** Circular progress ring with the brand gradient. */
export function RingMeter({ value, label, text, size = 64 }: { value: number; label?: string; text?: string; size?: number }) {
  const r = 26, c = 2 * Math.PI * r, v = Math.max(0, Math.min(1, value));
  return <svg className="ring-meter" viewBox="0 0 64 64" role="img" aria-label={label} style={{ width: size, height: size }}>
    <circle className="bg" cx="32" cy="32" r={r} />
    <motion.circle className="fg" cx="32" cy="32" r={r} strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - v) }} transition={{ duration: 1.3, ease }} />
    <text x="32" y="36" textAnchor="middle" fontSize="13" fontWeight="700" fill="var(--text)">{text ?? `${Math.round(v * 100)}%`}</text>
  </svg>;
}

// ---------------------------------------------------------------- icons (one stroke weight, matches components/fight.tsx)
const G: Record<string, ReactNode> = {
  home: <><path d="M3.5 11 12 4l8.5 7" /><path d="M5.5 9.5V20h13V9.5" /><path d="M10 20v-5h4v5" /></>,
  folder: <><path d="M3.5 6.5a1.5 1.5 0 0 1 1.5-1.5h4.2l2 2.2H19a1.5 1.5 0 0 1 1.5 1.5v9.3A1.5 1.5 0 0 1 19 19.5H5a1.5 1.5 0 0 1-1.5-1.5z" /></>,
  archive: <><rect x="3.5" y="4" width="17" height="4.5" rx="1" /><path d="M5 8.5V19a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8.5" /><path d="M10 12.5h4" /></>,
  camera: <><path d="M3.5 8.5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2h-8a2 2 0 0 1-2-2z" /><path d="M15.5 10.5 20.5 7.5v9l-5-3" /></>,
  timeline: <><path d="M4 12h16" /><circle cx="7" cy="12" r="2" /><circle cx="13" cy="12" r="2" /><circle cx="18" cy="12" r="1.5" /><path d="M7 6v4M13 14v4" /></>,
  people: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19.5a5.5 5.5 0 0 1 11 0" /><circle cx="17" cy="9" r="2.3" /><path d="M15.5 14.2a4.5 4.5 0 0 1 5 4.8" /></>,
  spark: <><path d="M12 3.5 13.8 9 19.5 10.5 13.8 12 12 17.5 10.2 12 4.5 10.5 10.2 9z" /><path d="M18.5 16.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z" /></>,
  radar: <><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4.5" /><path d="M12 12 18 6" /></>,
  report: <><path d="M7 3.5h7l5 5v12H7z" /><path d="M14 3.5v5h5" /><path d="M10 13h6M10 16.5h4" /></>,
  users: <><circle cx="12" cy="8" r="3.4" /><path d="M5 20a7 7 0 0 1 14 0" /></>,
  settings: <><circle cx="12" cy="12" r="3" /><path d="M12 2.8v2.4M12 18.8v2.4M4.2 7.5l2 1.2M17.8 15.3l2 1.2M4.2 16.5l2-1.2M17.8 8.7l2-1.2" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4" /></>,
  moon: <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" />,
  search: <><circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" /></>,
  logout: <><path d="M14 4.5h4a1.5 1.5 0 0 1 1.5 1.5v12a1.5 1.5 0 0 1-1.5 1.5h-4" /><path d="M10 16.5 5.5 12 10 7.5" /><path d="M5.5 12H15" /></>,
  shield: <><path d="M12 3.5 19 6v6c0 4.5-3 7.5-7 8.5-4-1-7-4-7-8.5V6z" /><path d="m9 12 2 2 4-4" /></>,
  lock: <><rect x="5" y="10.5" width="14" height="10" rx="2" /><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" /></>,
  cpu: <><rect x="6.5" y="6.5" width="11" height="11" rx="2" /><path d="M9.5 3v3.5M14.5 3v3.5M9.5 17.5V21M14.5 17.5V21M3 9.5h3.5M3 14.5h3.5M17.5 9.5H21M17.5 14.5H21" /></>,
  clock: <><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5V12l3 2" /></>,
  alert: <><path d="M12 4 21 19.5H3z" /><path d="M12 10v4M12 16.8v.2" /></>,
  arrow: <path d="M5 12h14M13 6l6 6-6 6" />,
  plus: <path d="M12 5v14M5 12h14" />,
  play: <path d="M7 5.5v13l11-6.5z" />,
  film: <><rect x="3.5" y="5" width="17" height="14" rx="2" /><path d="M7.5 5v14M16.5 5v14M3.5 9.5h4M3.5 14.5h4M16.5 9.5h4M16.5 14.5h4" /></>,
  hash: <><path d="M9 4 7 20M17 4l-2 16M4.5 9h16M3.5 15h16" /></>,
  gauge: <><path d="M4 16a8 8 0 1 1 16 0" /><path d="m12 16 4-5" /></>,
  fingerprint: <><path d="M7 18c1-2 1.5-4 1.5-6a3.5 3.5 0 0 1 7 0c0 2.5-.5 5-1.5 7" /><path d="M5 14c.3-1 .5-2 .5-3a6.5 6.5 0 0 1 13 0c0 1.5-.2 3-.5 4.5" /><path d="M12 12c0 3-.8 5.5-2 7.5" /></>,
  aperture: <><circle cx="12" cy="12" r="8.5" /><path d="M12 3.5 15.5 12M20.5 12 12 15.5M12 20.5 8.5 12M3.5 12 12 8.5" /></>,
};
export const Glyph = ({ name, sm }: { name: string; sm?: boolean }) =>
  <svg className={`icon${sm ? " sm" : ""}`} viewBox="0 0 24 24" aria-hidden="true">{G[name] ?? G.spark}</svg>;

/** Segmented tabs with a spring-sliding glass pill (buttons, local state). */
export function PillTabs<T extends string>({ id, value, onChange, items, label }: { id: string; value: T; onChange: (v: T) => void; items: [T, ReactNode][]; label: string }) {
  return <LayoutGroup id={id}><nav className="tabs" aria-label={label} role="tablist">
    {items.map(([k, n]) => <button key={k} role="tab" aria-selected={value === k} className={value === k ? "active" : ""} onClick={() => onChange(k)}>
      {value === k && <motion.span layoutId={`${id}-pill`} className="tab-pill" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}{n}</button>)}
  </nav></LayoutGroup>;
}

/** Cross-fade between keyed panels (transform + opacity only). */
export function Swap({ k, children }: { k: string; children: ReactNode }) {
  return <AnimatePresence mode="wait" initial={false}>
    <motion.div key={k} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.22, ease }}>{children}</motion.div>
  </AnimatePresence>;
}

/** Pipeline funnel: each bar is that stage as a share of the stage before it (real counts only). */
export function Funnel({ stages }: { stages: { label: string; value: number; tone?: string; hint?: string }[] }) {
  return <div className="funnel">{stages.map((s, i) => {
    const prev = i ? stages[i - 1].value : s.value;
    const share = prev ? s.value / prev : 0;
    return <div key={s.label} className={`funnel-row ${s.tone || ""}`}>
      <div className="funnel-n"><CountUp value={s.value} /></div>
      <div className="funnel-main">
        <div className="funnel-top"><span>{s.label}</span>{i > 0 && <span className="mono faint">{prev ? `${(share * 100).toFixed(share < 0.1 ? 1 : 0)}% of previous` : "–"}</span>}</div>
        <div className="funnel-track"><motion.i initial={{ scaleX: 0 }} animate={{ scaleX: i ? Math.max(share, s.value ? 0.015 : 0) : 1 }} transition={{ duration: 0.9, delay: 0.15 + i * 0.08, ease }} /></div>
        {s.hint && <div className="faint" style={{ marginTop: 4, fontSize: 12.5 }}>{s.hint}</div>}
      </div>
    </div>;
  })}</div>;
}
