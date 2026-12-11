"""Second-stage visual verification (docs/23).

FIREARM ONLY. After the PAWS firearm detector raises a possible firearm episode, a LOCAL vision model (gemma4:26b)
looks at the actual frames and says whether they visibly support it. The result is attached to the detection; it never
changes the detection, its score, its review state or anything a person decided.

Fight (X3D-M) and item-handling detections are never sent to this check: the evaluation in docs/23 found it rejected a
real fight and could not judge item handling, so those categories were removed (not just switched off). Rows from
before that change stay in the database (verifications are never deleted) but are not shown or used.

Outcomes: corroborated / uncertain / not_supported / insufficient_evidence / verification_failed.
"Corroborated" means only that the frames visibly show what the detector claimed. It is still an unverified model
assessment until an investigator reviews the footage; nothing here can confirm a crime.

Guards against invented content (enforced in code, not left to the prompt):
  * the model sees numbered frames and may only cite frame numbers; every timestamp shown comes from OUR frame list;
    cited frame numbers that were not provided are dropped and recorded as a limitation;
  * the output must match a fixed JSON schema; anything else is retried once, then recorded as verification_failed;
  * "corroborated" without a valid cited frame, or without the key observation (an object resembling a firearm),
    is downgraded to "uncertain";
  * images go only to a local Ollama (same local-host guard as the AI Detection Analyst).

Runs as its own job type ("verify_detection") on its own worker, so it never blocks primary detection. One worker =
one verification at a time; retries, timeouts and a backlog limit are configurable.
"""

from __future__ import annotations

import base64
import concurrent.futures
import json
import re
import time
import urllib.error
import urllib.request
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import DetectorDetection, Job, Recording, SystemSetting, User, Verification, utcnow

SETTING_KEY = "verification"
JOB_TYPE = "verify_detection"
PROMPT_VERSION = "verify-v1"
CATEGORIES = ("firearm",)
OUTCOMES = ("corroborated", "uncertain", "not_supported", "insufficient_evidence")
DEFAULTS = {"enabled": False, "categories": {c: True for c in CATEGORIES}, "model": None, "timeout_s": 600,
            "max_attempts": 2, "max_backlog": 200, "max_concurrent": 1}
DETECTOR_CATEGORY = {"weapon": "firearm"}
CATEGORY_LABEL = {"firearm": "Firearm"}
PERSON, WEAPON = (255, 160, 60), (40, 40, 230)     # BGR outlines: blue person, red flagged object


# ---------------------------------------------------------------- settings
def setting(db: Session) -> dict:
    row = db.get(SystemSetting, SETTING_KEY)
    v = row.value if row else {}
    cats = {c: bool((v.get("categories") or {}).get(c, True)) for c in CATEGORIES}
    return {"enabled": bool(v.get("enabled", DEFAULTS["enabled"])), "categories": cats,
            "model": v.get("model") or get_settings().analyst_vision_model,
            "timeout_s": int(v.get("timeout_s", DEFAULTS["timeout_s"])),
            "max_attempts": int(v.get("max_attempts", DEFAULTS["max_attempts"])),
            "max_backlog": int(v.get("max_backlog", DEFAULTS["max_backlog"])),
            "max_concurrent": int(v.get("max_concurrent", DEFAULTS["max_concurrent"]))}


def validate_setting(value: dict) -> dict:
    allowed = {"enabled", "categories", "model", "timeout_s", "max_attempts", "max_backlog", "max_concurrent"}
    if set(value) - allowed:
        raise ValueError(f"allowed keys: {', '.join(sorted(allowed))}")
    if value.get("enabled"):
        from app import model_licences
        model_licences.require("vision_llm")       # production: refuse to switch on an uncleared model
    if not isinstance(value.get("enabled", False), bool):
        raise ValueError("enabled must be true or false")
    cats = value.get("categories", {})
    if not isinstance(cats, dict) or set(cats) - set(CATEGORIES) or not all(isinstance(x, bool) for x in cats.values()):
        raise ValueError(f"categories maps {', '.join(CATEGORIES)} to true/false")
    model = value.get("model")
    if model is not None and (not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,100}", model)):
        raise ValueError("model must be an Ollama model name such as gemma4:26b")
    for k, lo, hi in (("timeout_s", 30, 3600), ("max_attempts", 1, 5), ("max_backlog", 1, 10000), ("max_concurrent", 1, 8)):
        x = value.get(k, DEFAULTS[k])
        if isinstance(x, bool) or not isinstance(x, int) or not lo <= x <= hi:
            raise ValueError(f"{k} must be a whole number from {lo} to {hi}")
    return {"enabled": bool(value.get("enabled", False)), "categories": {c: bool(cats.get(c, True)) for c in CATEGORIES},
            "model": model, "timeout_s": value.get("timeout_s", DEFAULTS["timeout_s"]),
            "max_attempts": value.get("max_attempts", DEFAULTS["max_attempts"]),
            "max_backlog": value.get("max_backlog", DEFAULTS["max_backlog"]),
            "max_concurrent": value.get("max_concurrent", DEFAULTS["max_concurrent"])}


_avail: dict = {}


def availability(db: Session, model: str | None = None) -> dict:
    """Is the configured model installed in the LOCAL Ollama and able to read images? Cached for 30 s."""
    from app.services import analyst
    model = model or setting(db)["model"]
    url = analyst._ollama_url()
    hit = _avail.get((url, model))
    if hit and time.monotonic() - hit[0] < 30:
        return hit[1]
    info = {"model": model, "endpoint": url, "available": False, "problem": None, "installed_vision_models": []}
    try:
        analyst._local_only(url)
        with urllib.request.urlopen(url + "/api/tags", timeout=3) as r:
            names = [m["name"] for m in json.loads(r.read())["models"]]
        for n in names:
            req = urllib.request.Request(url + "/api/show", data=json.dumps({"model": n}).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                if "vision" in json.loads(r.read()).get("capabilities", []):
                    info["installed_vision_models"].append(n)
        if model not in names:
            info["problem"] = f"model {model} is not installed in the local Ollama"
        elif model not in info["installed_vision_models"]:
            info["problem"] = f"{model} cannot read images"
        else:
            info["available"] = True
    except RuntimeError as e:
        info["problem"] = str(e)
    except Exception as e:  # noqa: BLE001
        info["problem"] = f"local Ollama not reachable ({type(e).__name__})"
    _avail[(url, model)] = (time.monotonic(), info)
    return info


# ---------------------------------------------------------------- targets (what can be verified)
def targets(db: Session, rec: Recording, category: str | None = None) -> list[dict]:
    """Current firearm detections of this recording, with their frozen original output."""
    from app.services import detectors
    out: list[dict] = []
    if category not in (None, *CATEGORIES):
        return out
    for det, cat in DETECTOR_CATEGORY.items():
        if category not in (None, cat) or not detectors.setting(db, det)["enabled"]:
            continue
        run = detectors.latest_run(db, det, rec.id)
        if not run:
            continue
        thr, _ = detectors.run_threshold(db, det, run)
        m = detectors.get(det)
        dets = db.execute(select(DetectorDetection).where(DetectorDetection.run_id == run.id,
                                                          DetectorDetection.detector == det)
                          .order_by(DetectorDetection.number)).scalars().all()
        reviewed = detectors._reviews(db, det, [d.id for d in dets])
        for d in dets:
            if not detectors.shown(d.score, thr) and not reviewed.get(d.id):
                continue           # hidden below the display threshold: not presented, so not verified (same rule)
            out.append({"category": cat, "target_kind": "detection", "target_key": str(d.id), "x3d_run_id": None,
                        "detection_id": d.id, "detector_name": m.MODEL_NAME, "score": d.score,
                        "start": d.media_start, "end": d.media_end,
                        "snapshot": {"title": d.title, "start": d.media_start, "end": d.media_end, "score": d.score,
                                     "kind": d.kind, "track_ids": d.track_ids, "frame_times": d.frame_times,
                                     "boxes": d.boxes, "run_id": str(run.id), "model_version": m.MODEL_VERSION}})
    return out


def reconcile(db: Session, rows: list[Verification]) -> None:
    """A verification whose job ended without finishing it (worker crash, lease expiry, wrong worker) is recorded as
    failed, so it is never shown as waiting forever and can be queued again."""
    for v in rows:
        if v.status not in ("queued", "running") or not v.job_id:
            continue
        job = db.get(Job, v.job_id)
        if job is not None and job.status in ("failed", "cancelled", "succeeded"):
            v.status, v.outcome, v.finished_at = "failed", "verification_failed", utcnow()
            v.message = f"its job ended ({job.status}) without a result: {job.message or ''}"[:1000]


def latest(db: Session, target_key: str) -> Verification | None:
    return db.execute(select(Verification).where(Verification.target_key == target_key)
                      .order_by(Verification.created_at.desc()).limit(1)).scalars().first()


def queue(db: Session, rec: Recording, user_id, category: str | None = None, target_key: str | None = None,
          force: bool = False, auto: bool = False) -> list[Verification]:
    """Queue verifications. Never queues a second active one for the same detection, model and prompt version; without
    `force`, a detection that already has a finished verification with this model and prompt is skipped."""
    from app import audit
    from app.services import jobs
    st = setting(db)
    made = []
    for t in targets(db, rec, category):
        if target_key and t["target_key"] != target_key:
            continue
        if not st["categories"].get(t["category"]):
            continue
        prev = db.execute(select(Verification).where(Verification.target_key == t["target_key"],
                                                     Verification.model == st["model"],
                                                     Verification.prompt_version == PROMPT_VERSION)
                          .order_by(Verification.created_at.desc())).scalars().all()
        reconcile(db, prev)
        if any(p.status in ("queued", "running") for p in prev):
            continue                                              # duplicate-job prevention
        if prev and not force and any(p.status == "completed" for p in prev):
            continue
        if auto:
            backlog = db.execute(select(func.count()).select_from(Verification)
                                 .where(Verification.status.in_(["queued", "running"]))).scalar()
            if backlog >= st["max_backlog"]:
                audit.record(db, "verification.skipped_backlog", case_id=rec.case_id, object_type="recording",
                             object_id=rec.id, details={"target": t["target_key"], "backlog": backlog})
                continue
        v = Verification(case_id=rec.case_id, evidence_id=rec.evidence_id, recording_id=rec.id, category=t["category"],
                         target_kind=t["target_kind"], target_key=t["target_key"], x3d_run_id=t["x3d_run_id"],
                         detection_id=t["detection_id"], detector_name=t["detector_name"], detector_score=t["score"],
                         detector_snapshot=t["snapshot"], model=st["model"], prompt_version=PROMPT_VERSION,
                         config={"timeout_s": st["timeout_s"], "max_attempts": st["max_attempts"]}, status="queued",
                         created_by=user_id)
        try:
            with db.begin_nested():
                db.add(v)
                db.flush()
        except IntegrityError:                                    # a concurrent request queued it first
            continue
        job = jobs.enqueue(db, JOB_TYPE, {"verification_id": str(v.id), "recording_id": str(rec.id)},
                           case_id=rec.case_id, created_by=user_id, max_attempts=st["max_attempts"])
        v.job_id = job.id
        audit.record(db, "verification.queued", case_id=rec.case_id, object_type="verification", object_id=v.id,
                     actor=db.get(User, user_id) if user_id else None,
                     details={"category": t["category"], "target": t["target_key"], "model": st["model"],
                              "automatic": auto, "force": force})
        made.append(v)
    return made


def maybe_queue(db: Session, rec: Recording, category: str, user_id) -> list[Verification]:
    """Automatic follow-up after a detector run. Never raises into the caller's run."""
    st = setting(db)
    if not st["enabled"] or not st["categories"].get(category):
        return []
    return queue(db, rec, user_id, category=category, auto=True)


# ---------------------------------------------------------------- frames (exactly what the model sees)
def _round(t: float) -> float:
    return round(max(0.0, t), 2)


def frames_for(db: Session, v: Verification, rec: Recording) -> list[dict]:
    snap = v.detector_snapshot
    W, H = rec.width or 1920, rec.height or 1080
    out: list[dict] = []
    if v.category != "firearm":
        raise ValueError(f"category {v.category} is not verified (firearm only)")
    boxes = snap.get("boxes") or {}
    for i, t in enumerate(snap.get("frame_times") or []):
        role = ("before", "peak", "after")[min(i, 2)]
        bs = boxes.get(f"{t:.1f}", [])
        outlines = [{"role": b["role"], "box": [b["x1"], b["y1"], b["x2"], b["y2"]]} for b in bs]
        out.append({"t": _round(t), "role": role, "kind": "frame", "crop": None, "outlines": outlines})
        person = next((b for b in bs if b["role"] == "person"), None)
        obj = next((b for b in bs if b["role"] == "weapon"), None)
        if person:
            xs = [person["x1"], person["x2"]] + ([obj["x1"], obj["x2"]] if obj else [])
            ys = [person["y1"], person["y2"]] + ([obj["y1"], obj["y2"]] if obj else [])
            out.append({"t": _round(t), "role": role, "kind": "close-up",
                        "crop": _square(min(xs), min(ys), max(xs), max(ys), W, H, 1.4), "outlines": outlines})
    for n, f in enumerate(out, 1):
        f["n"] = n
    return out


def _square(x1, y1, x2, y2, W, H, grow) -> list[int]:
    side = max(x2 - x1, y2 - y1) * grow
    side = max(side, 96.0)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    a, b = max(0, int(cx - side / 2)), max(0, int(cy - side / 2))
    return [a, b, min(W, int(cx + side / 2)), min(H, int(cy + side / 2))]


def render(path: str, f: dict, cap=None):
    """One frame as the model sees it: the original pixels (outlines drawn on a copy), optionally cropped, then
    resized. Nothing is sharpened, enhanced or generated."""
    import cv2
    own = cap is None
    cap = cap or cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_MSEC, f["t"] * 1000)
    ok, img = cap.read()
    if own:
        cap.release()
    if not ok:
        raise RuntimeError(f"could not read the frame at {f['t']} s")
    for o in f.get("outlines") or []:
        x1, y1, x2, y2 = (int(v) for v in o["box"])
        cv2.rectangle(img, (x1, y1), (x2, y2), WEAPON if o["role"] == "weapon" else PERSON, 3)
    if f.get("crop"):
        x1, y1, x2, y2 = f["crop"]
        img = img[y1:y2, x1:x2]
        side = 448
    else:
        side = 768
    h, w = img.shape[:2]
    scale = side / max(w, h)
    img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))),
                     interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_NEAREST)
    return img


def jpeg(img) -> bytes:
    import cv2
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


# ---------------------------------------------------------------- prompts and schema
YN = {"type": "string", "enum": ["yes", "no", "unclear"]}
OBS_SCHEMA = {
    "firearm": {"type": "object", "required": ["object_visible", "resembles_firearm", "likely_object", "consistent_across_frames", "held_by_person"],
                "properties": {"object_visible": YN, "resembles_firearm": YN, "likely_object": {"type": "string"},
                               "consistent_across_frames": YN, "held_by_person": YN}},
}


def schema(category: str) -> dict:
    return {"type": "object", "required": ["outcome", "explanation", "supporting_frames", "observations", "limitations"],
            "properties": {"outcome": {"type": "string", "enum": list(OUTCOMES)}, "explanation": {"type": "string"},
                           "supporting_frames": {"type": "array", "items": {"type": "integer"}},
                           "observations": OBS_SCHEMA[category],
                           "limitations": {"type": "array", "items": {"type": "string"}}}}


COMMON = ("You are checking CCTV evidence for a police investigator. A detection model flagged {claim}. Your job is to "
          "look at the numbered frames and say whether they VISIBLY support that claim. Rules:\n"
          "- Describe only what is visible in these frames. Do not guess identity, intent, guilt or anything not shown.\n"
          "- Refer to frames ONLY by their numbers (1 to {n}). Do not state clock times or timestamps.\n"
          "- Do not repeat or trust the detector's score; judge the pixels.\n"
          "- outcome: 'corroborated' only if the claim is clearly visible in at least one frame you cite; 'not_supported' "
          "if the frames clearly show something else; 'insufficient_evidence' if the frames are too small, dark, blurred, "
          "occluded or lack the context to judge; 'uncertain' if it could be either.\n"
          "- supporting_frames: the frame numbers your outcome relies on.\n"
          "- limitations: short notes on what limits your judgement (resolution, angle, occlusion, missing context).\n"
          "- Your answer is a model assessment for a human to check, never a confirmation of an offence.\n\n"
          "Frames, in time order:\n{frames}\n\n{task}")
TASK = {
    "firearm": ("CLAIM: the person outlined in blue holds or carries a firearm; the red box marks the object the "
                "detector flagged. Close-ups are crops of the same frame, only enlarged. Decide whether the flagged "
                "object resembles a firearm or is something else (phone, wallet, bag strap, tool, hand, shadow, "
                "clothing), and whether it looks the same across the frames. A small or blurred object is "
                "insufficient evidence, not a firearm."),
}
CLAIM = {"firearm": "a possible firearm"}


def prompt(category: str, frames: list[dict]) -> str:
    lines = []
    for f in frames:
        what = "close-up crop" if f["kind"] == "close-up" else "full frame"
        lines.append(f"Frame {f['n']}: {what}, {f['role']} the flagged activity")
    return COMMON.format(claim=CLAIM[category], n=len(frames), frames="\n".join(lines), task=TASK[category])


# ---------------------------------------------------------------- validation (deterministic)
class InvalidResponse(ValueError):
    pass


_CLOCK = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d+(?:\.\d+)?\s*(?:s|sec|seconds)\b", re.I)


def validate(category: str, raw: str, frames: list[dict]) -> dict:
    try:
        out = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as e:
        raise InvalidResponse(f"not JSON ({e.__class__.__name__})")
    if not isinstance(out, dict) or out.get("outcome") not in OUTCOMES:
        raise InvalidResponse("missing or unknown outcome")
    expl = out.get("explanation")
    if not isinstance(expl, str) or not expl.strip():
        raise InvalidResponse("missing explanation")
    obs = out.get("observations")
    if not isinstance(obs, dict):
        raise InvalidResponse("missing observations")
    lims = [str(x)[:300] for x in (out.get("limitations") or []) if isinstance(x, (str, int, float))][:8]
    n = len(frames)
    cited = out.get("supporting_frames") or []
    good = sorted({int(c) for c in cited if isinstance(c, (int, float)) and not isinstance(c, bool) and 1 <= int(c) <= n})
    bad = [c for c in cited if not (isinstance(c, (int, float)) and not isinstance(c, bool) and 1 <= int(c) <= n)]
    if bad:
        lims.append(f"The model cited frame(s) {bad} that were not provided; they were ignored.")
    outcome = out["outcome"]
    if outcome == "corroborated" and not good:
        outcome = "uncertain"
        lims.append("Downgraded from corroborated: no provided frame was cited.")
    if category not in CATEGORIES:
        raise InvalidResponse(f"category {category} is not verified (firearm only)")
    key = ("resembles_firearm", "yes")
    if outcome == "corroborated" and key and obs.get(key[0]) != key[1]:
        outcome = "uncertain"
        lims.append(f"Downgraded from corroborated: '{key[0]}' was not 'yes'.")
    expl = expl.strip()[:1500]
    if _CLOCK.search(expl):
        lims.append("The explanation mentions a time; only the frame times listed with this verification are reliable.")
    return {"outcome": outcome, "explanation": expl, "supporting_frames": good,
            "supporting_times": [frames[i - 1]["t"] for i in good], "observations": obs, "limitations": lims,
            "model_outcome": out["outcome"]}


# ---------------------------------------------------------------- the job
class Unavailable(RuntimeError):
    pass


def _ask(model: str, text: str, images: list[str], category: str, timeout: float) -> tuple[str, dict]:
    from app.services import analyst
    url = analyst._ollama_url()
    analyst._local_only(url)                                     # images never leave this server
    body = {"model": model, "stream": False, "format": schema(category), "think": False, "keep_alive": "10m",
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "user", "content": text, "images": images}]}
    req = urllib.request.Request(url + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        raise Unavailable(f"local Ollama request failed ({type(e).__name__}: {e})"[:400]) from e
    return (data.get("message") or {}).get("content", ""), {k: data.get(k) for k in ("prompt_eval_count", "eval_count",
                                                                                       "total_duration")}


def run_job(db: Session, job: Job, heartbeat) -> dict:
    from app import audit, storage
    v = db.get(Verification, uuid.UUID(job.payload["verification_id"]))
    if v is None:
        raise ValueError("verification not found")
    if v.status not in ("queued", "running"):
        return {"status": v.status}
    st = setting(db)
    if not st["enabled"] or v.category not in CATEGORIES:
        v.status, v.outcome, v.finished_at = "cancelled", None, utcnow()
        v.message = ("verification was switched off before it ran" if st["enabled"] or v.category in CATEGORIES
                     else f"{v.category} is no longer verified (firearm only)")
        db.commit()
        return {"status": "cancelled"}
    from app import model_licences
    if lic := model_licences.problem("vision_llm"):
        v.status, v.outcome, v.finished_at, v.message = "cancelled", None, utcnow(), lic[:2000]
        db.commit()
        return {"status": "cancelled"}
    v.status, v.started_at, v.attempts = "running", utcnow(), (v.attempts or 0) + 1
    db.commit()
    final_attempt = job.attempts >= job.max_attempts
    try:
        rec = db.get(Recording, v.recording_id)
        av = availability(db, v.model)
        if not av["available"]:
            raise Unavailable(av["problem"] or "vision model not available")
        frames = frames_for(db, v, rec)
        if not frames:
            return _finish(db, v, "completed", {"outcome": "insufficient_evidence", "explanation":
                           "No frames could be selected for this detection (the person track is missing).",
                           "supporting_frames": [], "observations": {}, "limitations": ["no frames"]}, None, None)
        path = str(storage.path_for(rec.evidence.storage_key))
        import cv2
        cap = cv2.VideoCapture(path)
        try:
            images = [base64.b64encode(jpeg(render(path, f, cap))).decode() for f in frames]
        finally:
            cap.release()
        v.frames = frames
        db.commit()
        text = prompt(v.category, frames)
        t0 = time.monotonic()
        raw, usage, result = "", {}, None
        for attempt in range(2):                         # one in-job retry for a malformed answer
            with concurrent.futures.ThreadPoolExecutor(1) as ex:   # keep the job lease alive while the model works
                fut = ex.submit(_ask, v.model, text if attempt == 0 else text + "\n\nReturn ONLY the JSON object.",
                                images, v.category, float(st["timeout_s"]))
                while True:
                    try:
                        raw, usage = fut.result(timeout=30)
                        break
                    except concurrent.futures.TimeoutError:
                        heartbeat(0.5, f"waiting for {v.model}")
            try:
                result = validate(v.category, raw, frames)
                break
            except InvalidResponse as e:
                if attempt == 1:
                    v.raw_response = (raw or "")[:8000]
                    return _finish(db, v, "failed", None, f"invalid model response twice: {e}", time.monotonic() - t0)
        v.raw_response = (raw or "")[:8000]
        result["usage"] = usage
        out = _finish(db, v, "completed", result, None, time.monotonic() - t0)
        audit.record(db, "verification.completed", case_id=v.case_id, object_type="verification", object_id=v.id,
                     details={"category": v.category, "outcome": v.outcome, "model": v.model,
                              "latency_s": v.latency_s})
        db.commit()
        return out
    except Unavailable as e:
        db.rollback()
        v = db.get(Verification, v.id)
        if final_attempt:
            _finish(db, v, "failed", None, str(e), None)
            raise
        v.status, v.message = "queued", f"attempt {v.attempts} failed, will retry: {e}"[:1000]
        db.commit()
        raise
    except Exception as e:  # noqa: BLE001 - any other failure is recorded, never silently dropped
        db.rollback()
        v = db.get(Verification, v.id)
        if v.status in ("queued", "running"):
            _finish(db, v, "failed", None, f"{type(e).__name__}: {e}"[:1000], None)
        raise


def _finish(db: Session, v: Verification, status: str, result: dict | None, message: str | None, latency) -> dict:
    from app import audit
    v.status, v.finished_at, v.message = status, utcnow(), message
    v.latency_s = round(latency, 1) if latency is not None else None
    if result:
        v.outcome = result["outcome"]
        v.explanation = result["explanation"]
        v.supporting_frames = result["supporting_frames"]
        v.observations = {**(result.get("observations") or {}), "_model_outcome": result.get("model_outcome"),
                          "_usage": result.get("usage")}
        v.limitations = result.get("limitations") or []
    else:
        v.outcome = "verification_failed"
        if status == "failed":
            audit.record(db, "verification.failed", case_id=v.case_id, object_type="verification", object_id=v.id,
                         details={"category": v.category, "model": v.model, "message": message})
    db.commit()
    return {"status": status, "outcome": v.outcome}


# ---------------------------------------------------------------- read side
WORDS = {"corroborated": "Corroborated by visual check", "uncertain": "Uncertain", "not_supported": "Not supported",
         "insufficient_evidence": "Insufficient evidence", "verification_failed": "Verification failed",
         "queued": "Verification queued", "running": "Verification running", "cancelled": "Verification cancelled",
         None: "Not verified"}


def out(v: Verification | None, history: int = 0) -> dict | None:
    if v is None:
        return None
    state = v.outcome if v.status in ("completed", "failed") else v.status
    frames = v.frames or []
    return {"id": str(v.id), "category": v.category, "category_label": CATEGORY_LABEL.get(v.category, v.category),
            "detector_name": v.detector_name, "detector_score": v.detector_score, "model": v.model,
            "prompt_version": v.prompt_version, "status": v.status, "outcome": v.outcome, "state": state,
            "state_label": WORDS.get(state, state), "explanation": v.explanation,
            "frames": [{"n": f["n"], "t": f["t"], "role": f["role"], "kind": f["kind"],
                        "supporting": f["n"] in (v.supporting_frames or [])} for f in frames],
            "supporting_frames": v.supporting_frames or [],
            "supporting_times": [f["t"] for f in frames if f["n"] in (v.supporting_frames or [])],
            "observations": {k: x for k, x in (v.observations or {}).items() if not k.startswith("_")},
            "limitations": v.limitations or [], "message": v.message, "latency_s": v.latency_s, "attempts": v.attempts,
            "created_at": v.created_at.isoformat(), "finished_at": v.finished_at.isoformat() if v.finished_at else None,
            "earlier_attempts": history,
            "note": "An automated visual check by a local model. It is not confirmation: only an investigator's review is."}


def for_recording(db: Session, rec_id) -> dict:
    """Latest verification per detection of this recording, with how many earlier ones exist."""
    rows = db.execute(select(Verification).where(Verification.recording_id == rec_id,
                                                 Verification.category.in_(CATEGORIES))
                      .order_by(Verification.created_at)).scalars().all()
    if any(r.status in ("queued", "running") for r in rows):
        reconcile(db, rows)
        db.commit()
    by: dict = {}
    for r in rows:
        by.setdefault(r.target_key, []).append(r)
    return {k: out(vs[-1], len(vs) - 1) for k, vs in by.items()}
