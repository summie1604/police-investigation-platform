"""One investigation view of a recording across every detection capability the platform actually has (docs/21).

Read-only over stored results: it never runs a model, never changes a threshold and never invents a finding. Each
capability keeps its own model, configuration, threshold and prediction records; this module only reports, for each
one, whether it checked the footage and what it found, using one status vocabulary:

  found / none            the capability processed this footage and did / did not produce a result
  queued / running        work in progress
  waiting                 needs detection and tracking first, which has not finished
  not_run                 enabled and available, but has not processed this footage
  not_requested           the rule was not selected for the analysis that ran
  not_configured          the rule needs set-up (lines, an occupancy limit) that this analysis did not have
  not_enabled             switched off by an administrator: it did NOT check the footage
  unavailable             switched on but cannot run on this server (weights, runtime)
  failed                  the last attempt failed; the reason is shown
  not_implemented         the platform has no detector for this category

"none" never means nothing happened: only that this one capability produced no qualifying result.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AnalystRun, Event, Job, Recording, Track, X3dRun
from app.services import detectors, fight
from app.services import experimental_x3d as x3d
from app.services.analysis import EVENT_LABELS

VEHICLES = ("car", "truck", "bus", "motorcycle", "bicycle")
ITEMS = ("backpack", "handbag", "suitcase", "umbrella", "cell phone")
RULES = {  # rule-based events of the detection-and-tracking analysis (altercation deliberately excluded: see below)
    "running": ("Running", "Rule on tracked people: speed and sudden acceleration."),
    "fall": ("Falls", "Rule on tracked people: box shape changing from upright to lying."),
    "loitering": ("Loitering", "Rule: a person stays in view longer than the dwell limit."),
    "line_crossing": ("Line crossing", "Rule: a person crosses a line drawn on the camera view."),
    "occupancy": ("Occupancy limit", "Rule: more people in an area than the set limit."),
}
NOT_IMPLEMENTED = [
    ("Knives and other non-firearm weapons", "No detector. The firearm detector (experimental) covers guns only."),
    ("Intrusion into restricted areas", "No area-based intrusion detector. Line crossing covers drawn lines only."),
    ("Theft or shoplifting as such", "No detector recognises theft. The experimental item-handling check only "
                                     "points at people handling things at one spot."),
    ("Abandoned or left objects", "No detector."),
    ("Vandalism, arson or damage", "No detector."),
    ("Licence-plate reading", "No detector."),
    ("Face recognition or identity", "Not provided by design: tracks and appearance matches are not identities."),
]
CATEGORY = {"weapon": "Firearm detection",
            "theft": "Item handling (theft check)"}
WORDS = {"found": "Found results", "none": "Checked: nothing qualifying", "queued": "Waiting to start",
         "running": "Running", "waiting": "Waiting for detection and tracking", "not_run": "Not run on this footage",
         "not_requested": "Not selected for this analysis", "not_configured": "Not configured for this analysis",
         "not_enabled": "Switched off: did not check this footage", "unavailable": "Unavailable on this server",
         "failed": "Failed", "not_implemented": "Not available in this platform"}
CHECKED = {"found", "none"}
PENDING = {"queued", "running", "waiting"}


def _row(key: str, category: str, method: str, status: str, finding: str, **kw) -> dict:
    return {"key": key, "category": category, "method": method, "status": status, "status_label": WORDS[status],
            "finding": finding, "checked": status in CHECKED, "count": kw.pop("count", None),
            "experimental": kw.pop("experimental", False), "message": kw.pop("message", None),
            "tab": kw.pop("tab", None), **kw}


def _analysis_state(db: Session, rec: Recording) -> tuple[str, str | None, Job | None]:
    """Detection-and-tracking analysis (YOLOv8 + ByteTrack + appearance): status of the latest attempt."""
    jobs = [j for j in db.execute(select(Job).where(Job.job_type == "analyse_recording", Job.case_id == rec.case_id)
                                  .order_by(Job.created_at.desc())).scalars()
            if str(j.payload.get("recording_id")) == str(rec.id)]
    last = jobs[0] if jobs else None
    ps = rec.evidence.processing_status
    if last and last.status in ("queued", "running"):
        return last.status, None, last
    if ps == "invalid":
        return "failed", rec.evidence.status_message or "the file is not decodable video", last
    if ps == "failed" or (last and last.status == "failed" and not rec.analysed_at):
        return "failed", rec.evidence.status_message or (last.message if last else None), last
    if rec.analysed_at:
        return "done", None, last
    return "not_run", None, last


def _x3d_row(db: Session, rec: Recording, ana: str) -> tuple[dict, list[dict]]:
    s, av = x3d.setting(db), x3d.availability()
    run = fight.latest_run(db, rec.id)
    act = x3d.active_run(db, rec.id)
    last = db.execute(select(X3dRun).where(X3dRun.recording_id == rec.id).order_by(X3dRun.created_at.desc())
                      .limit(1)).scalars().first()
    all_incs = fight.incidents(db, run) if run else []
    # docs/25 phase 1: with a corroboration rule chosen, incidents that fail it are not listed here (an investigator's
    # decision always keeps an incident listed); they stay in the Fight tab with the measurements that decided it.
    incs = [i for i in all_incs if i["corroboration"]["passed"] or i["review"]]
    not_corroborated = len(all_incs) - len(incs)
    common = dict(method="X3D-M video model: centre crop of each frame, 4 s windows", tab="fight",
                  threshold=x3d.CONFIG["review_threshold"], model=x3d.MODEL_NAME)
    if act:
        st, fd = act.status, "Fight detection is analysing the footage."
    elif last and last.status == "failed" and (not run or last.created_at > run.created_at):
        st, fd = "failed", "The last fight-detection attempt failed."
        common["message"] = last.message
    elif run:
        st = "found" if incs else "none"
        fd = (f"{len(incs)} potential fight incident{'s' if len(incs) != 1 else ''} (score "
              f"{x3d.CONFIG['review_threshold']} or more)" if incs else
              f"No stretch scored {x3d.CONFIG['review_threshold']} or more. This covers fights only." if not all_incs else
              "No corroborated fight incident.")
        if not_corroborated:
            fd += (f" {not_corroborated} brief or single-person burst{'s' if not_corroborated != 1 else ''} not listed "
                   "(see the Fight tab).")
    elif not s["enabled"]:
        st, fd = "not_enabled", "Fight detection is switched off."
    elif not av["available"]:
        st, fd = "unavailable", "; ".join(av.get("problems") or []) or "not available"
    else:
        st, fd = "not_run", "Fight detection has not run on this footage."
    items = []
    if run and st not in PENDING:
        for i in incs:
            items.append({"source": "fight", "source_label": "Fight detection (X3D-M)", "kind": "fight",
                          "id": i["key"], "number": i["number"], "start": i["start"], "end": i["end"],
                          "title": i["indication"]["label"], "score": i["peak"], "score_label": "peak X3D-M score",
                          "state": i["state"], "tracks": [], "tab": "fight", "experimental": False,
                          "_model": {"name": run.model_name, "version": run.model_version, "config_hash": run.config_hash,
                                     "weights_sha256": run.weights_sha256, "threshold": x3d.CONFIG["review_threshold"]},
                          "_observations": [
                              {"type": "model_prediction", "text": f"{i['positive_windows']} of {len(i['windows'])} four-second "
                               f"windows scored {x3d.CONFIG['review_threshold']} or more; highest {i['peak']:.2f}",
                               "value": i["peak"]}] + [{"type": "measured", "text": t} for t in i["corroboration"]["observations"]]})
    return _row("fight", "Fight detection", status=st, finding=fd, count=len(incs) if run else None, **common), items


def _detector_rows(db: Session, rec: Recording, ana: str) -> tuple[list[dict], list[dict]]:
    rows, items = [], []
    for det, m in detectors.REGISTRY.items():
        on = detectors.setting(db, det)["enabled"]
        av = m.availability()
        run, act, last = (detectors.latest_run(db, det, rec.id), detectors.active_run(db, det, rec.id),
                          detectors.last_run(db, det, rec.id))
        msg = None
        ov = detectors.overview(db, det, rec) if (on and run) else None
        n = len(ov["detections"]) if ov else None
        if not on:
            st, fd = "not_enabled", "Switched off by an administrator, so it did not check this footage."
        elif act:
            st, fd = act.status, "Analysing the footage."
        elif last and last.status == "failed" and (not run or last.created_at > run.created_at):
            st, fd, msg = "failed", "The last attempt failed.", last.message
        elif run:
            st = "found" if n else "none"
            fd = f"{n} episode{'s' if n != 1 else ''} to review" if n else "No qualifying episode."
            if ov["hidden_below_threshold"]:
                fd += (f" ({ov['hidden_below_threshold']} lower-scoring episode"
                       f"{'s' if ov['hidden_below_threshold'] != 1 else ''} below the {ov['display_threshold']:g} "
                       "display threshold not shown)")
        elif not av["available"]:
            st, fd = "unavailable", "; ".join(av.get("problems") or []) or "not available"
        elif ana != "done":
            st, fd = ("failed", "Cannot run: detection and tracking failed.") if ana == "failed" else \
                ("waiting", "Runs after detection and tracking finish.")
        else:
            st, fd = "not_run", "Has not run on this footage."
        rows.append(_row(det, CATEGORY.get(det, m.TITLE), m.SUMMARY.split(". ")[0] + ".", st, fd,
                         count=n, experimental=True, message=msg, tab="experimental", model=m.MODEL_NAME,
                         threshold=ov["display_threshold"] if ov else detectors.min_score(db, det)))
        if ov and st in CHECKED:
            for d in ov["detections"]:
                items.append({"source": det, "source_label": m.TITLE, "kind": d["kind"], "id": d["id"],
                              "number": d["number"], "start": d["start"], "end": d["end"], "title": d["title"],
                              "score": d["score"], "score_label": "detector score" if det == "weapon" else "signs met",
                              "state": d["state"],
                              "tracks": [t.get("track_number") for t in (d["track_ids"] or []) if isinstance(t, dict)],
                              "frame_t": (d["frame_times"] or [None])[len(d["frame_times"] or [None]) // 2],
                              "tab": "experimental", "experimental": True,
                              "_model": {"name": (ov["run"] or {}).get("model_name") or m.MODEL_NAME,
                                         "version": (ov["run"] or {}).get("model_version"),
                                         "config_hash": (ov["run"] or {}).get("config_hash"),
                                         "threshold": ov["display_threshold"]},
                              "_observations": [{"type": "measured" if c.get("evidence_status") == "measured" else "not_measured",
                                                 "text": c.get("text"), "met": c.get("met")}
                                                for c in (d["cues"] or []) if isinstance(c, dict)]})
    return rows, items


def overview(db: Session, rec: Recording) -> dict:
    ana, ana_msg, job = _analysis_state(db, rec)
    params = rec.analysis_params or {}
    asked = set(params.get("events") or [])
    rows: list[dict] = []
    items: list[dict] = []

    # ---- detection and tracking
    counts = dict(db.execute(select(Track.class_name, func.count()).where(Track.recording_id == rec.id)
                             .group_by(Track.class_name)).all())
    people, vehicles = counts.get("person", 0), sum(counts.get(c, 0) for c in VEHICLES)
    items_n = sum(counts.get(c, 0) for c in ITEMS)
    base_state = {"done": None, "queued": "queued", "running": "running", "failed": "failed", "not_run": "not_run"}[ana]
    det_info = (rec.model_info or {}).get("detector") or {}
    method = f"{det_info.get('model') or 'YOLOv8'} object detector (COCO classes)"
    if base_state:
        fd = {"queued": "Waiting to start.", "running": "Analysing the footage.", "failed": "Detection and tracking failed.",
              "not_run": "Detection and tracking have not run on this footage."}[base_state]
        for key, cat in (("people", "Person detection"), ("vehicles", "Vehicle detection"),
                         ("tracking", "Tracking and re-identification")):
            rows.append(_row(key, cat, method if key != "tracking" else "ByteTrack tracker + appearance features",
                             base_state, fd, message=ana_msg, tab="other"))
    else:
        rows.append(_row("people", "Person detection", method, "found" if people else "none",
                         f"{people} person track{'s' if people != 1 else ''}" if people else "No people detected.",
                         count=people, tab="other"))
        rows.append(_row("vehicles", "Vehicle detection", method, "found" if vehicles else "none",
                         f"{vehicles} vehicle track{'s' if vehicles != 1 else ''}"
                         + (f"; {items_n} bag/phone/umbrella track{'s' if items_n != 1 else ''}" if items_n else "")
                         if vehicles else "No vehicles detected.", count=vehicles, tab="other"))
        tracks = sum(counts.values())
        app = (rec.model_info or {}).get("appearance") or {}
        rows.append(_row("tracking", "Tracking and re-identification",
                         f"ByteTrack tracker + {app.get('backend') or 'appearance'} features",
                         "found" if tracks else "none",
                         f"{tracks} track{'s' if tracks != 1 else ''}; appearance features stored for person search "
                         "(similarity only, never identity)" if tracks else "Nothing tracked.", count=tracks, tab="other"))

    # ---- rule-based events
    ev_rows = db.execute(select(Event).where(Event.recording_id == rec.id)).scalars().all()
    for et, (cat, how) in RULES.items():
        evs = [e for e in ev_rows if e.event_type == et]
        if base_state:
            st, fd = base_state if base_state != "not_run" else "not_run", rows[0]["finding"]
        elif et not in asked:
            st, fd = "not_requested", "This rule was not selected when the footage was analysed."
        elif et == "line_crossing" and not params.get("lines"):
            st, fd = "not_configured", "No line was drawn for this analysis."
        elif et == "occupancy" and not params.get("occupancy_max"):
            st, fd = "not_configured", "No occupancy limit was set for this analysis."
        else:
            st = "found" if evs else "none"
            fd = f"{len(evs)} event{'s' if len(evs) != 1 else ''}" if evs else "No qualifying event."
            if et == "loitering":
                fd += f" (dwell limit {params.get('loitering_seconds', 60):g} s)"
        rows.append(_row(et, cat, how, st, fd, count=len(evs) if st in CHECKED else None, tab="other",
                         message=ana_msg if st == "failed" else None))
        if st in CHECKED:
            for e in evs:
                items.append({"source": et, "source_label": cat + " (rule)", "kind": et, "id": str(e.id), "number": None,
                              "start": e.media_start, "end": e.media_end, "title": EVENT_LABELS.get(et, et),
                              "score": e.confidence, "score_label": "rule confidence" if e.confidence is not None else None,
                              "state": e.review_status, "tracks": e.track_numbers or [], "tab": "other",
                              "experimental": False, "description": e.description,
                              "_model": {"name": f"rule: {et}", "version": e.detection_method, "config_hash": None,
                                         "threshold": None},
                              "_observations": [{"type": "measured", "text": f"{k.replace('_', ' ')}: {v}"}
                                                for k, v in (e.measurements or {}).items() if not isinstance(v, (dict, list))]})

    # ---- fight detection and the experimental detectors
    frow, fitems = _x3d_row(db, rec, ana)
    rows.insert(0, frow)
    items += fitems
    drows, ditems = _detector_rows(db, rec, ana)
    rows += drows
    items += ditems

    items = [i for i in items if i["start"] is not None]
    items.sort(key=lambda i: (i["start"], i["source"]))
    from app.services import verification
    vmap = verification.for_recording(db, rec.id)
    for i in items:                       # second-stage visual check, attached; never changes the result itself
        i["verification"] = vmap.get(i["id"]) if i["source"] == "weapon" else None     # firearm only (docs/23)
    vst = verification.setting(db)
    vcounts: dict = {}
    for i in items:
        if i["source"] == "weapon":
            k = i["verification"]["state"] if i["verification"] else "not_verified"
            vcounts[k] = vcounts.get(k, 0) + 1
    vinfo = {"enabled": vst["enabled"], "model": vst["model"], "categories": vst["categories"], "counts": vcounts,
             "pending": vcounts.get("queued", 0) + vcounts.get("running", 0)}
    moments = correlate(items)
    ar = db.execute(select(AnalystRun).where(AnalystRun.recording_id == rec.id)
                    .order_by(AnalystRun.created_at.desc()).limit(1)).scalars().first()
    checked = [r for r in rows if r["checked"]]
    pending = [r for r in rows if r["status"] in PENDING]
    failed = [r for r in rows if r["status"] == "failed"]
    if pending:
        status = "in_progress"
    elif not checked:
        status = "not_started"
    elif failed:
        status = "completed_with_failures"
    else:
        status = "completed"
    confirmed = sum(1 for i in items if i["state"] in ("confirmed", "confirmed_fight"))
    attach_trail(db, rec, items)
    return {
        "recording_id": str(rec.id), "evidence_id": str(rec.evidence_id), "duration_s": rec.duration_s,
        "status": status, "analysis": {"status": ana, "message": ana_msg, "job_id": str(job.id) if job else None,
                                       "progress": job.progress if job and job.status == "running" else None,
                                       "progress_message": job.message if job and job.status == "running" else None},
        "capabilities": rows,
        "not_implemented": [{"category": c, "note": n, "status": "not_implemented", "status_label": WORDS["not_implemented"]}
                            for c, n in NOT_IMPLEMENTED],
        "excluded": [{"category": "Rule-based altercation heuristic",
                      "note": "Not used for fights: X3D-M is the platform's only fight detector."}],
        "timeline": items, "moments": moments,
        "counts": {"capabilities": len(rows), "checked": len(checked), "with_results": sum(r["status"] == "found" for r in rows),
                   "pending": len(pending), "failed": len(failed),
                   "not_enabled": sum(r["status"] == "not_enabled" for r in rows),
                   "unavailable": sum(r["status"] == "unavailable" for r in rows),
                   "results": len(items), "confirmed_by_investigator": confirmed,
                   "awaiting_review": sum(1 for i in items if i["state"] in ("potential", "pending", "under_review"))},
        "fight_analyst": {"status": ar.status, "finished_at": ar.finished_at} if ar else None,
        "verification": vinfo,
        "summary": summary(rows, items, moments, status, confirmed, vinfo),
    }


REVIEW_WORDS = {"potential": "Not reviewed", "pending": "Not reviewed", "under_review": "Under review",
                "confirmed": "Confirmed by an investigator", "confirmed_fight": "Confirmed by an investigator",
                "rejected": "Rejected by an investigator", "uncertain": "Reviewed: uncertain",
                "insufficient_footage": "Reviewed: insufficient footage"}


def attach_trail(db: Session, rec: Recording, items: list[dict]) -> None:
    """docs/25 phase 4: every listed result carries its evidence trail - the original video (with its SHA-256), the
    camera, the time, the tracked people, the model and configuration, the confidence, the supporting observations
    (each tagged measured / model prediction) and the review state. Display only: nothing is inferred or changed."""
    ev = rec.evidence
    video = {"evidence_id": str(ev.id), "evidence_number": ev.evidence_number, "original_filename": ev.original_filename,
             "sha256": ev.sha256, "recording_id": str(rec.id)}
    camera = {"id": str(rec.camera_id) if rec.camera_id else None, "label": rec.camera_label}
    people = db.execute(select(Track.track_number, Track.first_media_t, Track.last_media_t)
                        .where(Track.recording_id == rec.id, Track.class_name == "person")).all()
    for i in items:
        model = i.pop("_model", None)
        obs = i.pop("_observations", [])
        if i["tracks"]:
            ppl, basis = list(i["tracks"]), "tracked person in this detection"
        elif i["start"] is not None and i["end"] is not None:
            ppl = sorted(n for n, a, b in people if a <= i["end"] and b >= i["start"])
            basis = "people tracked in view during this time (not identified as participants)"
        else:
            ppl, basis = [], None
        i["trail"] = {
            "video": video, "camera": camera, "start": i["start"], "end": i["end"],
            "people": ppl, "people_basis": basis if ppl else None,
            "model": model, "confidence": {"value": i.get("score"), "scale": i.get("score_label")},
            "observations": obs,
            "review": {"state": i["state"], "label": REVIEW_WORDS.get(i["state"], i["state"])},
            "classification": "indication for review, not a finding of fact",
        }


def correlate(items: list[dict], gap: float = 3.0) -> list[dict]:
    """Stretches where results from two or more different capabilities overlap in time (within `gap` seconds).

    Overlap in time is all this establishes: it does not mean the results describe the same act or person."""
    out, cur = [], None
    for i in sorted(items, key=lambda x: x["start"]):
        end = i["end"] if i["end"] is not None else i["start"]
        if cur and i["start"] <= cur["end"] + gap:
            cur["end"] = max(cur["end"], end)
            cur["items"].append(i)
        else:
            cur = {"start": i["start"], "end": end, "items": [i]}
            out.append(cur)
    moments = []
    for c in out:
        sources = sorted({i["source"] for i in c["items"]})
        if len(sources) < 2:
            continue
        tracks = sorted({t for i in c["items"] for t in (i.get("tracks") or []) if t is not None})
        by_track: dict = {}
        for i in c["items"]:
            for t in i.get("tracks") or []:
                by_track.setdefault(t, set()).add(i["source"])
        shared = sorted(t for t, srcs in by_track.items() if len(srcs) >= 2)   # same track number, different capabilities
        moments.append({"start": c["start"], "end": c["end"], "sources": sources,
                        "source_labels": sorted({i["source_label"] for i in c["items"]}),
                        "item_ids": [i["id"] for i in c["items"]], "tracks": tracks, "shared_tracks": shared})
    return moments


def _clock(t: float | None) -> str:
    if t is None:
        return "?"
    t = int(round(t))
    return f"{t // 60}:{t % 60:02d}"


def summary(rows: list[dict], items: list[dict], moments: list[dict], status: str, confirmed: int,
            vinfo: dict | None = None) -> dict:
    """Plain-language, deterministic summary built only from the rows and results above (no language model)."""
    lines = []
    checked = [r for r in rows if r["checked"]]
    found = [r for r in rows if r["status"] == "found" and r["key"] not in ("people", "vehicles", "tracking")]
    if status == "not_started":
        lines.append("No detector has processed this footage yet.")
    else:
        lines.append(f"{len(checked)} of {len(rows)} capabilities checked this footage.")
    for r in found:
        lines.append(f"{r['category']}{', experimental' if r['experimental'] else ''}: {r['finding']}.")
    for m in moments[:5]:
        nums = ", #".join(map(str, m["shared_tracks"]))
        who = f"; track #{nums} appears in results from more than one capability" if nums else ""
        lines.append(f"{_clock(m['start'])}–{_clock(m['end'])}: {len(m['sources'])} capabilities produced results at "
                     f"the same time ({', '.join(m['source_labels'])}){who}. Review this stretch first.")
    if len(moments) > 5:
        lines.append(f"{len(moments) - 5} more stretches where results overlap.")
    off = [r["category"] for r in rows if r["status"] in ("not_enabled", "unavailable", "not_requested", "not_configured")]
    if off:
        lines.append("Did not check this footage: " + ", ".join(off) + ".")
    bad = [r["category"] for r in rows if r["status"] == "failed"]
    if bad:
        lines.append("Failed: " + ", ".join(bad) + ". See each row for the reason.")
    vc = (vinfo or {}).get("counts") or {}
    if vinfo and vinfo["enabled"] and sum(vc.values()):
        words = {"corroborated": "corroborated", "uncertain": "uncertain", "not_supported": "not supported",
                 "insufficient_evidence": "insufficient evidence", "verification_failed": "failed",
                 "queued": "waiting", "running": "running", "not_verified": "not verified", "cancelled": "cancelled"}
        lines.append(f"Independent visual check ({vinfo['model']}): " + ", ".join(
            f"{n} {words.get(k, k)}" for k, n in sorted(vc.items(), key=lambda kv: -kv[1])) + ".")
    caveats = ["Every result is a model prediction or rule output, not verified evidence. "
               f"{confirmed} result{'s' if confirmed != 1 else ''} confirmed by an investigator so far.",
               "A capability that found nothing does not show that nothing happened: watch the footage.",
               "Track numbers are valid within this recording only; they are not identities.",
               "The visual check is a second model's assessment of the frames: 'corroborated' is not confirmation, "
               "and 'not supported' does not delete anything. Only an investigator's review decides."]
    return {"lines": lines, "caveats": caveats, "results": len(items), "generated_from": "stored detector results"}


AUTO_KEY = "auto_investigate"


def auto_setting(db: Session) -> dict:
    """Start the full investigation automatically when video is uploaded (default on)."""
    from app.models import SystemSetting
    row = db.get(SystemSetting, AUTO_KEY)
    return {"enabled": bool((row.value if row else {}).get("enabled", True))}


def start(db: Session, rec: Recording, user) -> dict:
    """Start every enabled capability that has not processed this footage. Fight detection does not need tracks, so
    it starts at once (it is independent of detection and tracking); the experimental detectors need tracks and
    follow detection-and-tracking automatically. Nothing already completed is re-run."""
    from app.services import jobs
    queued = []
    ana, _, _ = _analysis_state(db, rec)
    if ana in ("not_run", "failed") and rec.evidence.processing_status != "invalid":
        from app.schemas import AnalyseIn
        params = AnalyseIn().model_dump()
        try:
            job = jobs.enqueue(db, "analyse_recording", {"recording_id": str(rec.id), "params": params},
                               case_id=rec.case_id, created_by=user.id,
                               dedupe=jobs.dedupe_key("analyse_recording", rec.id))
            rec.evidence.processing_status = "queued"
            queued.append({"capability": "detection_and_tracking", "job_id": str(job.id)})
        except jobs.DuplicateJob:
            pass                                              # already queued or running: nothing to start
    try:          # a concurrent request may have queued it a moment ago: then there is nothing to start
        if rec.evidence.processing_status != "invalid" and x3d.maybe_queue(db, rec, user.id):
            queued.append({"capability": "fight"})
    except jobs.DuplicateJob:
        pass
    if ana == "done":
        try:
            for r in detectors.maybe_queue(db, rec, user.id):
                queued.append({"capability": r.detector})
        except jobs.DuplicateJob:
            pass
    return {"queued": queued}


def recording_ids_for_case(db: Session, case_id: uuid.UUID) -> list[uuid.UUID]:
    return [r for (r,) in db.execute(select(Recording.id).where(Recording.case_id == case_id))]
