"""Figures for the benchmark report. Reads only benchmark/results/*.json|csv; draws nothing that is not in them.
Palette: validated categorical slots (dataviz reference palette, light mode). Model level = blue, pipeline = orange.
Every chart also has its numbers in a table in the PDF (two slots are below 3:1 contrast on white)."""
from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
R = HERE / "results"
F = HERE / "figures"
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
TASK_LABEL = {"fight": "Fight (X3D-M)", "firearm": "Firearm (PAWS)", "item": "Item handling (rules)",
              "altercation": "Altercation (rule)"}

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.6, "axes.axisbelow": True, "figure.facecolor": SURF, "axes.facecolor": SURF,
                     "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 200,
                     "legend.frameon": False})


def _ci_err(v, ci):
    if v is None or not ci:
        return [0, 0]
    return [max(0, v - ci[0]), max(0, ci[1] - v)]


def prf_bars(S, level_key, name, title):
    tasks = list(S["tasks"])
    metrics = [("precision", "Precision"), ("recall", "Recall"), ("f1", "F1")]
    fig, axes = plt.subplots(1, len(tasks), figsize=(10, 3.0), sharey=True)
    for ax, t in zip(axes, tasks):
        x = np.arange(3)
        for k, (lvl, col) in enumerate((("model", BLUE), ("pipeline", ORANGE))):
            d = S["tasks"][t][lvl][level_key]
            vals = [d.get(m) for m, _ in metrics]
            errs = np.array([_ci_err(d.get(m), d.get(m + "_ci")) for m, _ in metrics]).T
            v = [0 if x_ is None else x_ for x_ in vals]
            ax.bar(x + (k - 0.5) * 0.36, v, 0.34, color=col, label="Model" if lvl == "model" else "Pipeline (listed)",
                   yerr=errs, error_kw={"ecolor": INK2, "elinewidth": 0.8, "capsize": 2})
            for xi, val in zip(x, vals):
                ax.text(xi + (k - 0.5) * 0.36, (val or 0) + 0.03, "n/a" if val is None else f"{val:.2f}", ha="center",
                        fontsize=7, color=INK)
        ax.set_xticks(x, [m for _, m in metrics])
        ax.set_ylim(0, 1.12)
        ax.set_title(TASK_LABEL[t], fontsize=9, color=INK)
    axes[0].set_ylabel("score (95% Wilson CI)")
    axes[0].legend(loc="upper left", fontsize=7)
    fig.suptitle(title, fontsize=10, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(F / name)
    plt.close(fig)


def confusion(S):
    tasks = list(S["tasks"])
    fig, axes = plt.subplots(2, len(tasks), figsize=(10, 4.6))
    for j, t in enumerate(tasks):
        for i, lvl in enumerate(("model", "pipeline")):
            d = S["tasks"][t][lvl]["clip_level"]
            m = np.array([[d["tp"], d["fn"]], [d["fp"], d["tn"]]])
            ax = axes[i, j]
            ax.imshow(m, cmap="Blues", vmin=0, vmax=max(1, m.max()))
            for (a, b), v in np.ndenumerate(m):
                ax.text(b, a, str(v), ha="center", va="center", fontsize=11,
                        color="white" if v > m.max() * 0.55 else INK)
            ax.set_xticks([0, 1], ["flagged", "not flagged"])
            ax.set_yticks([0, 1], ["event present", "event absent"])
            ax.grid(False)
            ax.set_title(f"{TASK_LABEL[t]}\n{'model' if lvl == 'model' else 'pipeline (listed)'}", fontsize=8, color=INK)
    fig.suptitle("Clip-level confusion matrices (rows: published label; columns: system output)", fontsize=10,
                 color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(F / "confusion_matrices.png")
    plt.close(fig)


def fpr_fnr(S):
    tasks = list(S["tasks"])
    fig, ax = plt.subplots(figsize=(8, 2.8))
    x = np.arange(len(tasks))
    for k, (m, col, lab) in enumerate((("fpr", BLUE, "False positive rate"), ("fnr", ORANGE, "False negative rate"))):
        vals = [S["tasks"][t]["model"]["clip_level"][m] for t in tasks]
        errs = np.array([_ci_err(S["tasks"][t]["model"]["clip_level"][m], S["tasks"][t]["model"]["clip_level"][m + "_ci"]) for t in tasks]).T
        ax.bar(x + (k - 0.5) * 0.36, [v or 0 for v in vals], 0.34, color=col, label=lab, yerr=errs,
               error_kw={"ecolor": INK2, "elinewidth": 0.8, "capsize": 2})
        for xi, v in zip(x, vals):
            ax.text(xi + (k - 0.5) * 0.36, (v or 0) + 0.03, "n/a" if v is None else f"{v:.2f}", ha="center", fontsize=7)
    ax.set_xticks(x, [TASK_LABEL[t] for t in tasks])
    ax.set_ylim(0, 1.12)
    ax.legend(fontsize=7, loc="upper left")
    ax.set_title("Model level, clip level: false positive and false negative rates (95% CI)", fontsize=10, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "fpr_fnr.png")
    plt.close(fig)


def pr_curve(scores, labels, ax, marks, col):
    s, y = np.array(scores), np.array(labels)
    order = np.argsort(-s)
    s, y = s[order], y[order]
    tp, fp = np.cumsum(y), np.cumsum(1 - y)
    prec, rec = tp / np.maximum(tp + fp, 1), tp / max(y.sum(), 1)
    ax.plot(rec, prec, color=col, lw=2)
    for thr, lab in marks:
        k = (s >= thr).sum() - 1
        if k >= 0:
            ax.plot(rec[k], prec[k], "o", ms=8, color=col, mec=SURF, mew=2)
            ax.annotate(f"{lab}\nP {prec[k]:.2f} R {rec[k]:.2f}", (rec[k], prec[k]), xytext=(8, -18),
                        textcoords="offset points", fontsize=7, color=INK)
    # average precision (step interpolation)
    ap = float(np.sum(np.diff(np.concatenate([[0], rec])) * prec))
    ax.set_xlim(0, 1.02)
    ax.set_ylim(0, 1.05)
    ax.set_xlabel("recall")
    ax.set_ylabel("precision")
    return ap


def fight_windows(S):
    w = S["fight_windows"]
    if not w:
        return None
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.2))
    ap = pr_curve([x["score"] for x in w], [x["label"] for x in w], a1, [(0.7, "platform threshold 0.7")], BLUE)
    base = sum(x["label"] for x in w) / len(w)
    a1.axhline(base, color=INK2, lw=0.8, ls="--")
    a1.text(0.02, base + 0.02, f"chance = {base:.2f}", fontsize=7, color=INK2)
    a1.set_title(f"X3D-M, 4 s windows: precision-recall (AP {ap:.2f})", fontsize=9, loc="left", color=INK)
    bins = np.linspace(0, 1, 21)
    a2.hist([x["score"] for x in w if x["label"] == 0], bins, color=BLUE, alpha=0.85, label="window outside labelled fight")
    a2.hist([x["score"] for x in w if x["label"] == 1], bins, color=ORANGE, alpha=0.85, label="window inside labelled fight")
    a2.axvline(0.7, color=INK, lw=1)
    a2.set_yscale("log")
    a2.set_xlabel("X3D-M violent score")
    a2.set_ylabel("windows (log scale)")
    a2.legend(fontsize=7)
    a2.set_title("Score distribution (line = 0.7 threshold)", fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "fight_windows.png")
    plt.close(fig)
    return {"average_precision": round(ap, 4), "windows": len(w), "positive_windows": sum(x["label"] for x in w)}


def firearm_frames():
    p = R / "firearm_frames.json"
    if not p.exists():
        return None
    d = json.load(open(p))
    rows = d["rows"]
    lab = [1 if r["label"] == "firearm" else 0 for r in rows]
    # a positive frame counts at threshold t only if a box ON the gun scored >= t; negatives use any detection
    sc = [r["best_on_gt"] if r["label"] == "firearm" else r["best_any"] for r in rows]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.2))
    ap = pr_curve(sc, lab, a1, [(0.40, "frame cut-off 0.40"), (0.77, "display threshold 0.77")], BLUE)
    a1.set_title(f"PAWS on Mock Attack cams 5+7, per frame (AP {ap:.2f})", fontsize=9, loc="left", color=INK)
    thr = np.linspace(0.05, 0.95, 19)
    pos = [s for s, l in zip(sc, lab) if l]
    neg = [s for s, l in zip(sc, lab) if not l]
    a2.plot(thr, [np.mean(np.array(pos) >= t) for t in thr], color=ORANGE, lw=2, label="recall (gun frames)")
    a2.plot(thr, [np.mean(np.array(neg) >= t) for t in thr], color=BLUE, lw=2, label="false alarm rate (empty frames)")
    for t in (0.40, 0.77):
        a2.axvline(t, color=INK2, lw=0.8, ls="--")
    a2.set_xlabel("score threshold (analysis only; the platform's are 0.40 and 0.77)")
    a2.set_ylim(0, 1.02)
    a2.legend(fontsize=7)
    a2.set_title("Recall and false alarms vs threshold", fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "firearm_frames.png")
    plt.close(fig)
    out = {"average_precision": round(ap, 4), "frames": len(rows), "gun_frames": sum(lab), "empty_frames": len(lab) - sum(lab),
           "wall_s": d["wall_s"], "device": d["device"], "peak_rss_mb": d["peak_rss_mb"],
           "median_person_ms": float(np.median([r["person_ms"] for r in rows])),
           "median_gun_ms": float(np.median([r["gun_ms"] for r in rows]))}
    for t in (0.40, 0.77):
        tp = sum(1 for s, l in zip(sc, lab) if l and s >= t)
        fn = sum(lab) - tp
        fp = sum(1 for s, l in zip(sc, lab) if not l and s >= t)
        tn = len(lab) - sum(lab) - fp
        # frames where a detection fired on a gun frame but NOT on the gun (localisation misses)
        loc = sum(1 for r in rows if r["label"] == "firearm" and r["best_any"] >= t and r["best_on_gt"] < t)
        out[f"at_{t:.2f}"] = {"tp": tp, "fn": fn, "fp": fp, "tn": tn, "localisation_misses": loc}
    for cam in d["cams"]:
        cr = [r for r in rows if r["cam"] == cam]
        out[f"cam_{cam}"] = {"frames": len(cr), "gun_frames": sum(r["label"] == "firearm" for r in cr)}
    return out


def perf(S):
    P = S["perf"]["per_clip"]
    if not P:
        return
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.2))
    keys = [("fps_analysis", "YOLOv8s + ByteTrack\n(5 fps sampled)"), ("fps_x3d", "X3D-M fight"),
            ("fps_firearm", "PAWS firearm"), ("fps_end_to_end", "End to end\n(upload to all results)")]
    data = [[p[k] for p in P if p.get(k)] for k, _ in keys]
    bp = a1.boxplot(data, patch_artist=True, widths=0.5, medianprops={"color": INK})
    for b in bp["boxes"]:
        b.set_facecolor(BLUE)
        b.set_alpha(0.8)
    a1.set_xticks(range(1, len(keys) + 1), [l for _, l in keys], fontsize=7)
    a1.set_yscale("log")
    a1.set_ylabel("source-video frames per second (log scale)")
    for i, d in enumerate(data, 1):
        if d:
            a1.text(i, np.median(d), f" {np.median(d):.0f}", fontsize=7, va="bottom", color=INK)
    a1.set_title("Processing throughput per stage (per clip)", fontsize=9, loc="left", color=INK)
    dur = [p["duration_s"] for p in P]
    for k, col, lab in (("analyse_recording", BLUE, "detection + tracking"), ("x3d_analyse", ORANGE, "fight (X3D-M)"),
                        ("weapon_analyse", AQUA, "firearm (PAWS)")):
        a2.scatter(dur, [p["latency_s"].get(k, np.nan) for p in P], s=14, color=col, label=lab, edgecolor=SURF, linewidth=0.8)
    a2.scatter(dur, [p["wall_s"] for p in P], s=14, color=YELLOW, label="all results ready", edgecolor=SURF, linewidth=0.8)
    mx = max(dur) * 1.05
    a2.plot([0, mx], [0, mx], color=INK2, lw=0.8, ls="--")
    a2.text(mx * 0.7, mx * 0.74, "real time", fontsize=7, color=INK2, rotation=0)
    a2.set_xlabel("clip duration (s)")
    a2.set_ylabel("seconds from upload to result")
    a2.legend(fontsize=7)
    a2.set_title("Latency: upload to result, by clip length", fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "throughput_latency.png")
    plt.close(fig)

    # CPU / RAM per process (means over clips of per-clip mean / peak)
    procs = ["standard", "x3d_analyse", "weapon_analyse", "theft_analyse", "detection_analysis", "verify_detection"]
    names = {"standard": "detection+tracking\n(standard worker)", "x3d_analyse": "fight\n(X3D-M)", "weapon_analyse": "firearm\n(PAWS)",
             "theft_analyse": "item\nhandling", "detection_analysis": "analyst", "verify_detection": "firearm\nverification"}
    cpu = [np.mean([p["per_process"].get(k, {}).get("cpu_peak", 0) for p in P]) for k in procs]
    rss = [max(p["per_process"].get(k, {}).get("rss_peak_mb", 0) for p in P) for k in procs]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.0))
    a1.bar(range(len(procs)), cpu, color=BLUE, width=0.6)
    for i, v in enumerate(cpu):
        a1.text(i, v + 3, f"{v:.0f}", ha="center", fontsize=7)
    a1.set_xticks(range(len(procs)), [names[k] for k in procs], fontsize=7)
    a1.set_ylabel("CPU % (100 = one core)")
    a1.set_title("Peak CPU per worker, mean over clips", fontsize=9, loc="left", color=INK)
    a2.bar(range(len(procs)), rss, color=ORANGE, width=0.6)
    for i, v in enumerate(rss):
        a2.text(i, v + 15, f"{v:.0f}", ha="center", fontsize=7)
    a2.set_xticks(range(len(procs)), [names[k] for k in procs], fontsize=7)
    a2.set_ylabel("resident memory, MB")
    a2.set_title("Peak RAM per worker, max over clips", fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "cpu_ram.png")
    plt.close(fig)

    # one representative clip's time series: the longest clip
    vid = max(P, key=lambda p: p["duration_s"])["video_id"]
    series = defaultdict(lambda: ([], [], []))
    with open(R / "runs" / f"{vid}.resources.csv") as fh:
        for row in csv.DictReader(fh):
            t, c, m = series[row["process"]]
            t.append(float(row["t"]))
            c.append(float(row["cpu_percent"]))
            m.append(float(row["rss_mb"]))
    t0 = min(min(v[0]) for v in series.values() if v[0])
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 4.2), sharex=True)
    for k, col in (("standard", BLUE), ("x3d_analyse", ORANGE), ("weapon_analyse", AQUA), ("theft_analyse", YELLOW)):
        t, c, m = series[k]
        a1.plot(np.array(t) - t0, c, color=col, lw=1.4, label=names[k].replace("\n", " "))
        a2.plot(np.array(t) - t0, m, color=col, lw=1.4)
    a1.set_ylabel("CPU %")
    a2.set_ylabel("RSS MB")
    a2.set_xlabel("seconds since upload")
    a1.legend(fontsize=7, ncol=4, loc="upper right")
    a1.set_title(f"CPU and memory over time while processing {vid} ({max(P, key=lambda p: p['duration_s'])['duration_s']:.0f} s clip)",
                 fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "cpu_ram_timeseries.png")
    plt.close(fig)


def funnel(S):
    tasks = [t for t in S["tasks"] if S["tasks"][t]["funnel"]["rows"]]
    if not tasks:
        return
    fig, axes = plt.subplots(1, len(tasks), figsize=(10, 2.8), sharey=False)
    if len(tasks) == 1:
        axes = [axes]
    for ax, t in zip(axes, tasks):
        rows = S["tasks"][t]["funnel"]["rows"]
        keys = [k for k in rows[0] if k not in ("video_id", "gt", "outcome")]
        reached = [sum(all(r[k2] for k2 in keys[:i + 1]) for r in rows) for i in range(len(keys))]
        ax.barh(range(len(keys))[::-1], reached, color=BLUE, height=0.6)
        for i, v in enumerate(reached):
            ax.text(v + 0.2, len(keys) - 1 - i, f"{v}/{len(rows)}", va="center", fontsize=7)
        ax.set_yticks(range(len(keys))[::-1], [k.replace("_", " ") for k in keys], fontsize=7)
        ax.set_xlim(0, len(rows) * 1.25)
        ax.set_title(TASK_LABEL[t], fontsize=9, color=INK)
    fig.suptitle("Pipeline funnel: labelled events still alive after each stage", fontsize=10, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(F / "funnel.png")
    plt.close(fig)


def by_category(S):
    cats = sorted({o["category"] for o in S["per_clip_outputs"].values()})
    tasks = ["fight", "firearm", "item", "altercation"]
    m = np.zeros((len(cats), len(tasks)))
    n = Counter(o["category"] for o in S["per_clip_outputs"].values())
    for o in S["per_clip_outputs"].values():
        for j, t in enumerate(tasks):
            m[cats.index(o["category"]), j] += bool(o["pipeline"][t])
    m = m / np.array([n[c] for c in cats])[:, None]
    fig, ax = plt.subplots(figsize=(7, 0.32 * len(cats) + 1.2))
    ax.imshow(m, cmap="Blues", vmin=0, vmax=1, aspect="auto")
    for (i, j), v in np.ndenumerate(m):
        ax.text(j, i, f"{v:.0%}", ha="center", va="center", fontsize=7, color="white" if v > 0.55 else INK)
    ax.set_xticks(range(len(tasks)), [TASK_LABEL[t] for t in tasks], fontsize=7)
    ax.set_yticks(range(len(cats)), [f"{c} (n={n[c]})" for c in cats], fontsize=7)
    ax.grid(False)
    ax.set_title("Share of clips with at least one listed result, by UCF-Crime class", fontsize=9, loc="left", color=INK)
    fig.tight_layout()
    fig.savefig(F / "by_category.png")
    plt.close(fig)


def main():
    F.mkdir(exist_ok=True)
    S = json.load(open(R / "scores.json"))
    prf_bars(S, "clip_level", "prf_clip.png", "Clip level: does the clip get flagged? (model vs what the results page lists)")
    prf_bars(S, "event_level", "prf_event.png", "Event level: is each labelled event found at the right time?")
    confusion(S)
    fpr_fnr(S)
    extra = {"fight_windows": fight_windows(S), "firearm_frames": firearm_frames()}
    perf(S)
    funnel(S)
    by_category(S)
    json.dump(extra, open(R / "figure_stats.json", "w"), indent=1)
    print("figures written", sorted(p.name for p in F.glob("*.png")))


if __name__ == "__main__":
    main()
