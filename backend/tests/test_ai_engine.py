"""ai_engine works independently of the web app/DB. Heuristics tested on synthetic tracks (logic, not accuracy)."""

import numpy as np
import pytest

from ai_engine.events import TrackSample
from ai_engine.events.altercation import AltercationAnalyzer
from ai_engine.events.fall import FallAnalyzer
from ai_engine.events.running import RunningAnalyzer
from ai_engine.events.zones import (LineConfig, LineCrossingAnalyzer, LoiteringAnalyzer, LoiteringConfig,
                                    OccupancyAnalyzer, OccupancyConfig, point_in_polygon)
from ai_engine.video import FrameSampler, parse_creation_time, probe
from tests.conftest import FIXTURES

SHAPE = (720, 1280)


def s(tid, box, t, cls="person"):
    return TrackSample(tid, cls, box, t, int(t * 5), SHAPE)


def test_running_fires_on_sustained_fast_motion_only():
    r = RunningAnalyzer()
    # 80 px per 0.2 s with a 150 px tall box = 2.7 body-heights/s (threshold 1.8)
    fired = [r.update(s(1, (100 + 80 * i, 300, 160 + 80 * i, 450), i * 0.2)) for i in range(12)]
    assert any(e and e.event_type == "running" for e in fired)
    walk = RunningAnalyzer()
    assert not any(walk.update(s(2, (400 + 15 * i * 0.2, 300, 460 + 15 * i * 0.2, 450), i * 0.2)) for i in range(30))
    # cars are never "running"
    assert RunningAnalyzer().update(s(3, (0, 0, 10, 10), 0, "car")) is None


def test_running_ignores_single_jitter_spike():
    r = RunningAnalyzer()
    events = []
    for i in range(20):
        x = 500 + (300 if i == 10 else 0)
        events.append(r.update(s(1, (x, 300, x + 60, 450), i * 0.2)))
    assert not any(events)


def test_fall_requires_upright_to_horizontal_transition():
    f = FallAnalyzer()
    out = []
    for i in range(6):
        out.append(f.update(s(1, (500, 200, 560, 380), i * 0.2)))  # upright 60x180
    for i in range(6, 14):
        out.append(f.update(s(1, (440, 380, 640, 450), i * 0.2)))  # lying 200x70, centroid lower
    assert any(e and e.event_type == "fall" for e in out)
    lying = FallAnalyzer()
    assert not any(lying.update(s(2, (440, 380, 640, 450), i * 0.2)) for i in range(20))


def test_altercation_needs_close_oscillating_relative_motion():
    a = AltercationAnalyzer()
    fired = []
    for i in range(40):
        t = i * 0.2
        d = 45 if i % 2 else -45  # vigorous back-and-forth shoving, 100 px tall boxes
        fired += a.update_frame([s(1, (570 + d, 300, 630 + d, 400), t), s(2, (570 - d, 300, 630 - d, 400), t)])
    assert any(e.event_type == "altercation" for e in fired)
    calm = AltercationAnalyzer()
    out = []
    for i in range(40):  # two people walking together
        t, x = i * 0.2, 300 + i * 6
        out += calm.update_frame([s(1, (x, 300, x + 60, 480), t), s(2, (x + 70, 300, x + 130, 480), t)])
    assert out == []


def test_loitering_line_and_occupancy():
    lo = LoiteringAnalyzer(LoiteringConfig(dwell_seconds=10))
    ev = [lo.update(s(1, (100, 100, 150, 250), t * 0.5)) for t in range(30)]
    assert sum(1 for e in ev if e) == 1  # fires once
    lc = LineCrossingAnalyzer([LineConfig("door", (0.5, 0.0), (0.5, 1.0), "in", "out")])
    out = []
    for i in range(10):
        x = 500 + i * 40
        out += lc.update(s(1, (x, 300, x + 50, 500), i * 0.2))
    assert len(out) == 1 and out[0].measurements["line"] == "door"
    occ = OccupancyAnalyzer(OccupancyConfig(max_people=3, sustain_s=1.0))
    res = [occ.update_frame([s(k, (k * 100, 100, k * 100 + 50, 300), t * 0.5) for k in range(4)], t * 0.5) for t in range(6)]
    assert sum(1 for r in res if r) == 1
    assert point_in_polygon(0.5, 0.5, [(0, 0), (1, 0), (1, 1), (0, 1)])


def test_video_probe_and_time_sampling():
    p = probe(FIXTURES / "cam1_20s.mp4")
    assert p.decodable and p.width == 960 and abs(p.duration_s - 20) < 1
    ts = [t for _, t, _ in FrameSampler(FIXTURES / "cam1_20s.mp4", target_fps=2)]
    assert 38 <= len(ts) <= 42 and all(b > a for a, b in zip(ts, ts[1:]))
    assert parse_creation_time("1970-01-01T00:00:00.000000Z") is None  # DVR default → unknown, not invented
    assert parse_creation_time("2026-11-20T20:00:00Z").year == 2026


def test_appearance_histogram_fallback_is_normalised():
    from ai_engine.appearance import best_pair_similarity, histogram_embedding
    a = histogram_embedding(np.full((128, 64, 3), (0, 0, 255), np.uint8))
    b = histogram_embedding(np.full((128, 64, 3), (255, 0, 0), np.uint8))
    assert abs(np.linalg.norm(a) - 1) < 1e-5
    assert best_pair_similarity([a], [a]) > best_pair_similarity([a], [b])


@pytest.mark.slow
def test_detector_tracker_on_real_footage():
    from ai_engine.analyzer import AnalysisParams, VideoAnalyzer
    from ai_engine.appearance import AppearanceEmbedder
    from ai_engine.detector import YOLODetector
    import os
    det = YOLODetector(os.environ["PIP_YOLO_MODEL"])
    res = VideoAnalyzer(det, AppearanceEmbedder("resnet50")).analyze(str(FIXTURES / "cam1_20s.mp4"),
                                                                       AnalysisParams(sample_fps=5))
    people = [t for t in res.tracks.values() if t.class_name == "person"]
    assert people, "expected people in the test footage"
    for t in people:
        ts = [o.t for o in t.observations]
        assert ts == sorted(ts) and 0 <= ts[0] <= 20.5
        assert all(0 <= o.bbox[0] < o.bbox[2] <= 961 and 0 <= o.bbox[1] < o.bbox[3] <= 541 for o in t.observations)
    with_emb = [t for t in people if t.embeddings]
    assert with_emb and with_emb[0].embeddings[0][1].shape == (2048,)
    assert res.model_info["appearance"]["backend"] == "resnet50-imagenet"
