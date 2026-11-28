"""Scoring functions for the AI accuracy evaluation (see docs/07-ai-evaluation-framework.md).

Pure functions over plain data, so they can be unit-tested against hand-computed answers and reused
by any runner. No model code here: the scorer never sees or influences the model.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import asdict, dataclass, field


# ---------------------------------------------------------------- counts → rates
@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: "Counts") -> "Counts":
        return Counts(self.tp + other.tp, self.fp + other.fp, self.fn + other.fn)

    @property
    def precision(self) -> float | None:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else None

    @property
    def recall(self) -> float | None:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else None

    @property
    def f1(self) -> float | None:
        p, r = self.precision, self.recall
        if p is None or r is None or p + r == 0:
            return None if p is None or r is None else 0.0
        return 2 * p * r / (p + r)

    def report(self) -> dict:
        return {**asdict(self), "precision": _r(self.precision), "recall": _r(self.recall), "f1": _r(self.f1),
                "precision_ci95": wilson(self.tp, self.tp + self.fp), "recall_ci95": wilson(self.tp, self.tp + self.fn)}


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def wilson(successes: int, n: int, z: float = 1.96) -> list[float] | None:
    """95% Wilson score interval — honest uncertainty for small labelled sets."""
    if n == 0:
        return None
    p = successes / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


# ---------------------------------------------------------------- detection
def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def match_frame(gt: list[list[float]], pred: list[tuple[list[float], float]], iou_thr: float = 0.5,
                ignore: list[list[float]] | None = None) -> Counts:
    """Greedy one-to-one matching by descending confidence (PASCAL VOC style).

    Predictions mostly inside an annotated `ignore` region (e.g. a reflective window, a poster) are
    discarded rather than counted as false positives.
    """
    ignore = ignore or []
    pred = sorted(pred, key=lambda p: -p[1])
    used = set()
    c = Counts()
    for box, _conf in pred:
        best, best_i = 0.0, -1
        for i, g in enumerate(gt):
            if i not in used and (v := iou(box, g)) > best:
                best, best_i = v, i
        if best >= iou_thr:
            used.add(best_i)
            c.tp += 1
        elif any(_inside(box, ig) >= 0.5 for ig in ignore):
            continue
        else:
            c.fp += 1
    c.fn = len(gt) - len(used)
    return c


def _inside(box, region) -> float:
    ix = max(0.0, min(box[2], region[2]) - max(box[0], region[0]))
    iy = max(0.0, min(box[3], region[3]) - max(box[1], region[1]))
    area = (box[2] - box[0]) * (box[3] - box[1])
    return ix * iy / area if area > 0 else 0.0


# ---------------------------------------------------------------- events (temporal)
def temporal_iou(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    if union <= 0:  # two instants
        return 1.0 if a[0] == b[0] else 0.0
    return inter / union


def match_events(gt: list[tuple[float, float]], pred: list[tuple[float, float]], tolerance_s: float = 2.0,
                 min_tiou: float = 0.1) -> Counts:
    """A predicted event matches an unmatched ground-truth interval of the same type if their temporal IoU
    ≥ min_tiou or their starts are within tolerance_s. Each GT interval can be matched once; extra
    detections of the same incident count as false positives (they cost reviewer time)."""
    used = set()
    c = Counts()
    for p in sorted(pred):
        hit = None
        for i, g in enumerate(gt):
            if i in used:
                continue
            if temporal_iou(p, g) >= min_tiou or abs(p[0] - g[0]) <= tolerance_s:
                hit = i
                break
        if hit is None:
            c.fp += 1
        else:
            used.add(hit)
            c.tp += 1
    c.fn = len(gt) - len(used)
    return c


# ---------------------------------------------------------------- re-identification
def reid_metrics(queries: list[dict], ranks_k=(1, 5, 10)) -> dict:
    """Each query: {"query_identity": str, "ranked_identities": [identity of candidate 1, 2, ...],
    "scores": [...], "gallery_positives": int} — candidates come only from OTHER cameras/recordings.

    Returns CMC rank-k accuracy, mAP and precision/recall of the decision "score >= t" for thresholds.
    Queries whose identity has no positive in the gallery are excluded from CMC/mAP (reported separately)."""
    valid = [q for q in queries if q["gallery_positives"] > 0]
    out: dict = {"queries": len(queries), "queries_with_positives": len(valid)}
    for k in ranks_k:
        hits = sum(1 for q in valid if q["query_identity"] in q["ranked_identities"][:k])
        out[f"rank{k}"] = _r(hits / len(valid)) if valid else None
        out[f"rank{k}_ci95"] = wilson(hits, len(valid))
    aps = []
    for q in valid:
        hits, precs = 0, []
        for i, ident in enumerate(q["ranked_identities"], 1):
            if ident == q["query_identity"]:
                hits += 1
                precs.append(hits / i)
        aps.append(sum(precs) / q["gallery_positives"])
    out["mAP"] = _r(sum(aps) / len(aps)) if aps else None
    thresholds = {}
    for t in (0.5, 0.6, 0.7, 0.8, 0.9):
        c = Counts()
        for q in queries:
            for ident, s in zip(q["ranked_identities"], q["scores"]):
                same = ident == q["query_identity"]
                if s >= t:
                    c.tp += same
                    c.fp += not same
            c.fn += max(0, q["gallery_positives"] - sum(1 for i, s in zip(q["ranked_identities"], q["scores"])
                                                         if s >= t and i == q["query_identity"]))
        thresholds[str(t)] = c.report()
    out["at_threshold"] = thresholds
    return out


# ---------------------------------------------------------------- aggregation
@dataclass
class Breakdown:
    """Accumulates Counts by (task, class/type, camera)."""
    data: dict = field(default_factory=lambda: defaultdict(Counts))

    def add(self, task: str, label: str, camera: str, c: Counts) -> None:
        for key in ((task, label, camera), (task, label, "*"), (task, "*", camera), (task, "*", "*")):
            self.data[key] = self.data[key].add(c)

    def report(self) -> list[dict]:
        rows = []
        for (task, label, camera), c in sorted(self.data.items()):
            rows.append({"task": task, "label": label, "camera": camera, **c.report()})
        return rows
