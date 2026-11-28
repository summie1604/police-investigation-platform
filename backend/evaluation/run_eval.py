"""AI accuracy evaluation runner.

    python -m evaluation.run_eval --manifest /secure/eval/manifest.json --split dev  --out results/
    python -m evaluation.run_eval --manifest /secure/eval/manifest.json --split test --frozen evaluation/frozen_config.json --out results/

Rules enforced here (docs/07-ai-evaluation-framework.md):
- The test split can only be evaluated with a frozen config whose model-weight hashes and thresholds
  match what is actually loaded; any mismatch aborts.
- Every test-split run is appended to results/test_ledger.jsonl (who, when, config hash, git commit),
  so repeated looks at the test set are visible in review.
- Videos and annotation files are checked against the SHA-256 values in the manifest before use.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from evaluation.metrics import Breakdown, Counts, match_events, match_frame, reid_metrics


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path, split: str) -> list[dict]:
    m = json.loads(path.read_text())
    base = path.parent
    items = [v for v in m["videos"] if v["split"] == split]
    if not items:
        sys.exit(f"no videos in split {split!r}")
    for v in items:
        for key, hkey in (("video", "video_sha256"), ("annotation", "annotation_sha256")):
            p = (base / v[key]).resolve()
            if sha256(p) != v[hkey]:
                sys.exit(f"hash mismatch for {p} — manifest and files disagree; refusing to evaluate")
            v[f"_{key}_path"] = p
    return items


def current_config(args) -> dict:
    from ai_engine.analyzer import AnalysisParams
    from ai_engine.events.altercation import AltercationConfig
    from ai_engine.events.fall import FallConfig
    from ai_engine.events.running import RunningConfig
    from dataclasses import asdict
    return {
        "detector_weights_sha256": sha256(Path(args.weights)), "detector_confidence": args.conf,
        "appearance_backend": args.appearance, "sample_fps": args.sample_fps,
        "running": asdict(RunningConfig()), "fall": asdict(FallConfig()), "altercation": asdict(AltercationConfig()),
        "loitering_seconds": args.loitering_seconds, "analysis_defaults": asdict(AnalysisParams()),
    }


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()


def git_commit() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return None


def evaluate_detection(det, video: dict, ann: dict, bd: Breakdown, classes: set[str]) -> None:
    import cv2
    cap = cv2.VideoCapture(str(video["_video_path"]))
    try:
        for fr in ann["frames"]:
            cap.set(cv2.CAP_PROP_POS_FRAMES, fr["frame"])
            ok, img = cap.read()
            if not ok:
                continue
            preds = det.detect(img)
            for cls in classes:
                gt = [b["bbox"] for b in fr["boxes"] if b["class"] == cls]
                pr = [(d.bbox, d.confidence) for d in preds if d.class_name == cls]
                bd.add("detection", cls, video["camera"], match_frame(gt, pr, 0.5, fr.get("ignore")))
    finally:
        cap.release()


def label_tracks(result, ann: dict) -> dict[int, str]:
    """Assign each predicted track the majority ground-truth identity of the boxes it overlaps (IoU ≥ 0.5)."""
    from collections import Counter

    from evaluation.metrics import iou
    by_frame = {fr["frame"]: fr for fr in ann["frames"]}
    votes: dict[int, Counter] = {}
    for tid, tr in result.tracks.items():
        for o in tr.observations:
            fr = by_frame.get(o.frame_number)
            if not fr:
                continue
            best = max((b for b in fr["boxes"] if b.get("identity")), key=lambda b: iou(o.bbox, b["bbox"]), default=None)
            if best and iou(o.bbox, best["bbox"]) >= 0.5:
                votes.setdefault(tid, Counter())[best["identity"]] += 1
    return {tid: c.most_common(1)[0][0] for tid, c in votes.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--frozen", type=Path, help="frozen config JSON (required for --split test)")
    ap.add_argument("--weights", default="models/yolov8m.pt")
    ap.add_argument("--conf", type=float, default=0.40)
    ap.add_argument("--appearance", default="resnet50")
    ap.add_argument("--sample-fps", type=float, default=5.0)
    ap.add_argument("--loitering-seconds", type=float, default=60.0)
    ap.add_argument("--classes", default="person,car,motorcycle,bicycle,bus,truck")
    ap.add_argument("--out", type=Path, default=Path("results"))
    args = ap.parse_args()

    cfg = current_config(args)
    chash = config_hash(cfg)
    if args.split == "test":
        if not args.frozen:
            sys.exit("--split test requires --frozen <config>; tune only on the dev split")
        frozen = json.loads(args.frozen.read_text())
        if config_hash(frozen) != chash:
            diff = sorted(k for k in set(frozen) | set(cfg) if frozen.get(k) != cfg.get(k))
            sys.exit(f"loaded configuration differs from the frozen config in: {diff}. Refusing to run on test.")

    from ai_engine.analyzer import AnalysisParams, VideoAnalyzer
    from ai_engine.appearance import AppearanceEmbedder, best_pair_similarity
    from ai_engine.detector import YOLODetector
    det = YOLODetector(args.weights, args.conf)
    emb = AppearanceEmbedder(args.appearance)
    analyzer = VideoAnalyzer(det, emb)
    classes = set(args.classes.split(","))

    videos = load_manifest(args.manifest, args.split)
    bd = Breakdown()
    hours_by_camera: dict[str, float] = {}
    labelled_tracks = []  # (camera, video, identity, embeddings)
    for v in videos:
        ann = json.loads(v["_annotation_path"].read_text())
        evaluate_detection(det, v, ann, bd, classes)
        result = analyzer.analyze(str(v["_video_path"]), AnalysisParams(
            sample_fps=args.sample_fps, events=("running", "fall", "altercation", "loitering"),
            loitering_seconds=args.loitering_seconds))
        dur_h = (ann.get("duration_s") or 0) / 3600
        hours_by_camera[v["camera"]] = hours_by_camera.get(v["camera"], 0) + dur_h
        if ann.get("events_complete"):
            for et in ("running", "fall", "altercation", "loitering"):
                gt = [(e["start"], e["end"]) for e in ann.get("events", []) if e["type"] == et]
                pr = [(e.start_t, e.end_t) for e in result.events if e.event_type == et]
                bd.add("event", et, v["camera"], match_events(gt, pr))
        ids = label_tracks(result, ann)
        for tid, ident in ids.items():
            tr = result.tracks[tid]
            if tr.class_name == "person" and tr.embeddings:
                labelled_tracks.append((v["camera"], v["video"], ident, [e for _, e in tr.embeddings]))

    queries = []
    for i, (cam, vid, ident, vecs) in enumerate(labelled_tracks):
        gallery = [(g_ident, best_pair_similarity(vecs, g_vecs)) for j, (g_cam, g_vid, g_ident, g_vecs)
                   in enumerate(labelled_tracks) if j != i and g_vid != vid]
        gallery.sort(key=lambda x: -x[1])
        queries.append({"query_identity": ident, "ranked_identities": [g for g, _ in gallery],
                        "scores": [s for _, s in gallery], "gallery_positives": sum(1 for g, _ in gallery if g == ident)})

    rows = bd.report()
    for r in rows:
        if r["task"] == "event":
            hours = sum(hours_by_camera.values()) if r["camera"] == "*" else hours_by_camera.get(r["camera"], 0)
            r["false_positives_per_hour"] = round(r["fp"] / hours, 2) if hours else None
    report = {
        "split": args.split, "created_at": datetime.now(timezone.utc).isoformat(), "git_commit": git_commit(),
        "config_hash": chash, "config": cfg, "manifest_sha256": sha256(args.manifest),
        "videos": [{"video": v["video"], "camera": v["camera"]} for v in videos],
        "detection_and_events": rows, "reid": reid_metrics(queries),
    }
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"eval_{args.split}_{report['created_at'][:19].replace(':', '')}.json"
    out.write_text(json.dumps(report, indent=2))
    if args.split == "test":
        with open(args.out / "test_ledger.jsonl", "a") as f:
            f.write(json.dumps({"at": report["created_at"], "user": getpass.getuser(), "config_hash": chash,
                                "git_commit": report["git_commit"], "result_file": out.name}) + "\n")
    print(f"wrote {out}")
    overall = [r for r in rows if r["label"] == "*" and r["camera"] == "*"]
    for r in overall:
        print(f"{r['task']:10s} P={r['precision']} R={r['recall']} F1={r['f1']} TP={r['tp']} FP={r['fp']} FN={r['fn']}")
    print("reid", {k: report["reid"][k] for k in ("queries_with_positives", "rank1", "rank5", "mAP")})


if __name__ == "__main__":
    main()


__all__ = ["main", "Counts"]
