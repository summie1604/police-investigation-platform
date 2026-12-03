import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./state/auth";
import Login, { ChangePassword } from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Cases from "./pages/Cases";
import CaseWorkspace from "./pages/CaseWorkspace";
import EvidenceViewer from "./pages/EvidenceViewer";
import EvidenceLibrary from "./pages/EvidenceLibrary";
import LiveCameras from "./pages/LiveCameras";
import CasePicker from "./pages/CasePicker";
import { Users, SystemSettings } from "./pages/Admin";
import IncidentViewer from "./pages/IncidentViewer";
import DetectionAnalysis from "./pages/DetectionAnalysis";
import DetectionReport from "./pages/DetectionReport";

const NAV: [string, string, string[]?][] = [
  ["/", "Dashboard"], ["/cases", "Investigations"], ["/evidence", "Evidence Library"], ["/cameras", "Live Cameras"],
  ["sep", ""], ["/go/timeline", "Timeline"], ["/go/people", "Person Search"], ["/go/assistant", "AI Investigation Assistant"], ["/detection-analysis", "AI Detection Analysis"],
  ["/go/reports", "Reports"], ["sep", ""], ["/admin/users", "User Management", ["admin"]], ["/admin/settings", "System Settings", ["admin"]],
];

export default function App() {
  const { user, loading, logout } = useAuth();
  if (loading) return <div className="empty">Loading…</div>;
  if (!user) return <Login />;
  if (user.must_change_password) return <ChangePassword forced />;
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><b>Investigation Platform</b><span>CCTV forensics · restricted system</span></div>
        <nav className="nav">
          {NAV.filter(([, , roles]) => !roles || roles.includes(user.role)).map(([to, name], i) =>
            to === "sep" ? <div key={i} className="sep" /> :
              <NavLink key={to} to={to} end={to === "/"}>{name}</NavLink>)}
        </nav>
        <div className="who">
          <div style={{ color: "var(--text)" }}>{user.full_name}</div>
          <div>{user.badge_number || user.username} · {user.role}</div>
          <div className="row" style={{ marginTop: 8 }}>
            <NavLink to="/account">Account</NavLink><button className="ghost" onClick={logout}>Sign out</button>
          </div>
        </div>
      </aside>
      <main className="main">
        <Routes>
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
      </main>
    </div>
  );
}
