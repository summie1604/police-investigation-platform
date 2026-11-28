"""Evaluation scoring is verified against hand-computed answers (the scorer must be right before any number is trusted)."""

import json
import subprocess
import sys
from pathlib import Path

from evaluation.metrics import Breakdown, Counts, iou, match_events, match_frame, reid_metrics, temporal_iou, wilson


def test_counts_precision_recall_f1():
    c = Counts(tp=8, fp=2, fn=4)
    assert c.precision == 0.8 and abs(c.recall - 8 / 12) < 1e-9
    assert abs(c.f1 - 2 * 0.8 * (8 / 12) / (0.8 + 8 / 12)) < 1e-9
    assert Counts().precision is None and Counts().recall is None  # undefined, not 0 or 1
    lo, hi = wilson(8, 10)
    assert lo < 0.8 < hi and 0.44 < lo < 0.5  # small n → wide interval


def test_detection_matching_one_to_one_and_ignore_regions():
    gt = [[0, 0, 10, 10], [20, 20, 30, 30]]
    pred = [([0, 0, 10, 10], 0.9), ([1, 1, 10, 10], 0.8), ([50, 50, 60, 60], 0.7), ([100, 0, 110, 10], 0.6)]
    c = match_frame(gt, pred, 0.5, ignore=[[95, 0, 120, 20]])
    # duplicate on the first person = FP; second person missed = FN; box in ignore region not counted
    assert (c.tp, c.fp, c.fn) == (1, 2, 1)
    assert abs(iou([0, 0, 10, 10], [5, 0, 15, 10]) - 1 / 3) < 1e-9


def test_event_matching_temporal():
    gt = [(10.0, 14.0), (100.0, 103.0)]
    pred = [(11.0, 12.0), (11.5, 13.0), (200.0, 201.0)]
    c = match_events(gt, pred)
    assert (c.tp, c.fp, c.fn) == (1, 2, 1)  # repeated alert on the same incident is a false positive
    assert temporal_iou((0, 10), (5, 15)) == 5 / 15


def test_reid_cmc_map_and_thresholds():
    q = [{"query_identity": "A", "ranked_identities": ["B", "A", "A"], "scores": [0.9, 0.8, 0.4], "gallery_positives": 2},
         {"query_identity": "C", "ranked_identities": ["C", "B"], "scores": [0.95, 0.3], "gallery_positives": 1},
         {"query_identity": "D", "ranked_identities": ["B"], "scores": [0.7], "gallery_positives": 0}]
    m = reid_metrics(q)
    assert m["queries_with_positives"] == 2
    assert m["rank1"] == 0.5 and m["rank5"] == 1.0
    # AP(A) = (1/2 + 2/3)/2 = 0.5833, AP(C) = 1 → mAP = 0.7917
    assert abs(m["mAP"] - 0.7917) < 1e-4
    t = m["at_threshold"]["0.7"]
    assert (t["tp"], t["fp"], t["fn"]) == (2, 2, 1)


def test_breakdown_per_camera_and_overall():
    bd = Breakdown()
    bd.add("detection", "person", "cam1", Counts(5, 1, 2))
    bd.add("detection", "person", "cam2", Counts(3, 3, 0))
    rows = {(r["label"], r["camera"]): r for r in bd.report()}
    assert rows[("person", "cam1")]["tp"] == 5 and rows[("person", "*")]["tp"] == 8
    assert rows[("*", "*")]["fp"] == 4 and rows[("person", "cam2")]["precision"] == 0.5


def test_test_split_refused_without_frozen_config(tmp_path):
    (tmp_path / "m.json").write_text(json.dumps({"videos": []}))
    r = subprocess.run([sys.executable, "-m", "evaluation.run_eval", "--manifest", str(tmp_path / "m.json"),
                        "--split", "test", "--weights", str(Path(__file__).parents[1] / "models" / "yolov8n.pt")],
                       capture_output=True, text=True, cwd=Path(__file__).parents[1])
    assert r.returncode != 0 and "requires --frozen" in r.stderr
