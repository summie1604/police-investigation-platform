export interface User {
  id: string; username: string; full_name: string; badge_number: string | null; rank_title: string | null;
  unit: string | null; role: "admin" | "investigator" | "supervisor"; is_active: boolean;
  must_change_password: boolean; created_at: string; last_login_at: string | null;
}
export interface UserBrief { id: string; username: string; full_name: string; badge_number: string | null }

export type CaseStatus = "open" | "under_investigation" | "pending_review" | "closed" | "archived";
export interface Case {
  id: string; case_number: string; title: string; description: string; incident_location: string | null;
  incident_start: string | null; incident_end: string | null; incident_time_approximate: boolean;
  status: CaseStatus; created_at: string; updated_at: string; my_role: string | null;
  evidence_count: number | null; pending_reviews: number | null;
}

export interface Recording {
  id: string; camera_id: string | null; camera_label: string | null; duration_s: number | null; fps: number | null;
  width: number | null; height: number | null; codec: string | null; metadata_start: string | null;
  reported_start: string | null; start_source: string; start_locked: boolean; analysed_at: string | null;
  model_info: any; analysis_params: any; analysis_stats: any; playback_status: string;
  active_offset_seconds: number; corrected_start: string | null;
}
export interface Evidence {
  id: string; case_id: string; evidence_number: string; kind: string; original_filename: string;
  mime_type: string | null; size_bytes: number; sha256: string; description: string | null;
  source_camera_id: string | null; source_description: string | null; uploaded_by: string; uploaded_at: string;
  acquisition: string; processing_status: string; status_message: string | null; last_verified_at: string | null;
  last_verified_ok: boolean | null; recording: Recording | null; case_number?: string; case_title?: string;
}

export interface TimeInfo {
  media_t: number | null; reported_time: string | null; effective_time: string | null;
  clock_offset_s: number; clock_corrected: boolean; time_known: boolean;
}
export interface Source { recording_id?: string; evidence_id?: string; evidence_number?: string; filename?: string; camera_id?: string | null; camera?: string | null; live?: boolean }

export interface Track {
  id: string; recording_id: string; track_number: number; class_name: string; first_media_t: number;
  last_media_t: number; observation_count: number; max_confidence: number; mean_confidence: number;
  dominant_color: string | null; has_thumbnail: boolean; best_media_t: number | null; time: TimeInfo | null;
  source?: Source;
}

export interface CaseEvent {
  id: string; recording_id: string | null; camera_id: string | null; event_type: string; label: string;
  media_start: number | null; media_end: number | null; occurred_at: string | null; detection_method: string;
  certainty: string; confidence_class: string | null; track_ids: string[]; track_numbers: number[];
  measurements: Record<string, any> | null; description: string | null; review_status: string;
  review_comment: string | null; time: TimeInfo | null; source: Source;
}

export interface Job {
  id: string; case_id: string | null; job_type: string; status: string; progress: number; message: string | null;
  result: any; attempts: number; created_at: string; started_at: string | null; finished_at: string | null; payload: any;
}

export interface TimelineItem extends TimeInfo {
  kind: string; title?: string; media_end: number | null; effective_end: string | null; source: Source;
  event_id?: string; event_type?: string; description?: string; certainty?: string; review_status?: string;
  track_id?: string; track_number?: number; class_name?: string; body?: string; author?: string;
  confidence_class?: string; is_case_activity?: boolean; score?: number;
}

export interface Camera {
  id: string; name: string; location: string | null; description: string | null; stream_path: string;
  status: string; last_checked_at: string | null; last_error: string | null; stream_info: any;
  analysis_active: boolean; recording_active: boolean; clock_note: string | null;
  has_stream_url: boolean; rtsp_url_redacted: string | null;
}

export interface Finding { category: "supporting" | "contradicting" | "insufficient" | "unverifiable" | "observation"; text: string; citations: string[] }
export interface Citation { id: string; kind: string; camera: string | null; evidence_number: string | null; recording_id: string | null; media_t: number | null; time: string | null; clock_corrected: boolean; summary: string; evidence_id?: string; event_id?: string; track_id?: string }
export interface AssistantAnswer {
  id: string; question: string; mode: string; provider: string; created_at: string; intent: string; summary: string;
  findings: Finding[]; citations: Citation[]; ai_narrative: string | null; ai_narrative_label: string | null;
  grounding: any; llm_error: string | null; time_window: [string | null, string | null] | null; safeguards: string[];
}
