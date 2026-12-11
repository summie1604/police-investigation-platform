"""Investigation report content (versioned JSON snapshot) and PDF rendering.

Each version is an immutable snapshot of the case data at generation time. Machine-generated
content is labelled `"author": "system"`/`"ai"`; investigator-authored text is labelled
`"author": "investigator"` with the user's name — the PDF keeps the two visually distinct.
"""

from __future__ import annotations

import io
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_engine.appearance import AppearanceEmbedder
from app.assistant import engine
from app.config import get_settings
from app.assistant.records import local
from app.models import (Case, CaseMember, CaseNote, EvidenceItem, Event, ReidCandidate, Report, ReportVersion, Track,
                        User, utcnow)
from app.services.analysis import EVENT_LABELS
from app.services.timeline import recordings_for_case, source_label
from app.services.timeutil import time_info

LIMITATIONS = [
    "Object detection uses YOLOv8 trained on the COCO dataset. It detects object classes (person, vehicle types, bags…) "
    "and can miss people in crowds, darkness, occlusion or at distance. Reference measurement: precision 0.97 / recall "
    "0.89 on 30 annotated frames, recall 0.77 in a crowded scene.",
    "Tracking (ByteTrack) assigns IDs within a single recording only. IDs can switch when people cross or are occluded. "
    "Track IDs are never identities.",
    "Events labelled 'possible'/'suspected' come from rule-based heuristics, not trained behaviour models. The running "
    "heuristic scored 0% precision/recall in the reference evaluation (n=6). Absence of a flagged event does not mean the "
    "event did not occur.",
    "Person similarity uses ImageNet ResNet50 appearance features, not a trained re-identification or facial recognition "
    "model. Similarity scores are ranking aids; only investigator decisions are recorded as matches.",
    "Wall-clock times derive from each recording's reported start time and any approved clock corrections. Camera clocks "
    "are not assumed to be synchronised.",
    "Fight detection uses the X3D-M video model only (centre crop, 4-second windows). Its scores show how strongly the "
    "model reacted; they are not probabilities or proof, and it covers fights only.",
    "Experimental detectors (vehicle break-in, firearm, item handling) run only when an administrator switches them on, "
    "are not validated, and their results are pointers to footage, never findings. A detector that was switched off "
    "did not check the footage; a detector that found nothing does not show that nothing happened.",
    "AI-generated text is produced from structured records and checked by deterministic rules; it must be verified "
    "against the footage before reliance.",
]


def build_content(db: Session, case: Case, author: User, *, investigator_summary: str | None,
                  investigator_conclusions: str | None, include_ai: bool, include_rejected: bool) -> dict:
    recs = recordings_for_case(db, case.id)
    members = db.execute(select(CaseMember).where(CaseMember.case_id == case.id)).scalars().all()
    evidence = db.execute(select(EvidenceItem).where(EvidenceItem.case_id == case.id)
                          .order_by(EvidenceItem.evidence_number)).scalars().all()
    rec_by_ev = {r.evidence_id: r for r in recs.values()}

    inventory = []
    for ev in evidence:
        r = rec_by_ev.get(ev.id)
        ti = time_info(r, 0.0) if r else None
        inventory.append({"evidence_number": ev.evidence_number, "evidence_id": str(ev.id),
                          "filename": ev.original_filename, "kind": ev.kind, "size_bytes": ev.size_bytes,
                          "sha256": ev.sha256, "uploaded_at": local(ev.uploaded_at), "acquisition": ev.acquisition,
                          "source": ev.source_description, "camera": source_label(r)["camera"] if r else None,
                          "recording_start": local(ti.effective) if ti and ti.time_known else ("unknown" if r else None),
                          "duration_s": r.duration_s if r else None,
                          "last_verified": local(ev.last_verified_at) if ev.last_verified_at else "not verified",
                          "verified_ok": ev.last_verified_ok})

    cameras = {}
    for r in recs.values():
        lab = source_label(r)
        cam = cameras.setdefault(lab["camera"], {"camera": lab["camera"], "location": r.camera.location if r.camera else None,
                                                 "recordings": [], "clock_corrections": []})
        cam["recordings"].append(lab["evidence_number"])
        for c in r.corrections:
            cam["clock_corrections"].append({"evidence_number": lab["evidence_number"], "offset_s": c.offset_seconds,
                                             "reason": c.reason, "status": c.status, "at": local(c.created_at)})

    events = []
    q = select(Event).where(Event.case_id == case.id)
    if not include_rejected:
        q = q.where(Event.review_status != "rejected")
    for e in db.execute(q).scalars():
        if e.event_type == "altercation":   # never a fight source: X3D-M results are listed under detector coverage
            continue
        r = recs.get(e.recording_id) if e.recording_id else None
        ti = time_info(r, e.media_start) if r else None
        events.append({"event_id": str(e.id), "type": EVENT_LABELS.get(e.event_type, e.event_type),
                       "certainty": e.certainty, "method": e.detection_method, "review_status": e.review_status,
                       "review_comment": e.review_comment, "time": local(ti.effective) if ti and ti.time_known else
                       (local(e.occurred_at) if e.occurred_at else "unknown"),
                       "media_t": e.media_start, "evidence_number": source_label(r).get("evidence_number") if r else "live",
                       "camera": source_label(r).get("camera") if r else None, "description": e.description,
                       "clock_corrected": bool(ti and ti.corrected), "_sort": (ti.effective.isoformat() if ti and
                                                                                  ti.effective else "~")})
    events.sort(key=lambda x: x.pop("_sort"))

    matches = []
    for c in db.execute(select(ReidCandidate).where(ReidCandidate.case_id == case.id,
                                                    ReidCandidate.decision != "unreviewed")).scalars():
        qa, ca = db.get(Track, c.query_track_id), db.get(Track, c.candidate_track_id)
        def desc(t):
            r = recs.get(t.recording_id)
            ti = time_info(r, t.first_media_t)
            return {"evidence_number": source_label(r)["evidence_number"], "camera": source_label(r)["camera"],
                    "track_number": t.track_number, "time": local(ti.effective) if ti.time_known else "unknown",
                    "media_t": t.first_media_t}
        decider = db.get(User, c.decided_by) if c.decided_by else None
        matches.append({"query": desc(qa), "candidate": desc(ca), "similarity": round(c.score, 3),
                        "decision": c.decision, "decided_by": decider.full_name if decider else None,
                        "comment": c.comment})

    notes = [{"author": n.author.full_name, "at": local(n.created_at), "body": n.body,
              "superseded": False, "id": str(n.id)}
             for n in db.execute(select(CaseNote).where(CaseNote.case_id == case.id).order_by(CaseNote.created_at)).scalars()]
    superseded = {n.supersedes_id for n in db.execute(select(CaseNote).where(CaseNote.case_id == case.id)).scalars()}
    for n in notes:
        n["superseded"] = uuid.UUID(n["id"]) in superseded

    ai = None
    if include_ai:
        chrono = engine.answer(db, case, "construct a chronological summary of the available evidence")
        gaps = engine.answer(db, case, "which time periods have insufficient footage")
        ai = {"label": "AUTOMATED OBSERVATIONS — machine-generated from structured records; not investigator conclusions",
              "chronology": [{"category": f.category, "text": f.text, "citations": f.citations} for f in chrono.findings],
              "coverage": [{"category": f.category, "text": f.text} for f in gaps.findings]}

    from app.services import investigation_overview as io
    coverage = []
    for r in sorted(recs.values(), key=lambda r: source_label(r)["evidence_number"] or ""):
        o = io.overview(db, r)
        coverage.append({"evidence_number": source_label(r)["evidence_number"], "camera": source_label(r)["camera"],
                         "status": o["status"],
                         "capabilities": [{"category": c["category"], "experimental": c["experimental"],
                                           "status": c["status_label"], "finding": c["finding"], "message": c["message"]}
                                          for c in o["capabilities"]],
                         "model_predictions": [{"media_start": x["start"], "media_end": x["end"], "source": x["source_label"],
                                                "title": x["title"], "score": x["score"], "score_label": x["score_label"],
                                                "review": x["state"],
                                                "visual_check": (x.get("verification") or {}).get("state_label")}
                                               for x in o["timeline"]
                                               if x["source"] not in io.RULES and (include_rejected or x["state"] != "rejected")]})

    tracks = db.execute(select(Track.class_name, func.count()).where(Track.case_id == case.id)
                        .group_by(Track.class_name)).all()
    return {
        "generated_at": local(utcnow()), "timezone": get_settings().display_timezone, "generated_by": {"name": author.full_name, "badge": author.badge_number},
        "case": {"case_number": case.case_number, "title": case.title, "status": case.status,
                 "description": case.description, "location": case.incident_location,
                 "incident_start": local(case.incident_start) if case.incident_start else None,
                 "incident_end": local(case.incident_end) if case.incident_end else None,
                 "approximate": case.incident_time_approximate,
                 "team": [{"name": m.user.full_name, "badge": m.user.badge_number, "role": m.case_role} for m in members]},
        "investigator_summary": {"author": "investigator", "name": author.full_name, "text": investigator_summary},
        "investigator_conclusions": {"author": "investigator", "name": author.full_name, "text": investigator_conclusions},
        "evidence_inventory": inventory, "camera_sources": list(cameras.values()), "events": events,
        "detector_coverage": coverage,
        "not_implemented": [{"category": c, "note": n} for c, n in io.NOT_IMPLEMENTED],
        "person_matches": matches, "track_counts": {k: v for k, v in tracks}, "notes": notes,
        "ai_observations": ai, "limitations": LIMITATIONS,
        "appearance_model_limitation": AppearanceEmbedder.LIMITATION,
        # roadmap Phase 2: the audit chain head when this version was generated; a later rewrite of the chain cannot
        # match the hash printed here
        "audit_chain_head": _chain_head(db),
    }


def _chain_head(db: Session) -> dict | None:
    from app import audit
    return audit.head(db)


def render_pdf(content: dict, version: int, report_title: str) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape as esc

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5)
    ai_style = ParagraphStyle("ai", parent=body, backColor=colors.HexColor("#FFF6DD"), borderPadding=4,
                              borderColor=colors.HexColor("#C9A227"), borderWidth=0.5)
    inv_style = ParagraphStyle("inv", parent=body, backColor=colors.HexColor("#E8F0FB"), borderPadding=4,
                               borderColor=colors.HexColor("#2C5BA8"), borderWidth=0.5)
    h1, h2 = ss["Heading1"], ss["Heading2"]
    c = content["case"]
    buf = io.BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(15 * mm, 10 * mm, f"{c['case_number']} — {report_title} — version {version} — "
                                            f"generated {content['generated_at']} — RESTRICTED")
        canvas.drawRightString(195 * mm, 10 * mm, f"page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=18 * mm, title=f"{c['case_number']} {report_title}")
    P = lambda t, s=body: Paragraph(esc(str(t)) if t is not None else "—", s)  # noqa: E731
    story = [Paragraph(esc(report_title), h1),
             P(f"Case {c['case_number']}: {c['title']}  ·  status {c['status']}  ·  version {version}"),
             P(f"Generated by {content['generated_by']['name']} ({content['generated_by']['badge'] or 'no badge'}) "
               f"at {content['generated_at']}. All times are shown in {content.get('timezone', 'UTC')}."), Spacer(1, 6),
             P("Legend: blue boxes are investigator-authored; amber boxes are machine-generated. Suspected events are "
               "heuristic flags, not findings.", small), Spacer(1, 6)]

    def table(rows, widths, header=True):
        t = Table([[Paragraph(esc(str(x)) if x is not None else "—", small) for x in r] for r in rows],
                  colWidths=widths, repeatRows=1 if header else 0)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6E6E6") if header else colors.white)]))
        return t

    story += [Paragraph("1. Case details", h2),
              table([["Field", "Value"], ["Description", c["description"]], ["Location", c["location"]],
                     ["Incident time", f"{c['incident_start'] or 'unknown'} – {c['incident_end'] or 'unknown'}"
                                       f"{' (approximate)' if c['approximate'] else ''}"],
                     ["Team", "; ".join(f"{m['name']} ({m['role']})" for m in c["team"])]], [40 * mm, 140 * mm])]
    story += [Paragraph("2. Investigation summary (investigator)", h2),
              P(content["investigator_summary"]["text"] or "No summary entered.", inv_style)]
    story += [Paragraph("3. Evidence inventory", h2),
              table([["No.", "File", "Type", "Camera / start", "SHA-256", "Integrity"]] +
                    [[e["evidence_number"], e["filename"], e["kind"], f"{e['camera'] or '—'} / {e['recording_start'] or '—'}",
                      e["sha256"], f"{'OK' if e['verified_ok'] else 'NOT VERIFIED' if e['verified_ok'] is None else 'MISMATCH'}"
                                   f" ({e['last_verified']})"] for e in content["evidence_inventory"]],
                    [17 * mm, 35 * mm, 12 * mm, 38 * mm, 52 * mm, 26 * mm])]
    story += [Paragraph("4. Camera sources and clock corrections", h2)]
    for cam in content["camera_sources"]:
        story.append(P(f"{cam['camera']} ({cam['location'] or 'location not recorded'}): recordings "
                       f"{', '.join(cam['recordings'])}"))
        for cc in cam["clock_corrections"]:
            story.append(P(f"  • {cc['evidence_number']}: offset {cc['offset_s']:+.1f}s ({cc['status']}) — {cc['reason']}",
                           small))
    story += [Paragraph("5. Event timeline", h2),
              table([["Time", "Event", "Status", "Source", "Details"]] +
                    [[e["time"] + (" *" if e["clock_corrected"] else ""), e["type"],
                      f"{e['certainty']} / {e['review_status']}", f"{e['evidence_number']} {e['camera'] or ''} "
                      f"@{(e['media_t'] or 0):.1f}s", (e["description"] or "") + (f" — reviewer: {e['review_comment']}"
                                                                               if e["review_comment"] else "")]
                     for e in content["events"]], [30 * mm, 34 * mm, 26 * mm, 32 * mm, 58 * mm]),
              P("* time includes an approved clock correction.", small)]
    story += [Paragraph("5a. Detector coverage and model predictions", h2),
              P("What each capability did with each recording. Model predictions are not verified evidence; only an "
                "investigator's review confirms anything.", small)]
    for cov in content.get("detector_coverage", []):
        story.append(P(f"<b>{cov['evidence_number']}</b> ({cov['camera'] or 'camera unknown'}): investigation "
                       f"{cov['status'].replace('_', ' ')}"))
        story.append(table([["Capability", "Status", "Finding"]] +
                           [[c["category"] + (" (experimental)" if c["experimental"] else ""), c["status"],
                             c["finding"] + (f" ({c['message']})" if c["message"] else "")] for c in cov["capabilities"]],
                           [50 * mm, 45 * mm, 85 * mm]))
        if cov["model_predictions"]:
            story.append(table([["Media time", "Source", "Prediction", "Score", "Review", "Visual check"]] +
                               [[f"{m['media_start']:.1f}–{(m['media_end'] or m['media_start']):.1f}s", m["source"], m["title"],
                                 f"{m['score']:.2f} ({m['score_label']})" if m["score"] is not None else "—", m["review"],
                                 m.get("visual_check") or "—"]
                                for m in cov["model_predictions"]], [22 * mm, 34 * mm, 44 * mm, 30 * mm, 22 * mm, 28 * mm]))
        story.append(Spacer(1, 4))
    if content.get("not_implemented"):
        story.append(P("Not available in this platform: " + "; ".join(n["category"] for n in content["not_implemented"]) + ".", small))
    story += [Paragraph("6. Person appearance candidate matches (investigator decisions)", h2),
              P(content["appearance_model_limitation"], small)]
    if content["person_matches"]:
        story.append(table([["Appearance A", "Appearance B", "Similarity", "Decision", "By / comment"]] +
                           [[f"{m['query']['evidence_number']} {m['query']['camera']} #{m['query']['track_number']} "
                             f"{m['query']['time']}", f"{m['candidate']['evidence_number']} {m['candidate']['camera']} "
                             f"#{m['candidate']['track_number']} {m['candidate']['time']}", m["similarity"],
                             m["decision"], f"{m['decided_by']}: {m['comment'] or ''}"] for m in content["person_matches"]],
                           [42 * mm, 42 * mm, 18 * mm, 22 * mm, 56 * mm]))
    else:
        story.append(P("No candidate matches have been reviewed."))
    ai = content.get("ai_observations")
    if ai:
        story += [Paragraph("7. Automated observations (machine-generated)", h2), P(ai["label"], ai_style)]
        for f in ai["chronology"][:80]:
            story.append(P(f"[{f['category']}] {f['text']} {' '.join('[' + x + ']' for x in f['citations'])}", small))
        for f in ai["coverage"]:
            story.append(P(f"[{f['category']}] {f['text']}", small))
    story += [Paragraph("8. Investigator notes", h2)]
    for n in content["notes"]:
        story.append(P(f"{n['at']} — {n['author']}{' (superseded)' if n['superseded'] else ''}: {n['body']}", inv_style))
        story.append(Spacer(1, 3))
    story += [Paragraph("9. Investigator conclusions", h2),
              P(content["investigator_conclusions"]["text"] or "No conclusions entered.", inv_style),
              PageBreak(), Paragraph("10. Limitations and uncertainties", h2)]
    story += [P(f"• {lim}") for lim in content["limitations"]]
    if ch := content.get("audit_chain_head"):
        story += [Spacer(1, 6), P(f"Audit log at generation: entry {ch['entry_id']}, SHA-256 {ch['entry_hash']} "
                                  "(the platform's hash-chained audit log; a later alteration of the log cannot match "
                                  "this value).", small)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def next_version(db: Session, report: Report) -> int:
    return (db.execute(select(func.max(ReportVersion.version)).where(ReportVersion.report_id == report.id)).scalar() or 0) + 1
