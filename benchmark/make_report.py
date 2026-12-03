"""Assemble the benchmark PDF (benchmark/BENCHMARK_REPORT.pdf) from results/*.json|csv, figures/*.png and the
written assessment in benchmark/narrative.json (prose only; every number in the tables comes from the result files).
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

HERE = Path(__file__).resolve().parent
R, F = HERE / "results", HERE / "figures"
ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=15, spaceAfter=6)
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4)
H3 = ParagraphStyle("h3", parent=ss["Heading3"], fontSize=10, spaceBefore=6, spaceAfter=2)
P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=9, leading=12, alignment=TA_LEFT)
SM = ParagraphStyle("sm", parent=P, fontSize=7.5, leading=9.5)
CODE = ParagraphStyle("code", parent=ss["Code"], fontSize=6.8, leading=8.2)
TASK_LABEL = {"fight": "Fight (X3D-M)", "firearm": "Firearm (PAWS)", "item": "Item handling (rules)",
              "altercation": "Altercation (rule)"}
TAG_COLOR = {"Verified": "#0ca30c", "Preliminary": "#c98500", "Insufficiently tested": "#d55181", "Not benchmarked": "#52514e"}


def f(x, nd=2):
    return "n/a" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def ci(v):
    return "" if not v else f" [{v[0]:.2f}–{v[1]:.2f}]"


def table(rows, widths=None, head=True, font=7.5):
    t = Table([[Paragraph(str(c), SM) if isinstance(c, str) and (len(c) > 28 or (head and i == 0)) else c for c in r]
               for i, r in enumerate(rows)],
              colWidths=widths, repeatRows=1 if head else 0)
    st = [("FONT", (0, 0), (-1, -1), "Helvetica", font), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#cccccc")),
          ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    if head:
        st += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeede9")), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", font)]
    t.setStyle(TableStyle(st))
    return t


def img(name, w=17.5):
    p = F / name
    if not p.exists():
        return Paragraph(f"<i>[figure {name} not produced: no data]</i>", SM)
    from PIL import Image as PI
    iw, ih = PI.open(p).size
    return Image(str(p), width=w * cm, height=w * cm * ih / iw)


def tag(t):
    return f"<font color='{TAG_COLOR[t]}'><b>[{t}]</b></font>"


def build():
    S = json.load(open(R / "scores.json"))
    M = json.load(open(R / "manifest.json"))
    X = json.load(open(R / "figure_stats.json"))
    N = json.load(open(HERE / "narrative.json"))
    ann = list(csv.DictReader(open(HERE / "annotations.csv")))
    cond = {r["video_id"]: r for r in csv.DictReader(open(R / "conditions.csv"))} if (R / "conditions.csv").exists() else {}
    doc = SimpleDocTemplate(str(HERE / "BENCHMARK_REPORT.pdf"), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm,
                            topMargin=1.5 * cm, bottomMargin=1.5 * cm, title="CCTV AI Investigation Platform: Benchmark Report")
    E = []
    E += [Paragraph("CCTV AI Investigation Platform", H1),
          Paragraph("Formal benchmark and performance evaluation of the system as it exists (baseline, no changes)", H2),
          Paragraph(f"Report generated {date.today().isoformat()}. Benchmark runs: {S['n_clips']} clips, "
                    f"{S['perf']['footage_hours']:.2f} h of footage, processed in {S['perf']['processing_hours']:.2f} h on "
                    f"{M['machine']['processor']} ({M['machine']['cpu_count']} cores, {M['machine']['ram_gb']} GB).", P),
          Spacer(1, 6), Paragraph("Evidence-strength tags used throughout: " + " ".join(tag(t) for t in TAG_COLOR), P),
          Spacer(1, 6), Paragraph("Executive summary", H2)]
    E += [Paragraph(x, P) for x in N["summary"]]
    E += [Spacer(1, 4), Paragraph("Status of every capability", H3)]
    E += [table([["Capability", "Status", "Basis"]] + [[c, Paragraph(tag(s), SM), Paragraph(b, SM)] for c, s, b in N["status_table"]],
                [5 * cm, 3.2 * cm, 9.5 * cm])]
    E += [PageBreak(), Paragraph("1. System under test", H2)] + [Paragraph(x, P) for x in N["system"]]
    E += [table([["Capability", "Model / method", "Weights SHA-256 (first 16)", "State"]] + [
        ["Person/vehicle detection", "YOLOv8s (COCO), Ultralytics " + M["versions"]["ultralytics"],
         M["models"].get("backend/models/yolov8s.pt", {}).get("sha256", "")[:16], "enabled"],
        ["Tracking + appearance", "ByteTrack + ResNet-50 ImageNet features", M["models"].get(".devdata/models/torch/hub/checkpoints/resnet50-11ad3fa6.pth", {}).get("sha256", "")[:16], "enabled"],
        ["Fight detection", M["model_names"]["fight"] + f"; 4 s windows; threshold {M['configs']['x3d'].get('review_threshold')}",
         M["models"].get("backend/models/x3d_m/x3d_m_best.pt", {}).get("sha256", "")[:16], "enabled"],
        ["Rule events", "running, fall, altercation, loitering (geometric rules on tracks)", "n/a", "enabled"],
        ["Firearm detection", M["model_names"]["firearm"] + "; frame cut-off 0.40, display 0.77",
         M["models"].get("backend/models/experimental/weapon/cctv_gun_detector.pt", {}).get("sha256", "")[:16], "experimental, on"],
        ["Item handling", "rules on tracks (dwell, upper/lower motion)", "n/a", "experimental, on"],
        ["Firearm verification", ", ".join(m["name"] for m in M["ollama_models"]) if isinstance(M["ollama_models"], list) else "gemma4:26b",
         (M["ollama_models"][0]["digest"] or "")[:16] if isinstance(M["ollama_models"], list) and M["ollama_models"] else "", "experimental, note only"],
    ], [3.6 * cm, 7.2 * cm, 3.6 * cm, 3.2 * cm])]

    E += [Paragraph("2. Benchmark dataset and ground truth", H2)] + [Paragraph(x, P) for x in N["dataset"]]
    from collections import Counter
    cats = Counter(a["category"] for a in ann)
    roles = lambda k: Counter(a[k] for a in ann)  # noqa: E731
    E += [table([["UCF-Crime class", "Clips", "Fight role", "Firearm role", "Item role"]] + [
        [c, n, next(a["fight_role"] for a in ann if a["category"] == c), next(a["firearm_role"] for a in ann if a["category"] == c),
         next(a["item_role"] for a in ann if a["category"] == c)] for c, n in sorted(cats.items())],
        [4 * cm, 1.6 * cm, 3.6 * cm, 3.6 * cm, 3.6 * cm])]
    E += [Spacer(1, 4), Paragraph("Positives / negatives per task: " + "; ".join(
        f"{TASK_LABEL[t]}: {roles(k)['positive']} positive, {roles(k)['negative']} negative clips" for t, k in
        (("fight", "fight_role"), ("firearm", "firearm_role"), ("item", "item_role"))) + ".", P)]
    st = Counter(a["annotator_status"].split(":")[0] for a in ann)
    E += [Paragraph("Annotator verification status: " + ", ".join(f"{k} = {v}" for k, v in st.items()) + ".", P)]
    if cond:
        cl = Counter(c["lighting"] for c in cond.values())
        cg = Counter(c["greyscale"] for c in cond.values())
        ce = Counter(c["event_length"] for c in cond.values() if c["event_length"])
        E += [Paragraph(f"Measured conditions: lighting {dict(cl)}; greyscale/IR {dict(cg)}; labelled event length {dict(ce)}; "
                        f"resolutions {dict(Counter(c['resolution'] for c in cond.values()))}.", P)]
    E += [Paragraph("Gaps", H3)] + [Paragraph("• " + x, P) for x in N["gaps"]]

    E += [PageBreak(), Paragraph("3. Method", H2)] + [Paragraph(x, P) for x in N["method"]]

    E += [PageBreak(), Paragraph("4. Results per model and for the complete pipeline", H2)]
    head = ["Task / level", "TP", "FP", "FN", "TN", "Accuracy", "Bal. acc.", "Precision [95% CI]", "Recall [95% CI]", "F1", "FPR", "FNR"]
    rows = [head]
    for t in S["tasks"]:
        for lvl in ("model", "pipeline"):
            d = S["tasks"][t][lvl]["clip_level"]
            rows.append([f"{TASK_LABEL[t]} – {'model' if lvl == 'model' else 'pipeline'}", d["tp"], d["fp"], d["fn"], d["tn"],
                         f(d["accuracy"]), f(d["balanced_accuracy"]), f(d["precision"]) + ci(d["precision_ci"]),
                         f(d["recall"]) + ci(d["recall_ci"]), f(d["f1"]), f(d["fpr"]), f(d["fnr"])])
    E += [Paragraph("4.1 Clip level (is a clip with the event flagged, and a clip without it left alone?)", H3),
          table(rows, [3.9 * cm] + [0.75 * cm] * 4 + [1.2 * cm, 1.2 * cm, 2.3 * cm, 2.3 * cm, 0.9 * cm, 0.9 * cm, 0.9 * cm], font=6.5),
          Spacer(1, 4), img("prf_clip.png"), img("confusion_matrices.png", 16)]
    rows = [["Task / level", "Events found (TP)", "Missed (FN)", "Wrong alerts (FP)", "Precision [CI]", "Recall [CI]", "F1",
             "False alarms / h (negative footage)", "Start error median (s)", "tIoU median"]]
    for t in S["tasks"]:
        for lvl in ("model", "pipeline"):
            d, tm = S["tasks"][t][lvl]["event_level"], S["tasks"][t][lvl]["timestamp"]
            rows.append([f"{TASK_LABEL[t]} – {lvl}", d["tp"], d["fn"], d["fp"], f(d["precision"]) + ci(d["precision_ci"]),
                         f(d["recall"]) + ci(d["recall_ci"]), f(d["f1"]), f(d["false_alarms_per_hour_negative_footage"]),
                         f(tm.get("start_err", {}).get("median")), f(tm.get("tiou", {}).get("median"))])
    E += [PageBreak(), Paragraph("4.2 Event level (is each labelled event found, at the right time?)", H3),
          table(rows, [3.9 * cm, 1.3 * cm, 1.2 * cm, 1.3 * cm, 2.2 * cm, 2.2 * cm, 0.9 * cm, 1.7 * cm, 1.5 * cm, 1.2 * cm], font=6.5),
          Spacer(1, 4), img("prf_event.png"), img("fpr_fnr.png", 14)]
    E += [Paragraph("4.3 Fight model in detail (4-second windows)", H3)] + [Paragraph(x, P) for x in N.get("fight_detail", [])]
    if X.get("fight_windows"):
        E += [img("fight_windows.png"), Paragraph(f"Windows scored: {X['fight_windows']['windows']} "
              f"({X['fight_windows']['positive_windows']} inside labelled fights). Average precision {X['fight_windows']['average_precision']:.3f}.", SM)]
    E += [Paragraph("4.4 Firearm model in detail", H3)] + [Paragraph(x, P) for x in N.get("firearm_detail", [])]
    ff = X.get("firearm_frames")
    if ff:
        E += [img("firearm_frames.png")]
        rows = [["Frame threshold", "TP", "FN", "FP", "TN", "Precision", "Recall", "F1", "FPR", "Detections off the gun on gun frames"]]
        for t in ("0.40", "0.77"):
            d = ff[f"at_{t}"]
            p_ = d["tp"] / (d["tp"] + d["fp"]) if d["tp"] + d["fp"] else None
            r_ = d["tp"] / (d["tp"] + d["fn"]) if d["tp"] + d["fn"] else None
            f1 = 2 * p_ * r_ / (p_ + r_) if p_ and r_ else None
            rows.append([t, d["tp"], d["fn"], d["fp"], d["tn"], f(p_, 3), f(r_, 3), f(f1, 3), f(d["fp"] / (d["fp"] + d["tn"]), 3), d["localisation_misses"]])
        E += [table(rows, [2 * cm, 1.2 * cm, 1.2 * cm, 1.2 * cm, 1.2 * cm, 1.6 * cm, 1.4 * cm, 1.2 * cm, 1.2 * cm, 4.4 * cm]),
              Paragraph(f"Mock Attack held-out cameras 5 and 7: {ff['frames']} frames ({ff['gun_frames']} with a labelled firearm, "
                        f"{ff['empty_frames']} empty; knife-only frames left out). Average precision {ff['average_precision']:.3f}. "
                        f"Median time per frame: people {ff['median_person_ms']:.0f} ms + firearm {ff['median_gun_ms']:.0f} ms on {ff['device']}.", SM)]
    fa = S["firearm_detections"]
    if fa:
        from collections import Counter as C2
        vt = C2((x["matched_gt"], x["verification"] or "not run") for x in fa)
        E += [Paragraph("Second-stage check (gemma4:26b) on firearm episodes found in this benchmark, by whether the episode "
                        "overlaps a labelled Shooting event: " + "; ".join(f"{'on a labelled shooting' if k[0] else 'not on a labelled shooting'} → {k[1]}: {v}" for k, v in sorted(vt.items(), key=str)) + ".", SM)]
    E += [Paragraph("4.5 Item handling and altercation rule in detail", H3)] + [Paragraph(x, P) for x in N.get("item_detail", [])]
    sec = S["tasks"]["item"].get("secondary_burglary_robbery", {}).get("pipeline")
    if sec:
        E += [Paragraph(f"Secondary positives (Burglary, Robbery; reported separately): {sec['clips_with_any_prediction']} of {sec['clips']} clips "
                        f"flagged; {sec['events_matched']} of {sec['gt_events']} labelled events matched.", SM)]
    E += [Paragraph(f"Item-handling episodes whose every cue is 'Measured' but which are not listed on the results page: "
                    f"{len(S['item_measured_but_not_listed'])}.", SM)]

    E += [PageBreak(), Paragraph("5. Complete pipeline", H2)] + [Paragraph(x, P) for x in N["pipeline"]]
    E += [img("funnel.png")]
    rows = [["Task", "Labelled events", "Reached results page", "Lost (stage → count)"]]
    for t in S["tasks"]:
        c = S["tasks"][t]["funnel"]["counts"]
        tot = sum(c.values())
        rows.append([TASK_LABEL[t], tot, c.get("listed_in_results", 0),
                     Paragraph("; ".join(f"{k.replace('lost_before:', 'before ')} → {v}" for k, v in c.items() if k != "listed_in_results") or "none", SM)])
    E += [table(rows, [4 * cm, 2.4 * cm, 3 * cm, 8.2 * cm]), Spacer(1, 4), img("by_category.png", 13)]

    E += [PageBreak(), Paragraph("6. Processing speed, latency and resource use", H2)] + [Paragraph(x, P) for x in N["perf"]]
    pf = S["perf"]
    rows = [["Measure", "Median", "Min", "Max", "Clips"]]
    for k, lab in (("fps_analysis", "Detection + tracking, source frames/s"), ("fps_x3d", "Fight (X3D-M), source frames/s"),
                   ("fps_firearm", "Firearm (PAWS), source frames/s"), ("fps_end_to_end", "End to end, source frames/s"),
                   ("realtime_factor_total", "Real-time factor (video s per wall s)"), ("ingest_s", "Ingestion (hash + store + probe), s"),
                   ("cpu_mean_percent", "CPU % mean, all workers (100 = 1 core)"), ("cpu_peak_percent", "CPU % peak, all workers"),
                   ("rss_peak_mb", "Peak RAM, all workers (MB)")):
        a = pf.get(k)
        if a:
            rows.append([lab, f(a["median"], 1), f(a["min"], 1), f(a["max"], 1), a["n"]])
    E += [table(rows, [7.5 * cm, 2.2 * cm, 2.2 * cm, 2.2 * cm, 1.5 * cm]), Spacer(1, 4), img("throughput_latency.png"),
          img("cpu_ram.png"), img("cpu_ram_timeseries.png")]

    E += [PageBreak(), Paragraph("7. False-positive and false-negative analysis", H2)] + [Paragraph(x, P) for x in N["errors"]]
    for t in S["tasks"]:
        d = S["tasks"][t]["pipeline"]
        E += [Paragraph(f"{TASK_LABEL[t]}: detected events ({len(d['matched'])})", H3)]
        if d["matched"]:
            E += [table([["Clip", "Labelled (s)", "Listed result (s)"]] + [[m["video_id"], f"{m['gt'][0]:.1f}–{m['gt'][1]:.1f}",
                         f"{m['pred'][0]:.1f}–{m['pred'][1]:.1f}"] for m in d["matched"]], [6 * cm, 4 * cm, 4 * cm])]
        E += [Paragraph(f"{TASK_LABEL[t]}: missed events ({len(d['missed'])})", H3)]
        if d["missed"]:
            E += [table([["Clip", "Labelled (s)"]] + [[m["video_id"], f"{m['gt'][0]:.1f}–{m['gt'][1]:.1f}"] for m in d["missed"]], [6 * cm, 4 * cm])]
        fa_ = d["false_alarms"]
        E += [Paragraph(f"{TASK_LABEL[t]}: listed results not matching a labelled event ({len(fa_)}; "
                        f"{sum(1 for x in fa_ if x['clip_role'] == 'negative')} on clips without the event)", H3)]
        if fa_:
            by = Counter(x["video_id"] for x in fa_)
            E += [Paragraph("; ".join(f"{v} ×{n}" for v, n in sorted(by.items())), SM)]

    E += [PageBreak(), Paragraph("8. Performance across conditions", H2)] + [Paragraph(x, P) for x in N.get("conditions", [])]
    if cond and (R / "conditions_breakdown.json").exists():
        B = json.load(open(R / "conditions_breakdown.json"))
        for t, rowsb in B.items():
            E += [Paragraph(TASK_LABEL.get(t, t), H3),
                  table([["Condition", "Value", "Positive clips", "Flagged (recall)", "Negative clips", "Flagged (FPR)"]] +
                        [[r["cond"], r["value"], r["pos"], f"{r['tp']} ({f(r['recall'])})", r["neg"], f"{r['fp']} ({f(r['fpr'])})"] for r in rowsb],
                        [3 * cm, 2.5 * cm, 2.3 * cm, 3 * cm, 2.3 * cm, 3 * cm])]

    E += [PageBreak(), Paragraph("9. Academic evaluation", H2)]
    for k, title in (("well", "What the system does well"), ("fails", "Where it fails"), ("reliable", "Which models are reliable"),
                     ("missed", "Which behaviours are frequently missed"), ("suitability", "Is the complete pipeline suitable for real investigations?"),
                     ("limitations", "Current limitations of this benchmark"), ("recommendations", "Recommended improvements (from measured results)")):
        E += [Paragraph(title, H3)] + [Paragraph("• " + x, P) for x in N[k]]

    E += [PageBreak(), Paragraph("10. Reproducibility", H2)] + [Paragraph(x, P) for x in N["repro"]]
    E += [Preformatted(N["commands"], CODE, maxLineLength=118, newLineChars="    ")]
    E += [Paragraph("Model files", H3), table([["File", "SHA-256", "Bytes"]] + [[k, v["sha256"], v["bytes"]] for k, v in M["models"].items()],
                                              [5.5 * cm, 9.5 * cm, 2.5 * cm], font=6)]
    E += [Paragraph("Software", H3), Paragraph(", ".join(f"{k} {v}" for k, v in M["versions"].items()) + f"; {M['machine']['platform']}", SM)]
    E += [Paragraph("Detector configurations as loaded (frozen; nothing changed)", H3),
          Preformatted(json.dumps(M["configs"], indent=1)[:6000], CODE)]
    E += [Paragraph("Execution evidence", H3)] + [Paragraph(x, P) for x in N["evidence"]]
    log = (HERE / "logs" / "run_pipeline.log").read_text().splitlines()
    E += [Preformatted("\n".join(log), CODE)]
    for shot in sorted((HERE / "figures").glob("screenshot_*.png")):
        E += [Paragraph(shot.stem.replace("screenshot_", "Screenshot: ").replace("_", " "), SM), img(shot.name, 16)]

    E += [PageBreak(), Paragraph("Appendix A. Ground truth and outputs per clip", H2),
          Paragraph("Labelled interval(s) from the published annotation; X3D peak = highest 4 s window score; F/G/I/A = number of "
                    "fight / firearm / item-handling / altercation results listed on the results page.", SM)]
    rows = [["Clip", "Class", "Dur (s)", "Labelled (s)", "Status", "Luma", "X3D peak", "F", "G", "I", "A"]]
    for a in ann:
        o = S["per_clip_outputs"].get(a["video_id"])
        if not o:
            rows.append([a["video_id"], a["category"], a["duration_s"], "", "not run", "", "", "", "", "", ""])
            continue
        rows.append([a["video_id"].replace("_x264.mp4", ""), a["category"], f"{float(a['duration_s']):.0f}",
                     "; ".join(f"{s:.0f}–{e:.0f}" for s, e in o["gt"]) or "none", a["annotator_status"].replace("published-dataset", "published"),
                     cond.get(a["video_id"], {}).get("mean_luma", ""), f(o["x3d_peak"]),
                     len(o["pipeline"]["fight"]), len(o["pipeline"]["firearm"]), len(o["pipeline"]["item"]), len(o["pipeline"]["altercation"])])
    E += [table(rows, [3.6 * cm, 2 * cm, 1.2 * cm, 2.2 * cm, 1.6 * cm, 1 * cm, 1.3 * cm, 0.7 * cm, 0.7 * cm, 0.7 * cm, 0.7 * cm], font=6)]

    def footer(c, d):
        c.saveState()
        c.setFont("Helvetica", 7)
        c.setFillColor(colors.HexColor("#52514e"))
        c.drawString(1.6 * cm, 0.9 * cm, "CCTV AI Investigation Platform · benchmark report · research data used for evaluation only")
        c.drawRightString(A4[0] - 1.6 * cm, 0.9 * cm, f"page {d.page}")
        c.restoreState()

    doc.build(E, onFirstPage=footer, onLaterPages=footer)
    print("wrote", HERE / "BENCHMARK_REPORT.pdf")


if __name__ == "__main__":
    build()
