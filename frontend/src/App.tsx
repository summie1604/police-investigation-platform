import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AnimatePresence, LayoutGroup, MotionConfig, motion } from "motion/react";
import { useAuth } from "./state/auth";
import Login, { ChangePassword } from "./pages/Login";
const Dashboard = lazy(() => import("./pages/Dashboard"));
const Cases = lazy(() => import("./pages/Cases"));
const CaseWorkspace = lazy(() => import("./pages/CaseWorkspace"));
const EvidenceViewer = lazy(() => import("./pages/EvidenceViewer"));
const EvidenceLibrary = lazy(() => import("./pages/EvidenceLibrary"));
const LiveCameras = lazy(() => import("./pages/LiveCameras"));
const CasePicker = lazy(() => import("./pages/CasePicker"));
const Users = lazy(() => import("./pages/Admin").then((m) => ({ default: m.Users })));
const SystemSettings = lazy(() => import("./pages/Admin").then((m) => ({ default: m.SystemSettings })));
const IncidentViewer = lazy(() => import("./pages/IncidentViewer"));
const DetectionAnalysis = lazy(() => import("./pages/DetectionAnalysis"));
const DetectionReport = lazy(() => import("./pages/DetectionReport"));
import { Backdrop, ease, Glyph, ScrollRail, usePerfMode, useSpotlight, useTheme } from "./components/fx";

type NavItem = { to: string; name: string; icon: string; roles?: string[] };
const NAV: { label: string; items: NavItem[] }[] = [
  { label: "Workspace", items: [
    { to: "/", name: "Dashboard", icon: "home" }, { to: "/cases", name: "Investigations", icon: "folder" },
    { to: "/evidence", name: "Evidence Library", icon: "archive" }, { to: "/cameras", name: "Live Cameras", icon: "camera" },
  ] },
  { label: "Analysis", items: [
    { to: "/go/timeline", name: "Timeline", icon: "timeline" }, { to: "/go/people", name: "Person Search", icon: "people" },
    { to: "/go/assistant", name: "AI Assistant", icon: "spark" }, { to: "/detection-analysis", name: "AI Detection Analysis", icon: "radar" },
    { to: "/go/reports", name: "Reports", icon: "report" },
  ] },
  { label: "Administration", items: [
    { to: "/admin/users", name: "User Management", icon: "users", roles: ["admin"] }, { to: "/admin/settings", name: "System Settings", icon: "settings", roles: ["admin"] },
  ] },
];

export default function App() {
  const { user, loading, logout } = useAuth();
  useTheme();
  const loc = useLocation();
  useSpotlight();
  usePerfMode();
  const mainRef = useRef<HTMLElement>(null);
  // Animate between top-level pages; tabs inside a case keep their own animation, so the case header does not remount.
  const pageKey = loc.pathname.startsWith("/cases/") ? loc.pathname.split("/").slice(0, 3).join("/") + (loc.pathname.includes("/evidence/") ? "/ev" : "") : loc.pathname;

  if (loading) return <><Backdrop /><div className="empty" style={{ position: "relative" }}>Loading…</div></>;
  if (!user) return <><Backdrop /><Login /></>;
  if (user.must_change_password) return <><Backdrop /><ChangePassword forced /></>;
  const initials = user.full_name.split(/\s+/).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
  const isActive = (to: string) => (to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(to));

  return (
    <MotionConfig reducedMotion="user">
      <Backdrop />
      <div className="shell">
        <aside className="side">
          <div className="brand">
            <div className="mark"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" /><path d="M12 4 15 12M20 12 12 15M12 20 9 12M4 12 12 9" /></svg></div>
            <div><b>Investigation Platform</b><span>CCTV forensics · restricted</span></div>
          </div>
          <LayoutGroup id="nav">
            <nav className="nav" aria-label="Main">
              {NAV.map((g) => {
                const items = g.items.filter((i) => !i.roles || i.roles.includes(user.role));
                if (!items.length) return null;
                return <div key={g.label} style={{ display: "contents" }}>
                  <div className="nav-label">{g.label}</div>
                  {items.map((i) => <NavLink key={i.to} to={i.to} end={i.to === "/"}>
                    <span className="nav-hover" />
                    {isActive(i.to) && <motion.span layoutId="nav-pill" className="nav-pill" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
                    <Glyph name={i.icon} />{i.name}
                  </NavLink>)}
                </div>;
              })}
            </nav>
          </LayoutGroup>
          <div className="who">
            <div className="who-card">
              <div className="avatar">{initials}</div>
              <div style={{ minWidth: 0 }}>
                <div style={{ color: "var(--text)", fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{user.full_name}</div>
                <div className="faint">{user.badge_number || user.username} · {user.role}</div>
              </div>
            </div>
            <div className="row" style={{ gap: 6 }}>
              <NavLink to="/account" className="btn" style={{ flex: 1, justifyContent: "center", padding: "7px 10px", fontSize: 13 }}>Account</NavLink>
              <button className="icon-btn" onClick={logout} aria-label="Sign out" title="Sign out"><Glyph name="logout" sm /></button>
            </div>
          </div>
        </aside>
        <main className="main" ref={mainRef}>
          <ScrollRail target={mainRef} left={258} />
          <div className="topbar">
            <span className="live"><span className="pulse-dot" />SECURE SESSION · <Clock /></span>
            <div className="row" style={{ gap: 8 }}>
              <span className="faint" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><Glyph name="lock" sm />All access is logged</span>
            </div>
          </div>
          <AnimatePresence mode="wait" initial={false}>
            <motion.div key={pageKey} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.35, ease }}>
              <Suspense fallback={<div className="empty">Loading…</div>}>
              <Routes location={loc}>
                <Route path="/" element={<Dashboard />} />
                <Route path="/cases" element={<Cases />} />
                <Route path="/cases/:caseId/evidence/:evidenceId" element={<EvidenceViewer />} />
                <Route path="/cases/:caseId/evidence/:evidenceId/incidents/:n" element={<IncidentViewer />} />
                <Route path="/detection-analysis" element={<DetectionAnalysis />} />
                <Route path="/detection-reports/:id" element={<DetectionReport />} />
                <Route path="/cases/:caseId/*" element={<CaseWorkspace />} />
                <Route path="/evidence" element={<EvidenceLibrary />} />
                <Route path="/cameras" element={<LiveCameras />} />
                <Route path="/go/:tab" element={<CasePicker />} />
                <Route path="/admin/users" element={<Users />} />
                <Route path="/admin/settings" element={<SystemSettings />} />
                <Route path="/account" element={<ChangePassword />} />
                <Route path="*" element={<Navigate to="/" />} />
              </Routes>
              </Suspense>
            </motion.div>
          </AnimatePresence>
        </main>
      </div>
    </MotionConfig>
  );
}

function Clock() {
  const [t, setT] = useState(() => new Date());
  useEffect(() => { const id = window.setInterval(() => setT(new Date()), 1000); return () => window.clearInterval(id); }, []);
  return <>{t.toLocaleTimeString(undefined, { hour12: false })}</>;
}
