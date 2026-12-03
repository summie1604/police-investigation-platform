// Dev-only mock API: lets the UI run without the FastAPI backend (`npm run dev:mock`).
// Every record here is fictional sample data for frontend work. It is never bundled into a build:
// the plugin only hooks the Vite dev server (`apply: "serve"`).
import type { Plugin } from "vite";

const now = Date.now();
const ago = (min: number) => new Date(now - min * 60_000).toISOString();
const sha = (seed: string) => Array.from({ length: 64 }, (_, i) => "0123456789abcdef"[(seed.charCodeAt(i % seed.length) * (i + 7)) % 16]).join("");

const me = {
  id: "u1", username: "demo.lead", full_name: "Demo Investigator", badge_number: "DI-0001", rank_title: "Inspector",
  unit: "CCTV Unit", role: "investigator", is_active: true, must_change_password: false, created_at: ago(60 * 24 * 90), last_login_at: ago(5),
};
const users = [
  me,
  { ...me, id: "u2", username: "sample.analyst", full_name: "Sample Analyst", badge_number: "SA-0002", role: "supervisor" },
  { ...me, id: "u3", username: "admin", full_name: "System Administrator", badge_number: null, role: "admin" },
];

const cases = [
  { id: "c1", case_number: "DEMO/2026/0001", title: "Altercation outside transit station", description: "Sample case for UI development. Reported disturbance near the east entrance.", incident_location: "Sample Street, east entrance", incident_start: ago(60 * 30), incident_end: ago(60 * 29.5), incident_time_approximate: true, status: "under_investigation", created_at: ago(60 * 26), updated_at: ago(12), my_role: "lead", evidence_count: 3, pending_reviews: 4 },
  { id: "c2", case_number: "DEMO/2026/0002", title: "Retail theft — shopping arcade", description: "Sample case. Items reported missing from a display stand.", incident_location: "Arcade level 1", incident_start: ago(60 * 72), incident_end: null, incident_time_approximate: false, status: "open", created_at: ago(60 * 70), updated_at: ago(90), my_role: "investigator", evidence_count: 2, pending_reviews: 1 },
  { id: "c3", case_number: "DEMO/2026/0003", title: "Vehicle damage in car park", description: "Sample case.", incident_location: "Level B2 car park", incident_start: null, incident_end: null, incident_time_approximate: true, status: "pending_review", created_at: ago(60 * 24 * 6), updated_at: ago(60 * 20), my_role: "investigator", evidence_count: 1, pending_reviews: 0 },
  { id: "c4", case_number: "DEMO/2025/0187", title: "Closed sample investigation", description: "Sample case.", incident_location: "Park entrance", incident_start: ago(60 * 24 * 40), incident_end: null, incident_time_approximate: true, status: "closed", created_at: ago(60 * 24 * 41), updated_at: ago(60 * 24 * 10), my_role: "viewer", evidence_count: 4, pending_reviews: 0 },
];

const rec = (id: string, cam: string, dur: number) => ({
  id, camera_id: null, camera_label: cam, duration_s: dur, fps: 25, width: 1920, height: 1080, codec: "h264", metadata_start: ago(60 * 30),
  reported_start: null, start_source: "metadata", start_locked: false, analysed_at: ago(60 * 20), model_info: { detector: "yolov8n" },
  analysis_params: {}, analysis_stats: { tracks: 42, events: 5 }, playback_status: "ready", active_offset_seconds: 0, corrected_start: null,
});
const evidence = [
  { id: "e1", case_id: "c1", evidence_number: "EV-0001", kind: "video", original_filename: "station_east_cam02.mp4", mime_type: "video/mp4", size_bytes: 412_000_000, sha256: sha("e1"), description: "East entrance camera", source_camera_id: null, source_description: "Station CCTV export", uploaded_by: "u1", uploaded_at: ago(60 * 25), acquisition: "upload", processing_status: "analysed", status_message: null, last_verified_at: ago(60), last_verified_ok: true, recording: rec("r1", "Cam 02 · East entrance", 1260), case_number: "DEMO/2026/0001", case_title: cases[0].title },
  { id: "e2", case_id: "c1", evidence_number: "EV-0002", kind: "video", original_filename: "station_concourse_cam05.mp4", mime_type: "video/mp4", size_bytes: 268_000_000, sha256: sha("e2"), description: null, source_camera_id: null, source_description: null, uploaded_by: "u1", uploaded_at: ago(60 * 24), acquisition: "upload", processing_status: "processing", status_message: "Detecting people (48%)", last_verified_at: null, last_verified_ok: null, recording: rec("r2", "Cam 05 · Concourse", 840), case_number: "DEMO/2026/0001", case_title: cases[0].title },
  { id: "e3", case_id: "c1", evidence_number: "EV-0003", kind: "image", original_filename: "witness_photo.jpg", mime_type: "image/jpeg", size_bytes: 3_400_000, sha256: sha("e3"), description: "Witness photo", source_camera_id: null, source_description: "Witness phone", uploaded_by: "u2", uploaded_at: ago(60 * 22), acquisition: "upload", processing_status: "stored", status_message: null, last_verified_at: ago(300), last_verified_ok: true, recording: null, case_number: "DEMO/2026/0001", case_title: cases[0].title },
  { id: "e4", case_id: "c2", evidence_number: "EV-0001", kind: "video", original_filename: "arcade_l1_cam11.mp4", mime_type: "video/mp4", size_bytes: 150_000_000, sha256: sha("e4"), description: null, source_camera_id: null, source_description: null, uploaded_by: "u1", uploaded_at: ago(60 * 60), acquisition: "upload", processing_status: "failed", status_message: "Unsupported codec (sample error)", last_verified_at: null, last_verified_ok: null, recording: null, case_number: "DEMO/2026/0002", case_title: cases[1].title },
];

const events = [
  { id: "ev1", recording_id: "r1", camera_id: null, event_type: "altercation", label: "Suspected altercation", media_start: 312.4, media_end: 331.0, occurred_at: ago(60 * 30 - 5), detection_method: "heuristic", certainty: "suspected", confidence_class: "medium", track_ids: [], track_numbers: [4, 7], measurements: null, description: "Two tracks in close proximity with rapid movement.", review_status: "pending", review_comment: null, time: null, source: { evidence_number: "EV-0001", camera: "Cam 02" } },
  { id: "ev2", recording_id: "r1", camera_id: null, event_type: "running", label: "Running", media_start: 340.2, media_end: 344.8, occurred_at: ago(60 * 30 - 6), detection_method: "rule", certainty: "suspected", confidence_class: "low", track_ids: [], track_numbers: [7], measurements: null, description: null, review_status: "confirmed", review_comment: "Matches witness account.", time: null, source: { evidence_number: "EV-0001", camera: "Cam 02" } },
  { id: "ev3", recording_id: "r1", camera_id: null, event_type: "loitering", label: "Loitering", media_start: 60, media_end: 250, occurred_at: ago(60 * 30 - 1), detection_method: "rule", certainty: "suspected", confidence_class: null, track_ids: [], track_numbers: [2], measurements: null, description: null, review_status: "pending", review_comment: null, time: null, source: { evidence_number: "EV-0001", camera: "Cam 02" } },
];

const timeline = [
  { kind: "recording", title: "Recording starts · Cam 02", media_t: 0, media_end: 1260, reported_time: null, effective_time: ago(60 * 30), effective_end: ago(60 * 9), clock_offset_s: 0, clock_corrected: false, time_known: true, source: { evidence_number: "EV-0001", camera: "Cam 02" } },
  { kind: "event", title: "Suspected altercation", event_type: "altercation", certainty: "suspected", review_status: "pending", media_t: 312.4, media_end: 331, reported_time: null, effective_time: ago(60 * 30 - 5), effective_end: null, clock_offset_s: 0, clock_corrected: false, time_known: true, source: { evidence_number: "EV-0001", camera: "Cam 02" }, description: "Two tracks in close proximity." },
  { kind: "event", title: "Running", event_type: "running", certainty: "suspected", review_status: "confirmed", media_t: 340.2, media_end: 344.8, reported_time: null, effective_time: ago(60 * 30 - 6), effective_end: null, clock_offset_s: 0, clock_corrected: false, time_known: true, source: { evidence_number: "EV-0001", camera: "Cam 02" } },
  { kind: "note", title: "Investigator note", body: "Witness places the incident at the east doors.", author: "Demo Investigator", media_t: null, media_end: null, reported_time: null, effective_time: ago(60 * 20), effective_end: null, clock_offset_s: 0, clock_corrected: false, time_known: true, source: {}, is_case_activity: true },
];

const cameras = [
  { id: "cam1", name: "Sample Cam A", location: "Demo lobby", description: null, stream_path: "cam-a", status: "online", last_checked_at: ago(2), last_error: null, stream_info: { width: 1920, height: 1080 }, analysis_active: true, recording_active: false, clock_note: null, has_stream_url: true, rtsp_url_redacted: "rtsp://***@10.0.0.20:554/stream1" },
  { id: "cam2", name: "Sample Cam B", location: "Demo car park", description: null, stream_path: "cam-b", status: "offline", last_checked_at: ago(30), last_error: "Connection timed out (sample)", stream_info: null, analysis_active: false, recording_active: false, clock_note: "DVR clock not NTP-synced", has_stream_url: true, rtsp_url_redacted: "rtsp://***@10.0.0.21:554/stream1" },
];

const dashboard = {
  active_cases: cases.filter((c) => !["closed", "archived"].includes(c.status)),
  recent_cases: cases.slice(0, 3).map((c, i) => ({ ...c, last_accessed_at: ago(10 + i * 70) })),
  jobs: [
    { id: "j1", type: "video_analysis", status: "running", progress: 0.48, message: "EV-0002 · detecting people" },
    { id: "j2", type: "fight_detection", status: "queued", progress: 0, message: "EV-0002" },
  ],
  processing: [{ id: "e4", case_id: "c2", evidence_number: "EV-0001", filename: "arcade_l1_cam11.mp4", status: "failed", message: "Unsupported codec (sample error)" }],
  pending_reviews: [{ case_id: "c1", case_number: "DEMO/2026/0001", count: 4 }, { case_id: "c2", case_number: "DEMO/2026/0002", count: 1 }],
  cameras: { online: 1, total: 2, recording: 0, analysing: 1 },
};

const detectionOverview = {
  totals: { recordings_analysed: 2, windows: 942, high_windows: 18, incidents: 3, confirmed: 1, rejected: 1, unreviewed: 1, missed_reported: 1 },
  weaknesses: [] as any[], false_alarms: [] as any[], missed: [] as any[], recordings: [] as any[], metrics: null,
  metrics_note: "No labelled test set exists yet, so no accuracy figures are shown (sample data).",
};

let signedIn = true; // sign out in the UI to see the login screen; any username/password signs back in

// ---------------------------------------------------------------- fight detection sample (recording r1, 21 min)
const DUR = 1260;
const score = (t: number) => {
  const bump = (c: number, w: number, h: number) => h * Math.exp(-((t - c) ** 2) / (2 * w * w));
  return Math.min(0.99, 0.06 + 0.05 * Math.abs(Math.sin(t / 37)) + bump(318, 9, 0.84) + bump(702, 6, 0.66) + bump(1044, 5, 0.73) + bump(880, 10, 0.38));
};
const fightWindows = Array.from({ length: Math.floor((DUR - 4) / 2) + 1 }, (_, k) => ({ start: k * 2, end: k * 2 + 4, score: +score(k * 2 + 2).toFixed(4) }));
const label = (id: string, decision: string, decision_label: string, a: number, b: number, by: string, comment: string | null, kind: "incident_review" | "missed_incident" = "incident_review") => ({
  id, kind, decision, decision_label, media_start: a, media_end: b, run_id: "run-x3d-1", comment,
  model_snapshot: { max_score: +score((a + b) / 2).toFixed(2), threshold: 0.7, run_id: "run-x3d-1", windows: [] }, supersedes_id: null, by, at: ago(60 * 3),
});
const mkIncident = (number: number, start: number, end: number, state: string, review: any) => {
  const ws = fightWindows.filter((w) => w.end > start && w.start < end).map((w) => ({ ...w, flagged: w.score >= 0.7 }));
  const peakW = ws.reduce((a, b) => (b.score > a.score ? b : a), ws[0]);
  const level = peakW.score >= 0.8 ? "strong" : "possible";
  return { key: `inc-${number}`, number, run_id: "run-x3d-1", start, end, duration: end - start, peak: peakW.score, peak_start: peakW.start,
    positive_windows: ws.filter((w) => w.flagged).length, indication: { level, label: level === "strong" ? "Strong fight indication" : "Possible fight activity", score: peakW.score },
    windows: ws, state, review, history: review ? [review] : [] };
};
const incidents = [
  mkIncident(1, 304, 334, "potential", null),
  mkIncident(2, 694, 712, "confirmed", label("l1", "confirmed_fight", "Confirmed fight", 694, 712, "Demo Investigator", "Two people exchange blows by the ticket barrier.")),
  mkIncident(3, 1036, 1052, "rejected", label("l2", "not_a_fight", "Not a fight", 1036, 1052, "Sample Analyst", "Children play-wrestling near the bench.")),
];
const fightOverview = {
  recording: { id: "r1", evidence_id: "e1", evidence_number: "EV-0001", name: "station_east_cam02.mp4", description: "East entrance camera", camera: "Cam 02 · East entrance",
    duration_s: DUR, width: 1920, height: 1080, fps: 25, processing_status: "analysed", playback_status: "ready", case_id: "c1" },
  detector: { name: "X3D-M", status: "succeeded", active_run_id: null, last_failed: null, run_id: "run-x3d-1", finished_at: ago(60 * 19), windows_scored: fightWindows.length },
  windows: fightWindows, incidents,
  counts: { identified: 3, awaiting_review: 1, confirmed: 1, rejected: 1, uncertain: 0, under_review: 0 },
  missed_reports: [label("m1", "missed", "Reported missed fight", 872, 890, "Demo Investigator", "Shoving match at the far left of frame.", "missed_incident")],
  analysis: { run_id: "an-1", status: "succeeded", finished_at: ago(60 * 18), stale: false },
  thresholds: { incident: 0.7, strong_wording: 0.8, merge_s: 20 },
  explain: "X3D-M scores each 4-second stretch from 0 to 1 for how much it resembles fighting in its training footage. A high score is a reason to look, not a finding.",
  settings: { detector_enabled: true, detector_available: true, detector_problems: [], analyst_enabled: true, vision_enabled: false },
  technical: { model_name: "X3D-M (RWF-2000)", model_version: "sample", weights_sha256: sha("weights"), runtime: { torch: "2.x", opencv: "5.x" },
    config: { num_frames: 32, window_s: 4, stride_s: 2, size: 224, crop: "centre", review_threshold: 0.7 } },
};
const finding = (id: string, subject: string, category: string, category_label: string, evidence_status: string, a: number, b: number, title: string, explanation: string, extra: any = {}) => ({
  id, run_id: "an-1", subject, subject_label_id: null, category, category_label, evidence_status, media_start: a, media_end: b, title, explanation,
  support: { frames: [a + 1, (a + b) / 2, b - 1], ...extra }, investigator: null, review_history: [],
});
const analysis = {
  run: { id: "an-1", status: "succeeded", message: null, vision_model: null, x3d_run_id: "run-x3d-1", labels_seen: 3, created_at: ago(60 * 19), finished_at: ago(60 * 18), progress: 1, progress_message: null },
  pending: null,
  findings: [
    finding("f0", "recording", "footage_profile", "Footage profile", "measured", 0, DUR, "Footage profile", "1080p at 25 fps. Average brightness is moderate; the scene is busiest between 5 and 6 minutes."),
    finding("f1", "incident", "outside_centre_crop", "Outside the centre crop", "measured", 304, 334, "Most movement sits near the left edge", "62% of the detected people in this stretch are outside the central square the detector sees."),
    finding("f2", "incident", "crowded_scene", "Crowded scene", "measured", 304, 334, "Crowded scene", "Up to 11 people in frame at once, which can blur which movement the detector reacts to."),
    finding("f3", "missed_report", "small_subjects", "Small subjects", "measured", 872, 890, "People are small in frame", "The people involved fill about 3% of the frame height-wise, below what the detector handles well."),
    finding("f4", "unflagged_activity", "unflagged_activity", "Unflagged activity", "ai_suggested", 540, 552, "Rapid movement the detector scored low", "Two tracks converge quickly, then separate. Worth a look."),
  ],
  profile: {}, settings: { enabled: true, vision_enabled: false, vision_model: "none" }, thresholds: {}, explain: "",
};
const investigation = {
  recording_id: "r1", evidence_id: "e1", duration_s: DUR, status: "completed",
  analysis: { status: "succeeded", message: null, job_id: null, progress: 1, progress_message: null },
  capabilities: [
    { key: "people", category: "People & vehicles", method: "YOLOv8 + ByteTrack", status: "found", status_label: "Found", finding: "42 tracks", checked: true, count: 42, experimental: false, message: null, tab: "other" },
    { key: "fight", category: "Fight", method: "X3D-M", status: "found", status_label: "Found", finding: "3 potential incidents", checked: true, count: 3, experimental: false, message: null, tab: "fight" },
  ],
  not_implemented: [], excluded: [], timeline: [], moments: [],
  counts: { capabilities: 2, checked: 2, with_results: 2, pending: 0, failed: 0, not_enabled: 0, unavailable: 0, results: 3, confirmed_by_investigator: 1, awaiting_review: 1 },
  fight_analyst: { status: "succeeded", finished_at: ago(60 * 18) },
  verification: { enabled: false, model: "none", categories: {}, counts: {}, pending: 0 },
  summary: { lines: ["Fight detection raised 3 potential incidents; 1 confirmed, 1 rejected, 1 awaiting review."], caveats: ["Sample data for frontend development."], results: 3, generated_from: "mock" },
};
/** Synthetic CCTV still for any time t: an SVG "scene" with a timestamp, so frame thumbnails render without real footage. */
const frameSvg = (t: number) => {
  const hue = Math.round((t * 3) % 360), x = 120 + ((t * 7) % 360), y = 150 + Math.sin(t / 9) * 30;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="hsl(${hue},35%,18%)"/><stop offset="1" stop-color="#05060a"/></linearGradient></defs>
<rect width="640" height="360" fill="url(#g)"/><path d="M0 260 L640 220 L640 360 L0 360Z" fill="#0d1017"/>
<g fill="none" stroke="rgba(255,255,255,.08)">${Array.from({ length: 9 }, (_, i) => `<line x1="${i * 80}" y1="220" x2="${320 + (i - 4) * 160}" y2="360"/>`).join("")}</g>
<g fill="rgba(200,210,255,.55)"><ellipse cx="${x}" cy="${y + 60}" rx="14" ry="38"/><circle cx="${x}" cy="${y + 12}" r="11"/>
<ellipse cx="${x + 46}" cy="${y + 66}" rx="13" ry="36"/><circle cx="${x + 46}" cy="${y + 20}" r="10"/></g>
<rect x="12" y="12" width="210" height="26" rx="4" fill="rgba(0,0,0,.55)"/><text x="22" y="30" fill="#e5e7eb" font-family="monospace" font-size="14">CAM 02  ${String(Math.floor(t / 60)).padStart(2, "0")}:${(t % 60).toFixed(1).padStart(4, "0")}  SAMPLE</text></svg>`;
};

type Handler = (m: RegExpMatchArray, method: string) => unknown;
const UNAUTH = Symbol("unauth");
const routes: [string, RegExp, Handler][] = [
  ["GET", /^\/api\/auth\/me$/, () => (signedIn ? { user: me, csrf_token: "mock" } : UNAUTH)],
  ["POST", /^\/api\/auth\/login$/, () => { signedIn = true; return { user: me, csrf_token: "mock" }; }],
  ["POST", /^\/api\/auth\/logout$/, () => { signedIn = false; return {}; }],
  ["GET", /^\/api\/dashboard$/, () => dashboard],
  ["GET", /^\/api\/cases$/, () => cases],
  ["GET", /^\/api\/cases\/([^/]+)$/, (m) => cases.find((c) => c.id === m[1]) ?? null],
  ["GET", /^\/api\/cases\/([^/]+)\/evidence$/, (m) => evidence.filter((e) => e.case_id === m[1])],
  ["GET", /^\/api\/cases\/([^/]+)\/events$/, (m) => (m[1] === "c1" ? events : [])],
  ["GET", /^\/api\/cases\/([^/]+)\/timeline$/, (m) => ({ items: m[1] === "c1" ? timeline : [], notes: ["Times shown are camera clock times unless corrected."] })],
  ["GET", /^\/api\/cases\/([^/]+)\/members$/, () => [{ user: users[0], case_role: "lead" }, { user: users[1], case_role: "investigator" }]],
  ["GET", /^\/api\/cases\/([^/]+)\/notes$/, () => [{ id: "n1", body: "Witness places the incident at the east doors.", author: users[0], created_at: ago(60 * 20), related_media_t: null }]],
  ["GET", /^\/api\/evidence$/, () => evidence],
  ["GET", /^\/api\/evidence\/([^/]+)$/, (m) => evidence.find((e) => e.id === m[1]) ?? null],
  ["GET", /^\/api\/cameras(\/registry)?$/, () => cameras],
  ["GET", /^\/api\/users$/, () => users],
  ["GET", /^\/api\/users\/directory$/, () => users],
  ["GET", /^\/api\/detection-analysis\/overview$/, () => detectionOverview],
  ["GET", /^\/api\/assistant\/status$/, () => ({ available: false, provider: "none", note: "Mock mode" })],
  ["GET", /^\/api\/settings$/, () => ({})],
  ["GET", /^\/api\/recordings\/r1\/fight-detection$/, () => fightOverview],
  ["GET", /^\/api\/recordings\/r1\/detection-analysis$/, () => analysis],
  ["GET", /^\/api\/recordings\/r1\/investigation$/, () => investigation],
  ["GET", /^\/api\/experimental-detectors$/, () => ({ detectors: [] })],
  ["GET", /^\/api\/evidence\/([^/]+)\/custody$/, () => [
    { id: "cu1", at: ago(60 * 25), action: "uploaded", actor: users[0], sha256_observed: sha("e1") },
    { id: "cu2", at: ago(60), action: "integrity_verified", actor: users[0], sha256_observed: sha("e1") }]],
];

export function mockApi(): Plugin {
  return {
    name: "pip-mock-api",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = (req.url || "").split("?")[0];
        if (!url.startsWith("/api/")) return next();
        const method = req.method || "GET";
        if (method === "GET" && /^\/api\/recordings\/[^/]+\/frame$/.test(url)) {
          const t = Number(new URLSearchParams((req.url || "").split("?")[1] || "").get("t")) || 0;
          res.setHeader("Content-Type", "image/svg+xml"); res.setHeader("Cache-Control", "max-age=3600");
          res.end(frameSvg(t)); return;
        }
        const hit = routes.find(([m, re]) => m === method && re.test(url));
        res.setHeader("Content-Type", "application/json");
        if (hit) {
          const body = hit[2](url.match(hit[1])!, method);
          if (body === UNAUTH) { res.statusCode = 401; res.end(JSON.stringify({ detail: "Not signed in (mock)" })); return; }
          if (body === null) { res.statusCode = 404; res.end(JSON.stringify({ detail: "Not found (mock)" })); return; }
          res.end(JSON.stringify(body));
          return;
        }
        // Unmocked: GETs return an empty list, writes are refused so nothing looks saved when it is not.
        if (method === "GET") { res.end("[]"); return; }
        res.statusCode = 501;
        res.end(JSON.stringify({ detail: `Not available in mock mode: ${method} ${url}` }));
      });
    },
  };
}
