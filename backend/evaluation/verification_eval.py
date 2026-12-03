"""Offline evaluation of the second-stage FIREARM verification (docs/23). RESEARCH ONLY: research datasets are read
from their own folder and never added to the platform. Uses the platform's own frame rendering, prompt, schema and
validation (app.services.verification) and the local Ollama, so the numbers describe what the platform would do.

The local vision model (gemma4:26b) is used ONLY for firearm verification; there is no fight or item-handling mode.

Labels are fixed before running and nothing is tuned on these results:
  images  Seville Mock Attack held-out cameras 5 and 7 (CC BY-NC, research only). Candidates are PAWS detections
          (crop mode, frame score >= 0.40, linked to a person). A candidate is a TRUE firearm if its box overlaps a
          labelled handgun or rifle (IoU >= 0.1), FALSE if it sits on a frame labelled empty.
  clips   gun-free videos (the two UCF-Crime clips Stealing058_x264.mp4 and Shoplifting005_x264.mp4, read from the
          research folder): every PAWS candidate found on them is a FALSE firearm. Used only here.

python -I evaluation/verification_eval.py --images <Images> --n 30 --clips <Stealing058.mp4> <Shoplifting005.mp4> --out f.json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def ask(category, imgs, frames, model):
    from app.services import verification as V
    text = V.prompt(category, frames)
    t0 = time.time()
    try:
        raw, _ = V._ask(model, text, [base64.b64encode(V.jpeg(i)).decode() for i in imgs], category, 600)
        try:
            r = V.validate(category, raw, frames)
        except V.InvalidResponse:
            raw, _ = V._ask(model, text + "\n\nReturn ONLY the JSON object.", [base64.b64encode(V.jpeg(i)).decode() for i in imgs], category, 600)
            r = V.validate(category, raw, frames)
        return {"outcome": r["outcome"], "model_outcome": r["model_outcome"], "explanation": r["explanation"][:300],
                "observations": {k: v for k, v in r["observations"].items() if not isinstance(v, dict)},
                "limitations": r["limitations"],
                "supporting": r["supporting_frames"], "seconds": round(time.time() - t0, 1)}
    except Exception as e:  # noqa: BLE001
        return {"outcome": "verification_failed", "error": f"{type(e).__name__}: {e}"[:200], "seconds": round(time.time() - t0, 1)}


def summarise(rows, positive_key="label"):
    out = {}
    for lab in ("positive", "negative"):
        rs = [r for r in rows if r[positive_key] == lab]
        c = {}
        for r in rs:
            c[r["outcome"]] = c.get(r["outcome"], 0) + 1
        out[lab] = {"n": len(rs), **c}
    p, n = out["positive"], out["negative"]
    pn, nn = max(p["n"], 1), max(n["n"], 1)
    unc = ("uncertain", "insufficient_evidence")
    out["false_acceptance_rate"] = round(n.get("corroborated", 0) / nn, 3)       # wrong detections called corroborated
    out["false_rejection_rate"] = round(p.get("not_supported", 0) / pn, 3)       # real incidents called not supported
    out["true_acceptance_rate"] = round(p.get("corroborated", 0) / pn, 3)
    out["true_rejection_rate"] = round(n.get("not_supported", 0) / nn, 3)
    out["uncertain_rate"] = round(sum(r["outcome"] in unc for r in rows) / max(len(rows), 1), 3)
    out["failed"] = sum(r["outcome"] == "verification_failed" for r in rows)
    secs = sorted(r["seconds"] for r in rows)
    out["median_seconds"] = secs[len(secs) // 2] if secs else None
    # agreement: corroborated on positives + not_supported on negatives, over decided (non-uncertain) answers
    decided = [r for r in rows if r["outcome"] in ("corroborated", "not_supported")]
    agree = sum((r["outcome"] == "corroborated") == (r[positive_key] == "positive") for r in decided)
    out["agreement_on_decided"] = round(agree / len(decided), 3) if decided else None
    out["decided"] = len(decided)
    return out


# ---------------------------------------------------------------- firearm
def firearm(a, model):
    import cv2
    from ultralytics import YOLO

    from app.config import get_settings
    from app.services.detectors import weapon
    from evaluation.weapon_check import load
    from ai_engine.detector import best_device
    s = get_settings()
    dev = best_device(s.yolo_device)
    people_model = YOLO(str(weapon._abs(s.yolo_model)))
    gun, _ = weapon.load_model()
    frames = load(a.images, ["Cam5", "Cam7"]) if a.images else []
    rnd = random.Random(7)
    rnd.shuffle(frames)
    cfg = {**weapon.CONFIG, "conf": 0.40}
    pos, neg = [], []
    for img, kind, gt in frames:
        if len(pos) >= a.n and len(neg) >= a.n:
            break
        f = cv2.imread(img)
        p = people_model(f, classes=[0], conf=0.40, device=dev, verbose=False)[0]
        people = [(i, [float(v) for v in b]) for i, b in enumerate(p.boxes.xyxy.cpu().numpy())]
        for d in weapon.frame_detections(gun, dev, f, people, cfg):
            hit = any(weapon._iou(d["box"], g) >= 0.1 for g in gt)
            if kind == "firearm" and hit and len(pos) < a.n:
                pos.append((img, d, dict(people)[d["person"]]))
            elif kind == "empty" and len(neg) < a.n:
                neg.append((img, d, dict(people)[d["person"]]))
            break                                               # one candidate per frame
    rows = []
    for label, cands in (("positive", pos), ("negative", neg)):
        for img, d, pbox in cands:
            m = re.match(r"(.*_frame_)(\d+)\.jpg$", img)
            seq = [f"{m.group(1)}{int(m.group(2)) + k}.jpg" for k in (-1, 0, 1)]
            seq = [(x, cv2.imread(x), "peak" if x == img else ("before" if x < img else "after")) for x in seq if os.path.exists(x)]
            r = {"label": label, "source": "mock_attack", "score": round(d["conf"], 3), "image": os.path.basename(img),
                 **_check(seq, cv2.imread(img), pbox, d, model)}
            rows.append(r)
            print(json.dumps(r), flush=True)
    for path in a.clips or []:
        rows += _clip_negatives(path, people_model, gun, dev, cfg, model, a.step)
    res = {"rows": rows, "all": summarise(rows),
           "score_at_least_0.77": summarise([r for r in rows if r["score"] >= 0.77]),
           "mock_attack": summarise([r for r in rows if r["source"] == "mock_attack"]),
           "clips": summarise([r for r in rows if r["source"] != "mock_attack"])}
    return res


def _check(seq, peak_img, pbox, d, model):
    """Frames before/at/after the candidate plus a close-up, numbered and outlined exactly as the platform does."""
    from app.services import verification as V
    outl = [{"role": "person", "box": pbox}, {"role": "weapon", "box": d["box"]}]
    spec, imgs = [], []
    for _, fr, role in seq:
        spec.append({"t": 0.0, "role": role, "kind": "frame", "crop": None, "outlines": outl})
        imgs.append(_draw(fr.copy(), outl, None))
    H, W = peak_img.shape[:2]
    xs, ys = [pbox[0], pbox[2], d["box"][0], d["box"][2]], [pbox[1], pbox[3], d["box"][1], d["box"][3]]
    crop = V._square(min(xs), min(ys), max(xs), max(ys), W, H, 1.4)
    spec.append({"t": 0.0, "role": "peak", "kind": "close-up", "crop": crop, "outlines": outl})
    imgs.append(_draw(peak_img.copy(), outl, crop))
    order = sorted(range(len(spec)), key=lambda i: (["before", "peak", "after"].index(spec[i]["role"]), spec[i]["kind"] != "frame"))
    spec, imgs = [spec[i] for i in order], [imgs[i] for i in order]
    for n, sp in enumerate(spec, 1):
        sp["n"] = n
    return ask("firearm", imgs, spec, model)


def _clip_negatives(path, people_model, gun, dev, cfg, model, step):
    """Every PAWS candidate on a gun-free clip is a false firearm: sample a frame every `step` seconds, keep the
    best-scoring candidate per sampled frame, and verify it with the frames 0.5 s before and after."""
    import cv2

    from app.services.detectors import weapon
    cap = cv2.VideoCapture(path)
    fps = cap.get(5) or 25.0
    dur = cap.get(7) / fps

    def grab(t):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, min(t, dur - 0.05)) * 1000)
        ok, fr = cap.read()
        return fr if ok else None

    rows, t = [], 0.0
    while t < dur:
        f = grab(t)
        if f is not None:
            p = people_model(f, classes=[0], conf=0.40, device=dev, verbose=False)[0]
            people = [(i, [float(v) for v in b]) for i, b in enumerate(p.boxes.xyxy.cpu().numpy())]
            ds = sorted(weapon.frame_detections(gun, dev, f, people, cfg), key=lambda d: -d["conf"])
            if ds:
                d = ds[0]
                seq = [(t + k, grab(t + k), role) for k, role in ((-0.5, "before"), (0.0, "peak"), (0.5, "after"))]
                seq = [x for x in seq if x[1] is not None]
                r = {"label": "negative", "source": os.path.basename(path), "score": round(d["conf"], 3), "t": round(t, 1),
                     **_check(seq, f, dict(people)[d["person"]], d, model)}
                rows.append(r)
                print(json.dumps(r), flush=True)
        t += step
    cap.release()
    return rows


def _draw(img, outlines, crop):
    import cv2

    from app.services import verification as V
    for o in outlines:
        x1, y1, x2, y2 = (int(v) for v in o["box"])
        cv2.rectangle(img, (x1, y1), (x2, y2), V.WEAPON if o["role"] == "weapon" else V.PERSON, 3)
    if crop:
        x1, y1, x2, y2 = crop
        img = img[y1:y2, x1:x2]
    side = 448 if crop else 768
    h, w = img.shape[:2]
    sc = side / max(w, h)
    return cv2.resize(img, (max(1, int(w * sc)), max(1, int(h * sc))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", help="Mock Attack Images folder (optional)")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--clips", nargs="*", help="gun-free videos: every PAWS candidate on them is a false firearm")
    ap.add_argument("--step", type=float, default=1.0, help="seconds between sampled frames on --clips")
    ap.add_argument("--model", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    from app.config import get_settings
    model = a.model or get_settings().analyst_vision_model
    res = firearm(a, model)
    res["model"] = model
    json.dump(res, open(a.out, "w"), indent=1)
    print("SUMMARY", json.dumps({k: v for k, v in res.items() if k != "rows"}))


if __name__ == "__main__":
    main()
