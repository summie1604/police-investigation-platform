// Fight-detection investigation types (docs/19). X3D-M is the only detector; the analyst never detects.

export type IncidentState = "potential" | "under_review" | "confirmed" | "rejected" | "uncertain";
export type EvidenceStatus = "measured" | "ai_suggested" | "insufficient";

export interface Label {
  id: string; kind: "incident_review" | "missed_incident"; decision: string; decision_label: string;
  media_start: number; media_end: number; run_id: string | null; comment: string | null;
  model_snapshot: { max_score: number; threshold: number; run_id: string | null; windows: { start: number; end: number; score: number }[] };
  supersedes_id: string | null; by: string | null; at: string;
}

export interface Incident {
  key: string; number: number; run_id: string; start: number; end: number; duration: number; peak: number; peak_start: number;
  positive_windows: number; indication: { level: "strong" | "possible" | "low"; label: string; score: number };
  windows: { start: number; end: number; score: number; flagged: boolean }[];
  state: IncidentState; review: Label | null; history: Label[];
  // docs/25 phase 1: measured corroboration; rule "none" = original behaviour (every incident listed)
  corroboration?: { rule: string; passed: boolean; observations: string[];
    measures: { windows: number; windows_over: number; max_people: number; two_people_share: number; contact_share: number } };
}

export interface FightOverview {
  recording: { id: string; evidence_id: string; evidence_number: string; name: string; description: string | null; camera: string | null;
    duration_s: number | null; width: number | null; height: number | null; fps: number | null; processing_status: string;
    playback_status: string; case_id: string };
  detector: { name: string; status: string; active_run_id: string | null; last_failed: string | null; run_id: string | null;
    finished_at: string | null; windows_scored: number };
  windows: { start: number; end: number; score: number }[];
  incidents: Incident[];
  counts: { identified: number; awaiting_review: number; confirmed: number; rejected: number; uncertain: number; under_review: number };
  missed_reports: Label[];
  analysis: { run_id: string; status: string; finished_at: string | null; stale: boolean } | null;
  thresholds: { incident: number; strong_wording: number; merge_s: number };
  explain: string;
  settings: { detector_enabled: boolean; detector_available: boolean; detector_problems: string[]; analyst_enabled: boolean; vision_enabled: boolean };
  technical: { model_name: string; model_version: string; weights_sha256: string | null; runtime: Record<string, string> | null; config: Record<string, any> };
}

export interface Finding {
  id: string; run_id: string; subject: "incident" | "missed_report" | "unflagged_activity" | "recording"; subject_label_id: string | null;
  category: string; category_label: string; evidence_status: EvidenceStatus; media_start: number; media_end: number;
  title: string; explanation: string; support: { frames?: number[]; measured?: Record<string, number>; x3d?: any; footage?: any; people?: any; vision?: any; note?: string; model?: string };
  investigator: { decision: "agree" | "disagree" | "unsure"; comment: string | null; by: string | null; at: string } | null;
  review_history: { decision: string; comment: string | null; at: string }[];
}

export interface AnalystRun { id: string; status: string; message: string | null; vision_model: string | null; x3d_run_id: string;
  labels_seen: number; created_at: string; finished_at: string | null; progress: number | null; progress_message: string | null }

export interface Analysis {
  run: AnalystRun | null; pending: AnalystRun | null; findings: Finding[]; profile: any;
  settings: { enabled: boolean; vision_enabled: boolean; vision_model: string }; thresholds: Record<string, number>; explain: string;
}

export const DECISIONS: { id: string; label: string; hint: string }[] = [
  { id: "confirmed_fight", label: "Confirmed fight", hint: "The footage shows a fight." },
  { id: "not_a_fight", label: "Not a fight", hint: "Something else triggered the detector." },
  { id: "uncertain", label: "Uncertain", hint: "Can't tell either way yet." },
  { id: "insufficient_footage", label: "Insufficient footage", hint: "The camera doesn't show enough." },
];

export const STATE_LABEL: Record<IncidentState | "reported", string> = {
  potential: "Awaiting review", under_review: "Under review", confirmed: "Confirmed by investigator",
  rejected: "Rejected by investigator", uncertain: "Uncertain", reported: "Reported missed",
};

export const EV_LABEL: Record<EvidenceStatus, string> = { measured: "Measured", ai_suggested: "AI-suggested", insufficient: "Not enough evidence" };

export const clock = (t: number | null | undefined) => {
  if (t === null || t === undefined || Number.isNaN(t)) return "—";
  const m = Math.floor(t / 60), s = Math.floor(t - m * 60);
  return `${m}:${String(s).padStart(2, "0")}`;
};
export const clockPrecise = (t: number) => {
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${m}:${s.toFixed(2).padStart(5, "0")}`;
};
export const frameUrl = (recId: string, t: number, w = 480) => `/api/recordings/${recId}/frame?t=${Math.max(0, t).toFixed(1)}&w=${w}`;
export const span = (a: number, b: number) => `${clock(a)} – ${clock(b)}`;
export const secs = (n: number) => (n >= 60 ? `${Math.floor(n / 60)} min ${Math.round(n % 60)} s` : `${Math.round(n)} s`);
