"""Fight-detection evaluation workflow: scoring helpers and the anti-leakage guards (no models run)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from evaluation import altercation_compare as ac

YOLO = str(Path(__file__).parent.parent / "models" / "yolov8n.pt")


def test_union_latency_and_window_labelling():
    assert ac.union_intervals([(0, 2), (10, 12)], [(1, 3), (20, 21)]) == [(0, 3), (10, 12), (20, 21)]
    gt = [(10.0, 20.0), (50.0, 55.0)]
    assert ac.latencies(gt, [(11.5, 13.0), (9.0, 10.5), (70, 71)]) == [-1.0]  # earliest matching start; 2nd event missed
    wins = [(10.0, 12.5, 0.9), (19.0, 21.5, 0.8), (30.0, 32.5, 0.2)]
    inside, outside = ac.label_windows(wins, gt)
    assert inside == [0.9] and outside == [0.2]  # the window straddling the end (40 % inside) is excluded


def test_auc_and_histogram():
    assert ac.roc_auc([0.9, 0.8], [0.1, 0.2]) == 1.0
    assert ac.roc_auc([0.5], [0.5]) == 0.5
    assert ac.roc_auc([], [0.1]) is None
    assert ac.histogram([0.0, 0.05, 0.95, 1.0]) == [2, 0, 0, 0, 0, 0, 0, 0, 0, 2]


def _manifest(tmp_path: Path, **video_extra) -> Path:
    vid, ann = tmp_path / "v.mp4", tmp_path / "v.json"
    vid.write_bytes(b"not really a video")
    ann.write_text(json.dumps({"events_complete": True, "events": [], "duration_s": 1}))
    h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    m = tmp_path / "manifest.json"
    m.write_text(json.dumps({"videos": [{"video": "v.mp4", "annotation": "v.json", "video_sha256": h(vid),
                                         "annotation_sha256": h(ann), "camera": "cam-A", "split": "test", **video_extra}]}))
    return m


def _frozen(tmp_path: Path) -> Path:
    import argparse
    args = argparse.Namespace(weights=YOLO, conf=0.40, sample_fps=5.0)
    f = tmp_path / "frozen.json"
    f.write_text(json.dumps(ac.current_config(args)))
    return f


def test_test_split_requires_frozen_config(tmp_path):
    with pytest.raises(SystemExit, match="requires --frozen"):
        ac.main(["--manifest", str(_manifest(tmp_path)), "--split", "test", "--weights", YOLO])


def test_test_split_refuses_changed_settings(tmp_path):
    with pytest.raises(SystemExit, match="differs from the frozen config"):
        ac.main(["--manifest", str(_manifest(tmp_path)), "--split", "test", "--weights", YOLO,
                 "--frozen", str(_frozen(tmp_path)), "--conf", "0.5"])


def test_exploratory_footage_is_refused_in_test(tmp_path):
    with pytest.raises(SystemExit, match="exploratory"):
        ac.main(["--manifest", str(_manifest(tmp_path, exploratory=True)), "--split", "test", "--weights", YOLO,
                 "--frozen", str(_frozen(tmp_path))])


def test_pune_hash_is_permanently_dev_only(tmp_path, monkeypatch):
    assert "5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579" in ac.DEV_ONLY_SHA256
    m = _manifest(tmp_path)
    vh = json.loads(m.read_text())["videos"][0]["video_sha256"]
    monkeypatch.setitem(ac.DEV_ONLY_SHA256, vh, "stand-in for the Pune video")
    with pytest.raises(SystemExit, match="development/exploratory footage"):
        ac.main(["--manifest", str(m), "--split", "test", "--weights", YOLO, "--frozen", str(_frozen(tmp_path))])
