"""Job handlers. Each handler reads originals read-only and writes results in one transaction.

A failure anywhere rolls back that transaction: the evidence item is marked failed with a message,
the original file is never touched, and previous analysis results stay intact.
"""

from __future__ import annotations

import subprocess
import threading
import uuid
from datetime import timedelta

from sqlalchemy.orm import Session

from ai_engine import video as vid
from ai_engine.analyzer import AnalysisParams, Cancelled, VideoAnalyzer
from app import audit, storage
from app.config import get_settings
from app.models import (Camera, DerivedClip, EvidenceItem, EvidenceKind, Event, Job, ProcessingStatus, Recording,
                        User, utcnow)
from app.services import analysis as analysis_svc
from app.services import cameras as cam_svc
from app.services import evidence as ev_svc
from app.services import jobs as jobs_svc

_models: dict = {}
KEYFRAME_WAIT_S = 30.0


def models() -> tuple:
    """Load detector + embedder once per worker process. Production: only models whose licence is cleared."""
    from app import model_licences
    model_licences.require(*model_licences.analysis_keys())
    if not _models:
        from ai_engine.appearance import AppearanceEmbedder
        from ai_engine.detector import YOLODetector

        s = get_settings()
        _models["detector"] = YOLODetector(s.yolo_model, s.yolo_confidence, s.yolo_device)
        _models["embedder"] = AppearanceEmbedder(s.appearance_backend, s.yolo_device)
    return _models["detector"], _models["embedder"]


class JobCancelled(Exception):
    pass


# Set by the recorder on shutdown: running recordings stop, finalise and are saved (roadmap Phase 3).
SHUTDOWN = threading.Event()


def _progress_fns(db: Session, job: Job):
    state = {"cancel": False}

    def progress(frac: float, msg: str) -> None:
        if not jobs_svc.heartbeat(db, job.id, round(frac, 3), msg):
            state["cancel"] = True

    return progress, lambda: state["cancel"]


def analyse_recording(db: Session, job: Job) -> dict:
    rec = db.get(Recording, uuid.UUID(job.payload["recording_id"]))
    ev = rec.evidence
    ev.processing_status, ev.status_message = ProcessingStatus.processing.value, None
    db.commit()
    params = AnalysisParams.from_dict(job.payload.get("params"))
    progress, cancelled = _progress_fns(db, job)
    try:
        detector, embedder = models()
    except Exception as exc:  # licence gate or model load failure: say so on the evidence, never leave it "processing"
        db.rollback()
        _mark(db, ev, ProcessingStatus.failed, f"analysis could not start: {exc}"[:1000])
        raise
    try:
        result = VideoAnalyzer(detector, embedder).analyze(str(storage.path_for(ev.storage_key)), params,
                                                           progress, cancelled)
        summary, cleanup = analysis_svc.persist(db, rec, result, job.payload.get("params") or {})
        ev.processing_status = ProcessingStatus.analysed.value
        ev.status_message = f"{summary['tracks']} tracks, {summary['events']} suspected/rule events"
        ev_svc.custody(db, ev, "analysed", None, None, {"job_id": str(job.id), "model_info": result.model_info,
                                                        "stats": result.stats})
        audit.record(db, "analysis.completed", case_id=rec.case_id, object_type="recording", object_id=rec.id,
                     details={"job_id": str(job.id), **{k: summary[k] for k in ("tracks", "events")}})
        db.commit()
        analysis_svc.cleanup_derived(cleanup)
        from app.services import experimental_x3d, fight
        try:  # tracks now exist: freeze the corroboration of a fight run that finished before tracking did
            run = fight.latest_run(db, rec.id)
            if run and fight.freeze_corroboration(db, run):
                db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        try:  # fight detection (X3D-M) follows automatically on its own worker
            experimental_x3d.maybe_queue(db, rec, job.created_by)
            db.commit()
        except Exception:  # noqa: BLE001 - never fail a finished analysis over the follow-up
            db.rollback()
        from app.services import detectors
        try:  # experimental detectors (docs/20): only those an administrator switched on; each on its own worker
            detectors.maybe_queue(db, rec, job.created_by)
            db.commit()
        except Exception:  # noqa: BLE001
            db.rollback()
        return summary
    except Cancelled:
        db.rollback()
        _mark(db, ev, ProcessingStatus.ready, "analysis cancelled; previous results (if any) unchanged")
        raise JobCancelled()
    except Exception as exc:
        db.rollback()
        _mark(db, ev, ProcessingStatus.failed, f"analysis failed: {exc}"[:1000])
        raise


def _mark(db: Session, ev: EvidenceItem, status: ProcessingStatus, msg: str) -> None:
    ev = db.get(EvidenceItem, ev.id)
    ev.processing_status, ev.status_message = status.value, msg
    db.commit()


def make_playback(db: Session, job: Job) -> dict:
    rec = db.get(Recording, uuid.UUID(job.payload["recording_id"]))
    src = storage.path_for(rec.evidence.storage_key)
    tmp = storage.scratch_path(".mp4")
    try:
        vid.transcode_for_browser(src, tmp, get_settings().ffmpeg_binary)
        key = storage.derived_key(rec.case_id, "playback", f"{rec.id}.mp4")
        sha, size = storage.store_file(tmp, key)
        rec.playback_key, rec.playback_status = key, "ready"
        db.commit()
        return {"sha256": sha, "size": size}
    except Exception:
        tmp.unlink(missing_ok=True)
        db.rollback()
        rec = db.get(Recording, rec.id)
        rec.playback_status = "failed"
        db.commit()
        raise


def extract_clip(db: Session, job: Job) -> dict:
    clip = db.get(DerivedClip, uuid.UUID(job.payload["clip_id"]))
    src_ev = db.get(EvidenceItem, clip.source_evidence_id)
    tmp = storage.scratch_path(".mp4")
    try:
        # Integrity check of the source before deriving from it.
        if storage.sha256_of(src_ev.storage_key) != src_ev.sha256:
            raise RuntimeError("source evidence hash mismatch — refusing to derive a clip")
        tool = vid.extract_clip(storage.path_for(src_ev.storage_key), tmp, clip.media_start, clip.media_end,
                                get_settings().ffmpeg_binary)
        key = storage.derived_key(clip.case_id, "clips", f"{clip.id}.mp4")
        sha, size = storage.store_file(tmp, key)
        clip.storage_key, clip.sha256, clip.size_bytes, clip.status, clip.tool_info = key, sha, size, "ready", tool
        ev_svc.custody(db, src_ev, "clip_derived", db.get(User, clip.created_by), src_ev.sha256,
                       {"clip_id": str(clip.id), "media_start": clip.media_start, "media_end": clip.media_end,
                        "clip_sha256": sha})
        db.commit()
        return {"clip_id": str(clip.id), "sha256": sha, "size": size}
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        db.rollback()
        clip = db.get(DerivedClip, clip.id)
        clip.status, clip.reason = "failed", f"{clip.reason or ''} [error: {exc}]"[:2000]
        db.commit()
        raise


def _camera_source(cam: Camera) -> str:
    return cam_svc.source_url(cam)


def record_camera(db: Session, job: Job) -> dict:
    """Record a live stream into a NEW evidence item (stream copy, no re-encode)."""
    cam = db.get(Camera, uuid.UUID(job.payload["camera_id"]))
    user = db.get(User, uuid.UUID(job.payload["user_id"]))
    case_id = uuid.UUID(job.payload["case_id"])
    duration = int(job.payload["duration_s"])
    tmp = storage.scratch_path(".mp4")
    started = utcnow()
    cam.recording_active = True
    db.commit()
    try:
        src = _camera_source(cam)
        # RTSP: force TCP. Anything else (test/simulated source) is read at native rate like a live feed.
        src_args = ["-rtsp_transport", "tcp"] if src.lower().startswith("rtsp") else ["-re"]
        # Stream copy can only begin at a keyframe; cameras with long GOPs ("smart codecs") may send one
        # only every 5-20 s. So no fixed `-t`: the requested duration is timed from the moment footage is
        # actually being written, and ffmpeg is stopped with 'q' so the MP4 is finalised properly.
        # Fragmented MP4: every keyframe closes a fragment, so footage captured before a crash stays playable,
        # and the growing file can be probed to measure how much decodable footage has actually been written.
        cmd = [vid.ffmpeg_binary(get_settings().ffmpeg_binary), "-hide_banner", "-loglevel", "error", "-nostats",
               *src_args, "-i", src, "-map", "0:v:0", "-c", "copy",
               "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-y", str(tmp)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        progress, cancelled = _progress_fns(db, job)
        first_data_at = None
        stop_reason = None
        captured = 0.0
        while proc.poll() is None:
            try:
                proc.wait(timeout=2)
                break
            except subprocess.TimeoutExpired:
                pass
            now = utcnow()
            if tmp.exists() and tmp.stat().st_size > 1024:
                p = vid.probe(tmp, get_settings().ffmpeg_binary)  # read-only probe of the growing file
                if p.decodable and p.duration_s:
                    captured = p.duration_s
                    if first_data_at is None:
                        first_data_at = now - timedelta(seconds=captured)  # approx. wall time of first frame
            if first_data_at is None and (now - started).total_seconds() > KEYFRAME_WAIT_S:
                stop_reason = "no_keyframe"
            elif captured >= duration:
                stop_reason = "duration_reached"
            elif SHUTDOWN.is_set():
                stop_reason = "worker_shutdown"
            elif cancelled():
                stop_reason = "stopped_by_user"
            progress(min(0.99, captured / duration), "recording" if first_data_at else "waiting for first keyframe")
            if stop_reason:
                try:
                    proc.stdin.write("q")
                    proc.stdin.flush()
                    proc.wait(timeout=15)
                except Exception:
                    proc.terminate()
                    proc.wait(timeout=10)
                break
        if first_data_at is None and tmp.exists() and tmp.stat().st_size > 1024 and vid.probe(tmp).decodable:
            first_data_at = utcnow()  # short stream that ended before the first probe
        stderr = proc.stderr.read() if proc.stderr else ""
        if stop_reason == "no_keyframe" or not tmp.exists() or tmp.stat().st_size == 0:
            raise RuntimeError(f"no decodable footage received within {KEYFRAME_WAIT_S:.0f}s "
                               f"(camera offline or no keyframe): {stderr.strip()[:300]}")
        ended = utcnow()
        from sqlalchemy import select

        from app.models import Case

        case = db.execute(select(Case).where(Case.id == case_id).with_for_update().execution_options(populate_existing=True)).scalar_one()
        case.evidence_counter += 1
        ev_id = uuid.uuid4()
        key = storage.original_key(case_id, ev_id)
        sha, size = storage.store_file(tmp, key)
        name = f"{cam.name}_{started.strftime('%Y%m%dT%H%M%SZ')}.mp4"
        ev = EvidenceItem(id=ev_id, case_id=case_id, evidence_number=f"EV-{case.evidence_counter:04d}",
                          kind=EvidenceKind.video.value, original_filename=name, mime_type="video/mp4",
                          size_bytes=size, sha256=sha, storage_key=key, source_camera_id=cam.id,
                          source_description=f"Live recording from registered camera '{cam.name}'",
                          uploaded_by=user.id, current_custodian_id=user.id, acquisition="live_recording")
        db.add(ev)
        db.flush()
        ev_svc.custody(db, ev, "recorded_from_live", user, sha,
                       {"camera_id": str(cam.id), "authorisation": job.payload.get("authorisation"),
                        "requested_at": started.isoformat(), "first_footage_at": first_data_at.isoformat(),
                        "ended_at": ended.isoformat(), "stop_reason": stop_reason or "stream_ended",
                        "clock_basis": "server UTC clock when footage writing began (±1 s; approximate)"})
        audit.record(db, "camera.recording.saved", actor=user, case_id=case_id, object_type="evidence",
                     object_id=ev.id, details={"camera_id": str(cam.id), "sha256": sha, "size": size})
        cam.recording_active = False
        db.commit()
        ev_svc.validate_and_describe(db, ev, user, camera_id=cam.id, camera_label=cam.name)
        rec = ev.recording
        if rec is not None and rec.reported_start is None:
            rec.reported_start, rec.start_source = first_data_at, "server_clock"
            db.commit()
        result = {"evidence_id": str(ev.id), "sha256": sha, "size": size, "stop_reason": stop_reason or "stream_ended",
                  "recorded_s": rec.duration_s if rec else None, "decodable": ev.processing_status != "invalid"}
        if rec is None or ev.processing_status == "invalid":
            result["warning"] = "recorded file is not decodable video — check the camera stream"
        elif stop_reason is None:
            result["warning"] = (f"camera stream ended after {rec.duration_s or 0:.0f}s of the requested {duration}s; "
                                 "the captured part was kept")
        return result
    except Exception:
        tmp.unlink(missing_ok=True)
        db.rollback()
        cam = db.get(Camera, cam.id)
        cam.recording_active = False
        db.commit()
        raise


def analyse_camera(db: Session, job: Job) -> dict:
    """Run detection/tracking/heuristics on a live stream; store events (no footage) for the case."""
    cam = db.get(Camera, uuid.UUID(job.payload["camera_id"]))
    case_id = uuid.UUID(job.payload["case_id"])
    started = utcnow()
    cam.analysis_active = True
    db.commit()
    params = AnalysisParams.from_dict({**(job.payload.get("params") or {}), "live": True,
                                       "max_duration_s": float(job.payload["duration_s"])})
    progress, cancelled = _progress_fns(db, job)
    detector, _ = models()
    try:
        result = VideoAnalyzer(detector, None).analyze(_camera_source(cam), params, progress, cancelled)
    except Cancelled:
        result = None
    finally:
        cam = db.get(Camera, cam.id)
        cam.analysis_active = False
        db.commit()
    if result is None:
        raise JobCancelled()
    for e in result.events:
        db.add(Event(case_id=case_id, recording_id=None, camera_id=cam.id, event_type=e.event_type,
                     occurred_at=started + timedelta(seconds=e.start_t),
                     detection_method="heuristic" if e.detection_method == "heuristic" else "rule",
                     certainty="suspected" if e.detection_method == "heuristic" else "rule_based",
                     confidence_class=e.confidence_class, track_numbers=e.track_ids,
                     measurements={**e.measurements, "live_session_started": started.isoformat(),
                                   "footage": "not recorded by analysis; start a recording to preserve footage"},
                     description=e.description))
    audit.record(db, "camera.analysis.completed", case_id=case_id, object_type="camera", object_id=cam.id,
                 details={"events": len(result.events), **result.stats})
    db.commit()
    return {"events": len(result.events), **result.stats}


def x3d_analyse(db: Session, job: Job) -> dict:
    """Fight detection (docs/18, 19). Drives the isolated X3D-M process; writes only x3d_runs / x3d_predictions."""
    from app.services import experimental_x3d
    return experimental_x3d.run_job(db, job, lambda frac, msg: jobs_svc.heartbeat(db, job.id, round(frac, 3), msg))


def detection_analysis(db: Session, job: Job) -> dict:
    """AI Detection Analyst (docs/19). Writes only analyst_runs / analyst_findings."""
    from app.services import analyst
    return analyst.run_job(db, job, lambda frac, msg: jobs_svc.heartbeat(db, job.id, round(frac, 3), msg))


def experimental_detector(db: Session, job: Job) -> dict:
    """Experimental detectors (docs/20). Writes only detector_runs / detector_detections, for its own detector."""
    from app.services import detectors
    return detectors.run_job(db, job, lambda frac, msg: jobs_svc.heartbeat(db, job.id, round(frac, 3), msg))


def verify_detection(db: Session, job: Job) -> dict:
    """Second-stage firearm verification by the local vision model (docs/23). Writes only `verifications`."""
    from app.services import verification
    return verification.run_job(db, job, lambda frac, msg: jobs_svc.heartbeat(db, job.id, round(frac, 3), msg))


HANDLERS = {
    "verify_detection": verify_detection,
    "weapon_analyse": experimental_detector,
    "theft_analyse": experimental_detector,
    "detection_analysis": detection_analysis,
    "x3d_analyse": x3d_analyse,
    "analyse_recording": analyse_recording,
    "make_playback": make_playback,
    "extract_clip": extract_clip,
    "record_camera": record_camera,
    "analyse_camera": analyse_camera,
}
