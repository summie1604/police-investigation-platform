"""Detection Analysis Report (docs/19): an immutable snapshot of one recording's X3D-M results, investigator feedback
and AI Detection Analyst findings, exported as JSON and PDF. Built only from stored data."""

from __future__ import annotations

import hashlib
import io
import json

from sqlalchemy.orm import Session

from app.models import Recording, User, utcnow
from app.services import analyst, fight


def _fmt(t: float | None) -> str:
    if t is None:
        return "—"
    m, s = divmod(int(round(max(0.0, t))), 60)
    return f"{m}:{s:02d}"


STATUS_WORDS = {"measured": "Measured", "ai_suggested": "AI-suggested (unverified)", "insufficient": "Insufficient evidence"}


def build(db: Session, rec: Recording, user: User) -> dict:
    ov = fight.overview(db, rec)
    an = analyst.latest(db, rec.id)
    finds = an["findings"]
    reviewed = [i for i in ov["incidents"] if i["review"]]
    by_subject = lambda s: [f for f in finds if f["subject"] == s]  # noqa: E731
    false_alarm = [f for f in by_subject("incident")
                   if any(i["review"] and i["review"]["decision"] == "not_a_fight" and f["subject_label_id"] == i["review"]["id"]
                          for i in ov["incidents"])]
    cats = {}
    for f in finds:
        if f["category"] in ("visual_description", "footage_profile"):
            continue
        cats.setdefault(f["category_label"], []).append(f)
    recs = ["Validate X3D-M on several independently labelled fight and non-fight recordings before relying on it; "
            "this report is not an accuracy measurement."]
    keys = {f["category"] for f in finds}
    if "outside_centre_crop" in keys:
        recs.append("Test whether a wider view (letterbox or several crops) catches activity at the frame edges, on "
                    "labelled development footage only, frozen before any test footage.")
    if "small_subjects" in keys:
        recs.append("Collect labelled examples with distant subjects to measure how often small people are missed.")
    if "brief_incident" in keys:
        recs.append("Include short incidents (under 4 s) in the evaluation set; one 4-second window may not hold them.")
    if ov["missed_reports"]:
        recs.append("Add the reported missed fights to the structured evaluation dataset (they already are, as labels).")
    if not reviewed:
        recs.append("No incident has been reviewed yet: investigator decisions are needed before any pattern can be "
                    "called confirmed.")
    return {
        "title": f"Detection Analysis Report: {ov['recording']['evidence_number']}",
        "generated_at": utcnow().isoformat(), "generated_by": user.full_name,
        "notice": ("Fight scores come from the X3D-M detector and are not proof of an incident or of anyone's guilt. "
                   "AI Detection Analyst statements are marked Measured, AI-suggested (unverified) or Insufficient "
                   "evidence. No accuracy, precision or recall is reported because no labelled test set exists."),
        "1_recording": {**ov["recording"], "evidence_sha256": rec.evidence.sha256},
        "2_detector_summary": {**ov["detector"], "windows": len(ov["windows"]),
                               "windows_at_or_above_threshold": sum(1 for w in ov["windows"] if w["score"] >= ov["thresholds"]["incident"]),
                               "threshold": ov["thresholds"]["incident"], "grouping_s": ov["thresholds"]["merge_s"],
                               "pipeline": "The original X3D-M pipeline is used unchanged: centre crop, 32 frames per 4 s, every 2 s"},
        "3_incidents": [{"number": i["number"], "start": i["start"], "end": i["end"], "peak": i["peak"],
                         "indication": i["indication"]["label"], "state": i["state"]} for i in ov["incidents"]],
        "4_investigator_feedback": [{"incident": i["number"], "decision": i["review"]["decision_label"],
                                     "comment": i["review"]["comment"], "by": i["review"]["by"], "at": str(i["review"]["at"]),
                                     "original_peak_score": i["review"]["model_snapshot"]["max_score"]} for i in reviewed],
        "5_possible_missed": {"reported_by_investigators": [{"start": m["media_start"], "end": m["media_end"],
                                                             "comment": m["comment"], "detector_max_score": m["model_snapshot"]["max_score"]}
                                                            for m in ov["missed_reports"]],
                              "high_activity_scored_low": [{"start": f["media_start"], "end": f["media_end"],
                                                            "explanation": f["explanation"]} for f in by_subject("unflagged_activity")
                                                           if f["category"] == "unflagged_activity"]},
        "6_false_alarms": [{"start": f["media_start"], "end": f["media_end"], "title": f["title"],
                            "explanation": f["explanation"], "status": STATUS_WORDS[f["evidence_status"]]} for f in false_alarm],
        "7_weaknesses": [{"pattern": k, "occurrences": len(v), "status": sorted({STATUS_WORDS[f["evidence_status"]] for f in v}),
                          "investigator_agreed": sum(1 for f in v if f["investigator"] and f["investigator"]["decision"] == "agree")}
                         for k, v in sorted(cats.items(), key=lambda kv: -len(kv[1]))],
        "8_evidence": [{"time": f"{_fmt(f['media_start'])}–{_fmt(f['media_end'])}", "title": f["title"],
                        "statement": f["explanation"], "status": STATUS_WORDS[f["evidence_status"]],
                        "frames": f["support"].get("frames"), "measured": f["support"].get("measured"),
                        "investigator": f["investigator"]["decision"] if f["investigator"] else None} for f in finds],
        "9_recommendations": recs,
        "analysis_run": an["run"],
    }


def digest(content: dict) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()


def render_pdf(c: dict) -> bytes:
    from xml.sax.saxutils import escape as esc

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10.5, textColor=colors.HexColor("#555555"))
    h1, h2 = ss["Heading1"], ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12.5, spaceBefore=10)
    P = lambda t, s=body: Paragraph(esc(str(t)), s)  # noqa: E731
    out = [P(c["title"], h1), P(f"Generated {c['generated_at'][:19].replace('T', ' ')} UTC by {c['generated_by']}", small),
           Spacer(1, 4), P(c["notice"], small)]

    def table(rows, widths):
        t = Table([[P(x, small) for x in r] for r in rows], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEEEEE")),
                               ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#BBBBBB")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    r = c["1_recording"]
    out += [P("1. Recording overview", h2), P(f"{r['evidence_number']} · {r['name']}"),
            P(f"Camera: {r['camera'] or 'unknown'} · duration {_fmt(r['duration_s'])} · {r['width']}×{r['height']}"),
            P(f"Original SHA-256 {r['evidence_sha256']}", small)]
    d = c["2_detector_summary"]
    out += [P("2. X3D-M detection summary", h2),
            P(f"{d['windows']} four-second windows scored; {d['windows_at_or_above_threshold']} at or above the "
              f"original threshold {d['threshold']}. Incidents group positive windows within {d['grouping_s']:.0f} s. "
              f"{d['pipeline']}.")]
    out += [P("3. Potential incidents identified", h2)]
    out += [table([["#", "Time", "Indication", "Peak score", "Review state"]] +
                  [[i["number"], f"{_fmt(i['start'])}–{_fmt(i['end'])}", i["indication"], f"{i['peak']:.2f}", i["state"]]
                   for i in c["3_incidents"]], [10 * mm, 32 * mm, 48 * mm, 24 * mm, 40 * mm])] if c["3_incidents"] else [P("None.")]
    out += [P("4. Investigator feedback", h2)]
    out += [table([["Incident", "Decision", "Original score", "By / when", "Comment"]] +
                  [[f["incident"], f["decision"], f"{f['original_peak_score']:.2f}", f"{f['by']} {f['at'][:16]}", f["comment"] or ""]
                   for f in c["4_investigator_feedback"]], [18 * mm, 32 * mm, 22 * mm, 40 * mm, 52 * mm])] \
        if c["4_investigator_feedback"] else [P("No incident has been reviewed yet.")]
    m = c["5_possible_missed"]
    out += [P("5. Possible missed incidents", h2)]
    for x in m["reported_by_investigators"]:
        out.append(P(f"Reported by an investigator: {_fmt(x['start'])}–{_fmt(x['end'])}, detector's highest score "
                     f"{x['detector_max_score']:.2f}. {x['comment'] or ''}"))
    for x in m["high_activity_scored_low"]:
        out.append(P(f"High activity scored low (not a confirmed miss): {_fmt(x['start'])}–{_fmt(x['end'])}. {x['explanation']}"))
    if not (m["reported_by_investigators"] or m["high_activity_scored_low"]):
        out.append(P("None reported or found."))
    out += [P("6. False alarm analysis", h2)]
    out += [P(f"{_fmt(f['start'])}–{_fmt(f['end'])} [{f['status']}] {f['explanation']}") for f in c["6_false_alarms"]] or \
        [P("No incident has been marked 'not a fight', so there is nothing to analyse.")]
    out += [P("7. Recurring detection weaknesses", h2)]
    out += [table([["Pattern", "Occurrences", "Evidence status", "Investigator agreed"]] +
                  [[w["pattern"], w["occurrences"], ", ".join(w["status"]), w["investigator_agreed"]] for w in c["7_weaknesses"]],
                  [62 * mm, 24 * mm, 60 * mm, 28 * mm])] if c["7_weaknesses"] else [P("None identified.")]
    out += [P("8. Evidence supporting each observation", h2)]
    out += [table([["Time", "Observation", "Status", "Frames (s)"]] +
                  [[e["time"], f"{e['title']}: {e['statement']}", e["status"], ", ".join(str(x) for x in (e["frames"] or []))]
                   for e in c["8_evidence"]], [26 * mm, 100 * mm, 28 * mm, 20 * mm])] if c["8_evidence"] else [P("No analysis has run yet.")]
    out += [P("9. Recommendations for further testing", h2)] + [P(f"• {x}") for x in c["9_recommendations"]]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                      title=c["title"]).build(out)
    return buf.getvalue()
