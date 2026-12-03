// Experimental detectors (docs/20). Shapes returned by /api/experimental-detectors and
// /api/recordings/{id}/experimental-detectors/{detector}.
import type { EvidenceStatus } from "./fight";

export type DetectorId = "weapon" | "theft";
export type DetectorState = "potential" | "under_review" | "confirmed" | "rejected" | "uncertain" | "insufficient_footage";

export interface DetectorListItem { detector: DetectorId; title: string; summary: string; enabled: boolean; vision_enabled: boolean }
export interface DetectorList { detectors: DetectorListItem[]; any_enabled: boolean }

export interface Cue { key: string; met: boolean; evidence_status: EvidenceStatus; text: string; value: number | null }
export interface Box { role: "weapon" | "person" | string; x1: number; y1: number; x2: number; y2: number }
export interface DetectorReview { id: string; decision: DetectorState; comment: string | null; supersedes_id: string | null; by: string | null; at: string }
export interface Detection {
  id: string; detector: DetectorId; number: number; start: number; end: number; duration: number; kind: string;
  score: number | null; title: string; explanation: string; cues: Cue[]; frame_times: number[];
  boxes: Record<string, Box[]> | null; vision: Record<string, any> | null;
  track_ids: { track_id: string; track_number: number; class_name: string }[];
  state: DetectorState; review: DetectorReview | null; history: DetectorReview[];
}
export interface DetectorRunInfo { id: string; status: string; message: string | null; model_name: string; model_version: string; config_hash: string; vision_model: string | null; detections: number; stats: Record<string, any> | null; created_at: string; finished_at: string | null }
export interface DetectorOverview {
  detector: DetectorId; title: string; summary: string; disclaimer: string; model_name: string; model_version: string;
  config: Record<string, any>; setting: { enabled: boolean; vision_enabled: boolean; min_score?: number }; available: boolean; problems: string[];
  vision_available: boolean; vision_problem: string | null; vision_model: string;
  run: DetectorRunInfo | null; pending: DetectorRunInfo | null; last_attempt: DetectorRunInfo | null;
  counts: { identified: number; awaiting_review: number; confirmed: number; rejected: number }; detections: Detection[];
  display_threshold: number | null; hidden_below_threshold: number;
}

export const DETECTOR_DECISIONS: Record<DetectorId, { id: DetectorState; label: string; hint: string; css: string }[]> = {
  weapon: [
    { id: "confirmed", label: "Firearm visible", hint: "The footage shows the person holding or carrying a firearm.", css: "confirmed_fight" },
    { id: "rejected", label: "No firearm", hint: "Something else: a phone, bag, hand, shadow or clothing.", css: "not_a_fight" },
    { id: "uncertain", label: "Uncertain", hint: "Can't tell either way yet.", css: "uncertain" },
    { id: "insufficient_footage", label: "Insufficient footage", hint: "Too small, dark or blurred to judge.", css: "insufficient_footage" },
  ],
  theft: [
    { id: "confirmed", label: "Suspected theft", hint: "The footage shows an item being taken or concealed.", css: "confirmed_fight" },
    { id: "rejected", label: "Not theft", hint: "For example browsing, stocking shelves or using a phone.", css: "not_a_fight" },
    { id: "uncertain", label: "Uncertain", hint: "Can't tell either way yet.", css: "uncertain" },
    { id: "insufficient_footage", label: "Insufficient footage", hint: "Hands or items not visible.", css: "insufficient_footage" },
  ],
};

// Detector-specific wording; everything else in the tab is shared.
export const DETECTOR_META: Record<DetectorId, {
  runLabel: string; legend: [string, string][]; empty: (stats: Record<string, any> | null) => string;
  method: string; subtitle: (d: Detection) => string; vision: (v: Record<string, any>) => string;
}> = {
  weapon: {
    runLabel: "Run firearm check",
    legend: [["var(--brick)", "Red outline: what the detector flagged"], ["var(--text)", "white dashed: the person"]],
    empty: (s) => `Nothing was flagged often enough to raise an episode (${s?.frames_checked ?? 0} frames checked, ${s?.people_tracks ?? 0} people tracked). That does not mean no weapon was present: small or hidden firearms are often missed.`,
    method: "Pretrained gun detector on zoomed views around each tracked person; firearms only, never knives.",
    subtitle: (d) => `Highest detector score ${(d.score ?? 0).toFixed(2)} (not a probability) · flagged in ${d.cues.find((c) => c.key === "repeated")?.value ?? "?"} frames`,
    vision: (v) => `Firearm visible: ${v.firearm_visible ?? "?"} · what is held: ${v.what_is_held ?? "?"}`,
  },
  theft: {
    runLabel: "Run item-handling check",
    legend: [["var(--text)", "White dashed outline: the person"]],
    empty: (s) => `No one stayed at one spot with sustained hand and upper-body movement (${s?.people_tracks ?? 0} people tracked, ${s?.stays ?? 0} stays checked). That does not mean nothing was taken: quick or hidden concealment is missed.`,
    method: "No trained model; fixed rules over stored tracks and movement inside each person's box. It does not recognise theft.",
    subtitle: (d) => `${d.cues.filter((c) => c.met).length} of ${d.cues.length} signs met`,
    vision: (v) => `Handling items: ${v.handling_items ?? "?"} · into a bag or clothing: ${v.item_into_bag_or_clothing ?? "?"} · what: ${v.what_is_handled ?? "?"}`,
  },
};

export const DETECTOR_STATE: Record<DetectorState, { label: string; css: string }> = {
  potential: { label: "Awaiting review", css: "potential" }, under_review: { label: "Under review", css: "under_review" },
  confirmed: { label: "Confirmed by investigator", css: "confirmed" }, rejected: { label: "Rejected by investigator", css: "rejected" },
  uncertain: { label: "Uncertain", css: "uncertain" }, insufficient_footage: { label: "Insufficient footage", css: "uncertain" },
};
