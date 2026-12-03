"""EXPERIMENTAL X3D-M violence scoring — STANDALONE script for the isolated environment (backend/.venv-x3d).

Run ONLY with the isolated interpreter, never imported by the platform:
    .venv-x3d/bin/python -I -B ai_engine/action/x3d_infer.py --weights models/x3d_m/x3d_m_best.pt --video FILE

It reproduces, unchanged, the pipeline that produced the hotel demo's recorded results (commit 816db79):
  - model, checkpoint loading and preprocess(): copied verbatim from ~/Desktop/x3d-m-violence-model/predict.py
    (ViolenceX3D, load_model, preprocess; labels ["non-violent", "violent"]; mean 0.45 / std 0.225; 32 frames; 224)
  - frame view: to_model_frame() from the hotel demo's fight_detection.py — short side 224, CENTRE crop 224x224
  - sampling and windows: FightMonitor.push() from the same file — a frame is kept every window/32 = 0.125 s of video,
    a window of the last 32 kept frames is scored every 2 s of video once 4 s have elapsed
Nothing here is tuned. Thresholds and grouping are applied by the platform, not here.

Output: JSON lines on stdout ({"type": "meta"}, one {"type": "window"} per window, {"type": "done"}); errors as
{"type": "error"} with exit code 2. The video is opened read-only; nothing is written to disk.
"""

import argparse
import hashlib
import json
import sys
import time

import cv2
import numpy as np
import torch
import torch.nn as nn
from pytorchvideo.models.hub import x3d_m

EXPECTED_SHA256 = "5b8e4f95d3b7aa0d9df941f3fffbf07b8b35dac82ded4e994c60b91daa138a50"
LABELS = ["non-violent", "violent"]
NUM_FRAMES = 32
SIZE = 224
MEAN, STD = 0.45, 0.225


# ---------------------------------------------------------------- verbatim from predict.py
class ViolenceX3D(nn.Module):
    """Matches the checkpoint layout: weights live under `backbone.` and the
    head is Sequential(Dropout, Linear(2048, 2))."""

    def __init__(self):
        super().__init__()
        self.backbone = x3d_m(pretrained=False)
        self.backbone.blocks[5].proj = nn.Sequential(nn.Dropout(0.3), nn.Linear(2048, 2))
        # The hub model ends with softmax + pooling; keep pooling, return raw logits.
        self.backbone.blocks[5].activation = None

    def forward(self, x):
        return self.backbone(x)


def load_model(checkpoint, device):
    model = ViolenceX3D()
    ckpt = torch.load(checkpoint, map_location="cpu", weights_only=True)
    model.load_state_dict(ckpt["model"])
    return model.to(device).eval()


def preprocess(frames):
    """Sample NUM_FRAMES evenly, resize short side to SIZE, center crop, normalize.
    Returns a (1, 3, T, H, W) tensor."""
    idx = np.linspace(0, len(frames) - 1, NUM_FRAMES).round().astype(int)
    clip = []
    for i in idx:
        f = cv2.cvtColor(frames[i], cv2.COLOR_BGR2RGB)
        h, w = f.shape[:2]
        scale = SIZE / min(h, w)
        f = cv2.resize(f, (round(w * scale), round(h * scale)))
        h, w = f.shape[:2]
        top, left = (h - SIZE) // 2, (w - SIZE) // 2
        clip.append(f[top:top + SIZE, left:left + SIZE])
    x = torch.from_numpy(np.stack(clip)).float() / 255.0  # T,H,W,C
    x = (x - MEAN) / STD
    return x.permute(3, 0, 1, 2).unsqueeze(0)


# ---------------------------------------------------------------- verbatim from hotel fight_detection.py (816db79)
def to_model_frame(frame):
    """Resize the short side to 224 and centre-crop, as the model's own predict.py does (it is then a no-op there)."""
    h, w = frame.shape[:2]
    s = SIZE / min(h, w)
    f = cv2.resize(frame, (max(SIZE, round(w * s)), max(SIZE, round(h * s))))        # default (bilinear) interpolation, as predict.py
    h, w = f.shape[:2]
    top, left = (h - SIZE) // 2, (w - SIZE) // 2
    return np.ascontiguousarray(f[top:top + SIZE, left:left + SIZE])


class WindowSampler:
    """FightMonitor.push() sampling for one stream (window 4 s, stride 2 s, 32 frames), without threads or HTTP."""

    def __init__(self, window_s=4.0, stride_s=2.0):
        self.window, self.stride = window_s, stride_s
        self.step = window_s / NUM_FRAMES
        self.frames, self.times = [], []
        self.next_sample = self.next_window = None

    def push(self, frame, video_time, frame_no):
        if self.next_sample is not None and video_time < self.next_sample:
            return None
        self.frames = (self.frames + [to_model_frame(frame)])[-NUM_FRAMES:]
        self.times = (self.times + [(video_time, frame_no)])[-NUM_FRAMES:]
        self.next_sample = video_time + self.step if self.next_sample is None else max(self.next_sample + self.step, video_time)
        if self.next_window is None:
            self.next_window = video_time + self.window
        if len(self.frames) < NUM_FRAMES or video_time < self.next_window:
            return None
        self.next_window = video_time + self.stride
        return {"frames": list(self.frames), "video_time": video_time,
                "frame_start": self.times[0][1], "frame_end": self.times[-1][1]}


# ---------------------------------------------------------------- driver
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--device", default="auto")
    a = ap.parse_args(argv)
    try:
        sha = sha256(a.weights)
        if sha != EXPECTED_SHA256:
            raise RuntimeError(f"weights hash {sha[:12]}… is not the approved X3D-M checkpoint {EXPECTED_SHA256[:12]}…")
        device = a.device if a.device != "auto" else ("cuda" if torch.cuda.is_available() else
                                                      "mps" if torch.backends.mps.is_available() else "cpu")
        model = load_model(a.weights, device)
        cap = cv2.VideoCapture(a.video)
        if not cap.isOpened():
            raise RuntimeError("video could not be opened")
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        emit({"type": "meta", "weights_sha256": sha, "device": device, "torch": torch.__version__,
              "opencv": cv2.__version__, "numpy": np.__version__, "fps": fps, "total_frames": total,
              "num_frames": NUM_FRAMES, "size": SIZE, "window_s": 4.0, "stride_s": 2.0, "crop": "centre",
              "labels": LABELS})
        sampler, n, idx, t_wall = WindowSampler(), 0, 0, time.monotonic()
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            job = sampler.push(frame, n / fps, n)
            n += 1
            if job is None:
                continue
            t0 = time.perf_counter()
            with torch.no_grad():
                probs = torch.softmax(model(preprocess(job["frames"]).to(device)), dim=1)[0].cpu().tolist()
            emit({"type": "window", "index": idx, "start": round(job["video_time"] - 4.0, 3),
                  "end": round(job["video_time"], 3), "frame_start": job["frame_start"], "frame_end": job["frame_end"],
                  "p_violent": round(probs[1], 6), "p_non_violent": round(probs[0], 6),
                  "ms": round((time.perf_counter() - t0) * 1000, 1)})
            idx += 1
        cap.release()
        emit({"type": "done", "windows": idx, "frames_decoded": n, "wall_s": round(time.monotonic() - t_wall, 2)})
        return 0
    except Exception as e:  # reported to the platform, never swallowed
        emit({"type": "error", "error": f"{type(e).__name__}: {e}"})
        return 2


if __name__ == "__main__":
    sys.exit(main())
