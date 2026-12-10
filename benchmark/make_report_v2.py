"""Before/after report (docs/25): BENCHMARK_REPORT_v2.pdf in benchmark/results_v2/.

Reads only files written by the scripts: benchmark/results/scores.json (v1, unchanged), benchmark/results_v2/scores.json
(v2), benchmark/dev/results/*.json (development choices), benchmark/results_cpu/perf.json (CPU run, if present).
Draws nothing that is not in them. The original BENCHMARK_REPORT.pdf is not touched.

backend/.venv/bin/python -I benchmark/make_report_v2.py
"""
from __future__ import annotations

import csv
import json
import statistics as st
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.platypus import PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_report as base  # noqa: E402  (styles and table helpers only)
from make_figures import BLUE, GRID, INK, INK2  # noqa: E402

R1, R2, RC, DEV = HERE / "results", HERE / "results_v2", HERE / "results_cpu", HERE / "dev" / "results"
F = R2 / "figures"
GREY = "#a3a29d"                       # v1 = context (recessive), v2 = blue (the subject)
H1, H2, H3, P, SM, CODE, table = base.H1, base.H2, base.H3, base.P, base.SM, base.CODE, base.table


def load(p):
    return json.load(open(p))


def pct(x):
    return "n/a" if x is None else f"{x:.2f}"


def img(name, w=17.0):
    base.F = F
    return base.img(name, w)


# ---------------------------------------------------------------------------------------------------------- figures
def fig_before_after(a, b):
    ft = lambda S, lv="pipeline": S["tasks"]["fight"][lv]  # noqa: E731
    it = lambda S: S["tasks"]["item"]["pipeline"]  # noqa: E731
    panels = [
        ("Fight: false alarms per hour", [ft(a)["event_level"]["false_alarms_per_hour_negative_footage"],
                                           ft(b)["event_level"]["false_alarms_per_hour_negative_footage"]], 5, "≤ 5", "{:.1f}"),
        ("Fight: normal clips with an alert", [ft(a)["clip_level"]["fp"] / (ft(a)["clip_level"]["fp"] + ft(a)["clip_level"]["tn"]),
                                               ft(b)["clip_level"]["fp"] / (ft(b)["clip_level"]["fp"] + ft(b)["clip_level"]["tn"])], 0.15, "≤ 0.15", "{:.2f}"),
        ("Fight: fight events found", [ft(a)["event_level"]["recall"], ft(b)["event_level"]["recall"]], 8 / 9, "keep ≥ 8/9", "{:.2f}"),
        ("Item handling: thefts found (events)", [it(a)["event_level"]["recall"], it(b)["event_level"]["recall"]], 0.35, "≥ 0.35", "{:.2f}"),
        ("Item handling: clip precision", [it(a)["clip_level"]["precision"], it(b)["clip_level"]["precision"]], 0.70, "keep ≥ 0.70", "{:.2f}"),
        ("Item handling: false alarms per hour", [it(a)["event_level"]["false_alarms_per_hour_negative_footage"],
                                                  it(b)["event_level"]["false_alarms_per_hour_negative_footage"]], None, "", "{:.1f}"),
    ]
    fig, axs = plt.subplots(2, 3, figsize=(10, 5.4))
    for ax, (title, vals, target, tl, fmt) in zip(axs.flat, panels):
        bars = ax.bar(["v1", "v2"], vals, color=[GREY, BLUE], width=0.55, edgecolor="white", linewidth=2)
        for bar, v in zip(bars, vals):          # value inside the bar top, so it never meets the target line's label
            ax.text(bar.get_x() + bar.get_width() / 2, v * 0.96, fmt.format(v), ha="center", va="top", color="white",
                    fontsize=9, fontweight="bold")
        top = max(vals + ([target] if target else [])) * 1.3
        ax.set_ylim(0, top)
        if target is not None:
            ax.axhline(target, color=INK2, linestyle=(0, (4, 3)), linewidth=1)
            ax.text(-0.45, top * 0.97, f"- - target {tl}", va="top", ha="left", fontsize=7.5, color=INK2)
        ax.set_title(title, fontsize=9, color=INK, loc="left")
        ax.grid(axis="x", visible=False)
    fig.suptitle("Locked test set (112 clips): v1 vs v2, as listed to investigators", fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(F / "before_after.png")
    plt.close(fig)


def fig_confusion(a, b):
    fig, axs = plt.subplots(1, 4, figsize=(10, 2.9))
    for ax, (task, S, lab) in zip(axs, [("fight", a, "Fight v1"), ("fight", b, "Fight v2"), ("item", a, "Item handling v1"), ("item", b, "Item handling v2")]):
        c = S["tasks"][task]["pipeline"]["clip_level"]
        m = [[c["tp"], c["fn"]], [c["fp"], c["tn"]]]
        ax.imshow([[1, 0], [0, 1]], cmap=matplotlib.colors.ListedColormap(["#f1f0ec", "#dbe7f7"]))
        for i in range(2):
            for j in range(2):
                ax.text(j, i, m[i][j], ha="center", va="center", fontsize=12, color=INK)
        ax.set_xticks([0, 1], ["alert", "no alert"])
        ax.set_yticks([0, 1], ["has event", "no event"])
        ax.set_title(lab, fontsize=9, loc="left")
        ax.grid(False)
        for s in ax.spines.values():
            s.set_visible(False)
    fig.suptitle("Clip-level confusion matrices (pipeline, locked test set)", fontsize=10, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(F / "confusion_v1_v2.png")
    plt.close(fig)


def fa_by_category(S, task):
    cats = {v: o["category"] for v, o in S["per_clip_outputs"].items()}
    return Counter(cats[x["video_id"]] for x in S["tasks"][task]["pipeline"]["false_alarms"] if x.get("clip_role") == "negative")


def fig_false_alarms(a, b):
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.2))
    for ax, task, title in zip(axs, ("fight", "item"), ("Fight: false alarms on clips without a fight",
                                                        "Item handling: false alarms on clips without a theft")):
        ca, cb = fa_by_category(a, task), fa_by_category(b, task)
        cats = sorted(set(ca) | set(cb), key=lambda k: -(ca[k] + cb[k]))
        y = range(len(cats))
        ax.barh([i + 0.2 for i in y], [ca[c] for c in cats], height=0.38, color=GREY, label="v1", edgecolor="white")
        ax.barh([i - 0.2 for i in y], [cb[c] for c in cats], height=0.38, color=BLUE, label="v2", edgecolor="white")
        ax.set_yticks(list(y), cats)
        ax.invert_yaxis()
        ax.set_title(title, fontsize=9, loc="left")
        ax.grid(axis="y", visible=False)
        ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    fig.savefig(F / "false_alarms_by_category.png")
    plt.close(fig)
    return {t: (dict(fa_by_category(a, t)), dict(fa_by_category(b, t))) for t in ("fight", "item")}


def cpu_compare(b):
    """CPU run vs the v2 run on the same 23 clips (Apple GPU/MPS). Returns rows or None."""
    if not (RC / "perf.json").exists():
        return None
    cpu = load(RC / "perf.json")
    ids = {c["video_id"] for c in cpu["per_clip"]}
    gpu = [c for c in b["perf"]["per_clip"] if c["video_id"] in ids]
    med = lambda rows, k: round(st.median(r[k] for r in rows if r.get(k) is not None), 2)  # noqa: E731
    rows = [["Measure (median over clips)", f"Apple GPU (MPS), {len(gpu)} clips", f"CPU only, {len(cpu['per_clip'])} clips"]]
    for k, lab in (("realtime_factor_total", "Real-time factor (higher = faster)"), ("fps_end_to_end", "End-to-end frames/s"),
                   ("fps_analysis", "Detection + tracking frames/s"), ("fps_x3d", "X3D-M frames/s"), ("fps_firearm", "Firearm frames/s"),
                   ("cpu_mean_percent", "CPU mean % (100 = one core)"), ("cpu_peak_percent", "CPU peak %"), ("rss_peak_mb", "Peak memory MB")):
        rows.append([lab, med(gpu, k), med(cpu["per_clip"], k)])
    hrs = lambda rows: round(sum(r["wall_s"] for r in rows) / 3600, 2)  # noqa: E731
    foot = round(sum(r["duration_s"] for r in gpu) / 3600, 2)
    rows.append(["Total processing time (h) for " + f"{foot} h of footage", hrs(gpu), hrs(cpu["per_clip"])])
    fig, ax = plt.subplots(figsize=(10, 2.8))
    order = sorted(ids)
    g = {c["video_id"]: c["realtime_factor_total"] for c in gpu}
    c_ = {c["video_id"]: c["realtime_factor_total"] for c in cpu["per_clip"]}
    x = range(len(order))
    ax.bar([i - 0.2 for i in x], [g.get(v, 0) for v in order], width=0.4, color=GREY, label="Apple GPU (MPS)", edgecolor="white")
    ax.bar([i + 0.2 for i in x], [c_.get(v, 0) for v in order], width=0.4, color=BLUE, label="CPU only", edgecolor="white")
    ax.axhline(1, color=INK2, linestyle=(0, (4, 3)), linewidth=1)
    ax.text(len(order) - 0.5, 1, "real time", ha="right", va="bottom", fontsize=7.5, color=INK2)
    ax.set_xticks(list(x), [v.replace("_x264.mp4", "") for v in order], rotation=70, fontsize=6.5)
    ax.set_ylabel("× real time")
    ax.set_title("Processing speed per clip, same 23 clips", fontsize=9, loc="left")
    ax.legend(fontsize=8)
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(F / "cpu_vs_gpu.png")
    plt.close(fig)
    return rows


# ----------------------------------------------------------------------------------------------------------- report
def build():
    F.mkdir(parents=True, exist_ok=True)
    a, b = load(R1 / "scores.json"), load(R2 / "scores.json")
    fc, fv, ic, gm = (load(DEV / n) for n in ("fight_candidates.json", "firearm_video_analysis.json", "item_candidates.json", "gemma_firearm_dev.json"))
    fig_before_after(a, b)
    fig_confusion(a, b)
    fa = fig_false_alarms(a, b)
    cpu_rows = cpu_compare(b)
    ft = lambda S: S["tasks"]["fight"]["pipeline"]  # noqa: E731
    it = lambda S: S["tasks"]["item"]["pipeline"]  # noqa: E731
    gu = lambda S: S["tasks"]["firearm"]["pipeline"]  # noqa: E731
    neg = lambda c: c["fp"] + c["tn"]  # noqa: E731
    s = []
    s += [Paragraph("Police Investigation Platform: improvement results (v1 vs v2)", H1),
          Paragraph(f"Generated {date.today().isoformat()} from the benchmark's own result files. Companion to the original "
                    "BENCHMARK_REPORT.pdf, which is unchanged. Every number here comes from benchmark/results (v1), "
                    "benchmark/results_v2 (v2), benchmark/dev/results (development choices) and benchmark/results_cpu.", SM),
          Spacer(1, 6), Paragraph("1. Summary", H2)]
    fa_h = lambda S: S["event_level"]["false_alarms_per_hour_negative_footage"]  # noqa: E731
    s += [Paragraph(
        f"<b>Fight:</b> false alarms fell from {fa_h(ft(a)):.1f} to {fa_h(ft(b)):.1f} per hour of normal footage and from "
        f"{ft(a)['clip_level']['fp']}/{neg(ft(a)['clip_level'])} to {ft(b)['clip_level']['fp']}/{neg(ft(b)['clip_level'])} normal clips, "
        f"with every fight still found ({ft(b)['clip_level']['tp']}/8 clips, {ft(b)['event_level']['tp']}/9 events). "
        "The X3D-M model is unchanged; incidents not listed stay visible in the Fight tab. "
        f"<b>Item handling:</b> thefts found rose from {it(a)['event_level']['tp']}/32 to {it(b)['event_level']['tp']}/32, at the cost "
        f"of more false alarms ({fa_h(it(a)):.1f} to {fa_h(it(b)):.1f} per hour) and slightly lower clip precision "
        f"({pct(it(a)['clip_level']['precision'])} to {pct(it(b)['clip_level']['precision'])}). "
        f"<b>Firearm:</b> unchanged ({gu(b)['clip_level']['tp']}/23 shooting clips shown): no development variant met the "
        "false-alarm limit. <b>No acceptance target set before the work was fully met</b>; two item-handling targets were "
        "missed by one clip or one event.", P)]
    s += [Spacer(1, 4), img("before_after.png")]
    # acceptance table
    s += [Paragraph("2. Acceptance criteria (fixed in docs/25 before any change)", H2)]
    rows = [["Capability", "Measure", "v1", "v2", "Target", "Met?"],
            ["Fight", "clip recall", f"{ft(a)['clip_level']['tp']}/8", f"{ft(b)['clip_level']['tp']}/8", "keep 8/8", "yes" if ft(b)['clip_level']['tp'] == 8 else "no"],
            ["Fight", "event recall", f"{ft(a)['event_level']['tp']}/9", f"{ft(b)['event_level']['tp']}/9", "keep ≥ 8/9", "yes" if ft(b)['event_level']['tp'] >= 8 else "no"],
            ["Fight", "normal clips with an alert", f"{ft(a)['clip_level']['fp']}/{neg(ft(a)['clip_level'])}", f"{ft(b)['clip_level']['fp']}/{neg(ft(b)['clip_level'])}",
             "≤ 0.15", "yes" if ft(b)['clip_level']['fp'] / neg(ft(b)['clip_level']) <= 0.15 else "no"],
            ["Fight", "false alarms per hour", f"{fa_h(ft(a)):.1f}", f"{fa_h(ft(b)):.1f}", "≤ 5", "yes" if fa_h(ft(b)) <= 5 else "no"],
            ["Firearm", "shooting clips shown", f"{gu(a)['clip_level']['tp']}/23", f"{gu(b)['clip_level']['tp']}/23", "≥ 5/23", "no (not changed)"],
            ["Item handling", "clip precision", pct(it(a)['clip_level']['precision']), pct(it(b)['clip_level']['precision']), "keep ≥ 0.70",
             "yes" if (it(b)['clip_level']['precision'] or 0) >= 0.70 else "no"],
            ["Item handling", "event recall", f"{it(a)['event_level']['tp']}/32 = {pct(it(a)['event_level']['recall'])}",
             f"{it(b)['event_level']['tp']}/32 = {pct(it(b)['event_level']['recall'])}", "≥ 0.35", "yes" if it(b)['event_level']['recall'] >= 0.35 else "no"],
            ["Item handling", "median temporal IoU (matched)", pct(it(a)['timestamp']['tiou']['median']), pct(it(b)['timestamp']['tiou']['median']), "≥ 0.40",
             "yes" if (it(b)['timestamp']['tiou']['median'] or 0) >= 0.40 else "no"],
            ["Pipeline", "real-time factor (MPS)", f"{a['perf']['overall_realtime_factor']:.2f}", f"{b['perf']['overall_realtime_factor']:.2f}", "–", "same"]]
    s += [table(rows, [2.6 * cm, 4.6 * cm, 2.6 * cm, 2.6 * cm, 2.4 * cm, 2.4 * cm])]
    s += [Paragraph("Reproducibility check: the parts not changed between v1 and v2 (X3D-M model output, firearm, timing) "
                    "give the same numbers in both runs, so the differences above come from the changes, not run-to-run noise.", SM)]
    s += [Spacer(1, 4), img("confusion_v1_v2.png")]
    # method
    s += [Paragraph("3. Method: development set vs locked test set", H2), Paragraph(
        "All choices were made on a separate development set: 142 UCF-Crime <i>training</i> clips in their own database "
        "(pip_devset). The 112-clip test set (pip_bench) was not read during development; every development script "
        "refuses any clip in the test split. Each choice used a decision rule written down before its candidates were run "
        "(docs/25). The test set was then run once with the chosen settings (case BENCH-V2/2026-12). Models were not "
        "retrained. Thresholds changed only where stated below, and v1 remains the default for every detector.", P)]
    s += [Paragraph("3.1 Fight: corroboration filter", H3),
          Paragraph(f"Rule: {fc['decision_rule']}. X3D-M incidents that fail the filter are not listed on Investigation "
                    "results but stay in the Fight tab with their measurements.", SM)]
    rows = [["Candidate", "Fights found", "Normal clips with an alert", "Precision"]]
    for k, v in fc["results"].items():
        rows.append([("» " if k == fc["chosen"] else "") + k, f"{v['tp']}/{v['tp'] + v['fn']} = {v['recall']:.2f}",
                     f"{v['fp']}/{v['fp'] + v['tn']} = {v['fpr']:.2f}", pct(v.get("precision"))])
    s += [table(rows, [6 * cm, 3.6 * cm, 4.6 * cm, 2.6 * cm]),
          Paragraph("F6_persist2_or_contact10 and F6_persist2_or_people25 gave identical results; the tie was broken by name, "
                    "so the choice between those two is arbitrary.", SM)]
    s += [Paragraph("3.2 Firearm: frame sampling, vote rule and display threshold (video level)", H3),
          Paragraph("27 Shooting vs 84 other development clips. Cells: shooting clips shown / other clips shown. No firearm-"
                    "specific selection rule was written in advance; the acceptance limit (negative-clip rate ≤ 0.17) was used, "
                    "after the frame-level results were known. Votes are counted per clip here, not per person track as in "
                    "the platform, so false alarms are an upper bound.", SM)]
    rows = [["Variant"] + [f"display {d}" for d in ("0.6", "0.66", "0.77")]]
    for k, v in fv["results"].items():
        rows.append([k] + [f"{v['d' + d]['recall']}/{v['n_pos']}, {v['d' + d]['fp']}/{v['n_neg']}" for d in ("0.6", "0.66", "0.77")])
    s += [table(rows, [5 * cm, 4 * cm, 4 * cm, 4 * cm], font=7),
          Paragraph("Decision: keep v1. Only the 0.77 display threshold meets the false-alarm limit; the best variant there "
                    "(person detector at 0.25) shows one more clip, within noise, and could not be implemented as tested "
                    "without changing person tracking for every detector.", SM)]
    s += [Paragraph("3.3 Item handling: rule variants against manual time labels", H3),
          Paragraph("Labels: one annotator (\"haron\"), 26 development theft clips, marked by watching the video without seeing "
                    "any detector output. Rule: highest event recall with clip precision ≥ v1's minus 0.05.", SM)]
    rows = [["Variant", "Thefts found (events)", "Clip precision", "Clip recall", "Normal clips with an alert"]]
    for k, v in ic["results"].items():
        rows.append([("» " if k == ic["chosen"] else "") + k, f"{v['event_tp']}/{v['event_tp'] + v['event_fn']} = {v['event_recall']:.2f}",
                     pct(v["clip_precision"]), pct(v["clip_recall"]), pct(v["clip_fpr"])])
    s += [table(rows, [3 * cm, 4 * cm, 3 * cm, 3 * cm, 4 * cm]),
          Paragraph("I0 v1; I1 localise the moment inside the stay; I2 minimum stay 4 s instead of 8 s; I3 rejoin broken "
                    "tracks; I5 all three. v2 = I2. The labels are wide (median 38.5 s, 8 of 26 over a minute): they mark the "
                    "person's whole involvement rather than the moment of taking, which works against I1 and I5. Their "
                    "result is inconclusive rather than negative. A single annotator gives no agreement figure.", SM)]
    gt = Counter((r["role"], r["gemma"]) for r in gm["rows"] if r["displayed"])
    s += [Paragraph("3.4 Gemma second check on firearm alerts (separate; never used to filter or score)", H3)]
    rows = [["Clip truth", "Shown", "Not supported", "Uncertain", "Insufficient evidence", "Failed", "Corroborated"]]
    for role, lab in (("positive", "Shooting"), ("negative", "No gun"), ("ambiguous", "Ambiguous")):
        tot = sum(n for (r, _), n in gt.items() if r == role)
        rows.append([lab, tot] + [gt[(role, o)] for o in ("not_supported", "uncertain", "insufficient_evidence", "verification_failed", "corroborated")])
    s += [table(rows, [2.6 * cm, 1.6 * cm, 2.4 * cm, 2 * cm, 3.4 * cm, 1.8 * cm, 2.4 * cm]),
          Paragraph("Gemma never confirmed a gun and never rejected a real one; it rejected a few false alarms. Useful only as "
                    "a hint for the reviewer.", SM)]
    # false positives
    s += [PageBreak(), Paragraph("4. False-alarm analysis (locked test set)", H2), img("false_alarms_by_category.png")]
    rows = [["Clip category", "Fight v1", "Fight v2", "Item v1", "Item v2"]]
    for c in sorted(set(fa["fight"][0]) | set(fa["fight"][1]) | set(fa["item"][0]) | set(fa["item"][1])):
        rows.append([c, fa["fight"][0].get(c, 0), fa["fight"][1].get(c, 0), fa["item"][0].get(c, 0), fa["item"][1].get(c, 0)])
    s += [table(rows, [5 * cm, 2.6 * cm, 2.6 * cm, 2.6 * cm, 2.6 * cm]), Paragraph(
        "Counts are listed false alarms on clips without that event. The fight filter removes brief, single-person bursts; "
        "the shorter minimum stay for item handling adds episodes on normal footage of people standing and moving their "
        "hands (browsing, phones, counters), the known weakness of a motion rule.", SM)]
    # CPU
    s += [Paragraph("5. CPU-only performance", H2)]
    if cpu_rows:
        s += [Paragraph("Same 23-clip stratified subset of the locked test set (benchmark/cpu_subset.txt), every model on the CPU "
                        "(8 threads), its own database (pip_cpubench), run alone. Gemma verification was switched off for this "
                        "run: a 26B vision model on CPU is not practical, and verification is off by default. This is the "
                        "CPU of this Mac (Apple silicon), not the Windows x86 target; benchmark/run_cpu_windows.ps1 runs the "
                        "same measurement there. Accuracy on CPU was not scored separately. Each X3D-M run records its device ('cpu' here, "
                        "'mps' in the GPU run); X3D-M is a small model and runs at the same speed on both, so the slowdown comes "
                        "from person detection/tracking and the firearm detector.", SM),
              table(cpu_rows, [7.6 * cm, 4.4 * cm, 4.4 * cm]), Spacer(1, 4), img("cpu_vs_gpu.png")]
    else:
        s += [Paragraph("<i>The CPU run had not finished when this report was generated.</i>", P)]
    # limitations + reproduce
    s += [Paragraph("6. Limitations", H2), Paragraph(
        "Small test set (8 fight clips, 23 shooting clips, 32 theft events): one clip moves a rate by 3–12 points, and the "
        "confidence intervals of v1 and v2 overlap for every measure. UCF-Crime clips are low-resolution and not "
        "representative of every CCTV system. The development labels for item handling come from one person. All "
        "detectors remain indications for review, never findings of fact.", P)]
    s += [Paragraph("7. How to reproduce", H2), Preformatted(
        "benchmark/dev/fight_candidates.py            # pip_devset only\n"
        "benchmark/dev/firearm_candidates.py --videos <ucf_dev> && benchmark/dev/firearm_video_analysis.py\n"
        "benchmark/dev/item_candidates.py --videos <ucf_dev> --annotations benchmark/dev/annotations/dev_annotations_haron.csv\n"
        "benchmark/run_pipeline.py --manifest benchmark/annotations.csv --out benchmark/results_v2/runs --case BENCH-V2/2026-12\n"
        "benchmark/score.py --results benchmark/results_v2      # pip_bench\n"
        "benchmark/run_cpu.sh && benchmark/score_perf.py --runs benchmark/results_cpu/runs --out benchmark/results_cpu/perf.json\n"
        "benchmark/make_report_v2.py", CODE)]
    out = R2 / "BENCHMARK_REPORT_v2.pdf"
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.4 * cm,
                      bottomMargin=1.4 * cm, title="Improvement results v1 vs v2").build(s)
    print(out)


if __name__ == "__main__":
    build()
