"""EXPERIMENTAL X3D-M: reproduction of the ORIGINAL hotel-demo pipeline (docs/17, docs/18).

These run the model in the isolated interpreter (.venv-x3d), exactly as the platform worker does. Skipped (not
faked) when the isolated environment, weights or test videos are not present. Videos are never committed.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).parent.parent
PY = BACKEND / ".venv-x3d" / "bin" / "python"
WEIGHTS = BACKEND / "models" / "x3d_m" / "x3d_m_best.pt"
SCRIPT = BACKEND / "ai_engine" / "action" / "x3d_infer.py"
REF = json.loads((Path(__file__).parent / "fixtures" / "x3d_video171_reference.json").read_text())
VIDEO171 = Path(os.environ.get("PIP_TEST_VIDEO171", Path.home() / "Downloads" / "video171.mp4"))
PUNE = Path(os.environ.get("PIP_TEST_PUNE_VIDEO", Path.home() / "Downloads" /
                           "CCTV Footage Of A Street Fight In Pune Maharastra - Pandurang Waghole (1080p).mp4"))
PUNE_SHA = "5d1dfd050cfc5427c1a7040c0d560bc014601c339802c188e0dbdf0301c41579"
ORIGINAL_PREDICT = Path.home() / "Desktop" / "x3d-m-violence-model" / "predict.py"
TOLERANCE = 0.05  # documented in docs/17 §9 / docs/18

needs_env = pytest.mark.skipif(not (PY.exists() and WEIGHTS.is_file()), reason="isolated X3D-M environment/weights absent")


def _iso(code: str) -> str:
    """Run a snippet in the isolated interpreter with x3d_infer importable."""
    r = subprocess.run([str(PY), "-I", "-B", "-W", "ignore", "-c", f"import sys; sys.path.insert(0, {str(SCRIPT.parent)!r})\n" + code],
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    return r.stdout


def _run(video: Path) -> tuple[dict, list[dict]]:
    r = subprocess.run([str(PY), "-I", "-B", "-W", "ignore", str(SCRIPT), "--weights", str(WEIGHTS), "--video", str(video)],
                       capture_output=True, text=True, timeout=1800)
    msgs = [json.loads(line) for line in r.stdout.splitlines() if line.startswith("{")]
    assert r.returncode == 0 and msgs[-1]["type"] == "done", msgs[-1:]
    return msgs[0], [m for m in msgs if m["type"] == "window"]


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- environment and contract
@needs_env
def test_isolated_environment_is_pinned_to_the_original_versions():
    v = json.loads(_iso("import torch, cv2, numpy, json; print(json.dumps([torch.__version__, cv2.__version__, numpy.__version__]))"))
    assert v == ["2.14.1", "5.0.0", "2.5.4"]
    # and the platform interpreter is NOT polluted with it
    import importlib.util
    assert importlib.util.find_spec("pytorchvideo") is None


@needs_env
def test_wrong_weights_are_refused(tmp_path):
    fake = tmp_path / "x.pt"
    fake.write_bytes(b"not the checkpoint")
    r = subprocess.run([str(PY), "-I", "-B", str(SCRIPT), "--weights", str(fake), "--video", "/nonexistent.mp4"],
                       capture_output=True, text=True, timeout=300)
    err = json.loads(r.stdout.strip().splitlines()[-1])
    assert r.returncode == 2 and err["type"] == "error" and "not the approved" in err["error"]


@needs_env
def test_model_contract_labels_and_tensor_shape():
    out = json.loads(_iso(f"""
import json, numpy as np, torch, x3d_infer as x
m = x.load_model({str(WEIGHTS)!r}, 'cpu')
frames = [np.random.default_rng(i).integers(0, 255, (224, 224, 3), dtype=np.uint8) for i in range(32)]
t = x.preprocess(frames)
with torch.no_grad():
    o = m(t)
print(json.dumps({{"shape": list(t.shape), "out": list(o.shape), "labels": x.LABELS, "nf": x.NUM_FRAMES, "size": x.SIZE}}))
"""))
    assert out == {"shape": [1, 3, 32, 224, 224], "out": [1, 2], "labels": ["non-violent", "violent"], "nf": 32, "size": 224}


@needs_env
@pytest.mark.skipif(not ORIGINAL_PREDICT.is_file(), reason="original predict.py not on this machine")
def test_preprocessing_is_identical_to_the_original_predict_py():
    diff = float(_iso(f"""
import importlib.util, numpy as np, torch, x3d_infer as x
spec = importlib.util.spec_from_file_location("orig_predict", {str(ORIGINAL_PREDICT)!r}); o = importlib.util.module_from_spec(spec); spec.loader.exec_module(o)
rng = np.random.default_rng(7)
raw = [rng.integers(0, 255, (1080, 1920, 3), dtype=np.uint8) for _ in range(32)]
a = x.preprocess([x.to_model_frame(f) for f in raw])     # platform path: centre-crop view, then preprocess
b = o.preprocess([x.to_model_frame(f) for f in raw])     # original predict.preprocess on the same view
c = o.preprocess(raw)                                    # original standalone path on full frames
print(max(float((a - b).abs().max()), float((a - c).abs().max())))
"""))
    assert diff == 0.0


@needs_env
def test_window_sampling_matches_the_original_fightmonitor_push():
    """Reference: hotel commit 816db79 fight_detection.FightMonitor.push (window 4 s, stride 2 s, 32 frames)."""
    out = json.loads(_iso("""
import json, numpy as np, x3d_infer as x
def reference(fps, seconds, window=4.0, stride=2.0, nf=32):           # transcribed from FightMonitor.push
    step = window / nf; ns = nw = None; times = []; out = []
    for n in range(int(fps * seconds)):
        t = n / fps
        if ns is not None and t < ns: continue
        times = (times + [(t, n)])[-nf:]
        ns = t + step if ns is None else max(ns + step, t)
        if nw is None: nw = t + window
        if len(times) < nf or t < nw: continue
        nw = t + stride
        out.append([round(t - window, 3), round(t, 3), times[0][1], times[-1][1]])
    return out
res = {}
for fps in (25.0, 30.0, 29.97):
    s = x.WindowSampler(); got = []; f = np.zeros((240, 320, 3), np.uint8)
    for n in range(int(fps * 20)):
        j = s.push(f, n / fps, n)
        if j: got.append([round(j["video_time"] - 4.0, 3), round(j["video_time"], 3), j["frame_start"], j["frame_end"]])
    res[str(fps)] = [got == reference(fps, 20), len(got)]
print(json.dumps(res))
"""))
    assert all(ok for ok, _ in out.values()), out
    assert out["25.0"][1] == 8  # windows end at 4, 6, …, 18 s; the last frame is at 19.96 s, so none ends at 20 s


# ---------------------------------------------------------------- score regression on real footage
@needs_env
@pytest.mark.skipif(not VIDEO171.is_file(), reason="video171.mp4 not available (footage is never committed)")
def test_video171_reproduces_the_recorded_original_results():
    assert _sha(VIDEO171) == REF["video_sha256"], "a different video171 file; the regression reference does not apply"
    meta, wins = _run(VIDEO171)
    assert meta["opencv"] == "5.0.0" and meta["torch"] == "2.14.1" and meta["crop"] == "centre"
    ref = REF["windows"]
    assert len(wins) == len(ref) == 54
    assert all(abs(w["start"] - r["start"]) < 1e-6 and abs(w["end"] - r["end"]) < 1e-6 for w, r in zip(wins, ref))
    diffs = [abs(w["p_violent"] - r["p"]) for w, r in zip(wins, ref)]
    assert max(diffs) <= TOLERANCE, f"max |dP| {max(diffs):.4f} exceeds {TOLERANCE}"
    positives = sum(w["p_violent"] >= 0.7 for w in wins)
    assert positives in (37, 38)  # recorded: 38 (one window recorded at 0.726 now scores 0.680, within tolerance)
    from app.services.experimental_x3d import original_episodes
    eps = original_episodes([(w["start"], w["end"], w["p_violent"]) for w in wins])
    assert len(eps) == 1  # the recorded outcome: one alert


@needs_env
@pytest.mark.skipif(not PUNE.is_file(), reason="Pune development video not available")
def test_pune_regression_anchor_development_only():
    """Regression anchor ONLY (development footage; not an accuracy claim): one alert at the onset of confrontation A."""
    assert _sha(PUNE) == PUNE_SHA
    _, wins = _run(PUNE)
    assert len(wins) == 87
    from app.services.experimental_x3d import original_episodes
    eps = original_episodes([(w["start"], w["end"], w["p_violent"]) for w in wins])
    assert len(eps) == 1 and eps[0]["start"] == 12.0 and eps[0]["end"] == 22.0
    assert all(w["p_violent"] < 0.7 for w in wins if w["end"] <= 12.0 or w["start"] >= 22.0)
    assert _sha(PUNE) == PUNE_SHA  # unchanged after the run


def test_original_episode_rule():
    from app.services.experimental_x3d import original_episodes
    w = [(0, 4, 0.9), (2, 6, 0.1), (20, 24, 0.8), (40, 44, 0.95), (60, 64, 0.2), (66, 70, 0.75)]
    eps = original_episodes(w)
    # 24-4 = 20 ≤ 20 → merged; 44-24 = 20 → merged; 70-44 = 26 > 20 → new
    assert [(e["start"], e["end"], e["windows"], e["peak"]) for e in eps] == [(0, 44, 3, 0.95), (66, 70, 1, 0.75)]
    assert sys.version_info >= (3, 12)
