// One investigation across every detection capability (docs/21). Mirrors app/services/investigation_overview.py.

export type CapStatus = "found" | "none" | "queued" | "running" | "waiting" | "not_run" | "not_requested" | "not_configured"
  | "not_enabled" | "unavailable" | "failed" | "not_implemented";

export interface Capability {
  key: string; category: string; method: string; status: CapStatus; status_label: string; finding: string;
  checked: boolean; count: number | null; experimental: boolean; message: string | null; tab: string | null;
  model?: string; threshold?: number;
}

export interface VerificationFrame { n: number; t: number; role: string; kind: string; supporting: boolean }
export interface Verification {
  id: string; category: string; category_label: string; detector_name: string; detector_score: number | null; model: string;
  prompt_version: string; status: string; outcome: string | null; state: string; state_label: string; explanation: string | null;
  frames: VerificationFrame[]; supporting_frames: number[]; supporting_times: number[]; observations: Record<string, any>;
  limitations: string[]; message: string | null; latency_s: number | null; attempts: number; created_at: string;
  finished_at: string | null; earlier_attempts: number; note: string;
}

export interface Result {
  source: string; source_label: string; kind: string; id: string; number: number | null; start: number; end: number | null;
  title: string; score: number | null; score_label: string | null; state: string; tracks: number[]; tab: string;
  experimental: boolean; description?: string | null; frame_t?: number | null; verification?: Verification | null;
  trail?: Trail;
}

// docs/25 phase 4: everything an investigator needs to trace a listed result back to the original footage.
export interface Trail {
  video: { evidence_id: string; evidence_number: string; original_filename: string; sha256: string; recording_id: string };
  camera: { id: string | null; label: string | null };
  start: number; end: number | null;
  people: number[]; people_basis: string | null;
  model: { name: string; version: string | null; config_hash: string | null; threshold: number | null; weights_sha256?: string | null } | null;
  confidence: { value: number | null; scale: string | null };
  observations: { type: "measured" | "model_prediction" | "not_measured"; text: string | null; met?: boolean | null; value?: number }[];
  review: { state: string; label: string };
  classification: string;
}

export interface Moment { start: number; end: number; sources: string[]; source_labels: string[]; item_ids: string[]; tracks: number[]; shared_tracks: number[] }

export interface InvestigationOverview {
  recording_id: string; evidence_id: string; duration_s: number | null;
  status: "not_started" | "in_progress" | "completed" | "completed_with_failures";
  analysis: { status: string; message: string | null; job_id: string | null; progress: number | null; progress_message: string | null };
  capabilities: Capability[];
  not_implemented: { category: string; note: string }[];
  excluded: { category: string; note: string }[];
  timeline: Result[]; moments: Moment[];
  counts: { capabilities: number; checked: number; with_results: number; pending: number; failed: number; not_enabled: number; unavailable: number; results: number; confirmed_by_investigator: number; awaiting_review: number };
  fight_analyst: { status: string; finished_at: string | null } | null;
  verification: { enabled: boolean; model: string; categories: Record<string, boolean>; counts: Record<string, number>; pending: number };
  summary: { lines: string[]; caveats: string[]; results: number; generated_from: string };
}

export const OVERALL: Record<InvestigationOverview["status"], { label: string; tone: string }> = {
  not_started: { label: "Not started", tone: "" },
  in_progress: { label: "In progress", tone: "ai" },
  completed: { label: "Completed", tone: "ok" },
  completed_with_failures: { label: "Completed with failures", tone: "bad" },
};

// "none" is deliberately neutral, never green: a detector that found nothing does not clear the footage.
export const STATUS_TONE: Record<CapStatus, string> = {
  found: "exp", none: "info", queued: "ai", running: "ai", waiting: "ai", not_run: "", not_requested: "", not_configured: "",
  not_enabled: "", unavailable: "warn", failed: "bad", not_implemented: "",
};

export const STATE_WORDS: Record<string, string> = {
  potential: "Not reviewed", pending: "Not reviewed", under_review: "Under review", confirmed: "Confirmed", rejected: "Rejected",
  uncertain: "Uncertain", insufficient_footage: "Insufficient footage", flagged: "Flagged",
};

// Visual-check states. "Corroborated" is deliberately not green: it is a second model's reading, not confirmation.
export const VERIFY_TONE: Record<string, string> = {
  corroborated: "warn", uncertain: "", not_supported: "info", insufficient_evidence: "", verification_failed: "bad",
  queued: "ai", running: "ai", cancelled: "",
};
