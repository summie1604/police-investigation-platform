"""Reproducibility manifest: model files and their SHA-256, every detector configuration as loaded by the platform,
library versions, the Ollama model digest, hardware, and the benchmark settings rows. Written to
benchmark/results/manifest.json. Reads only; changes nothing."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "backend"))


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def main():
    import cv2
    import torch
    import ultralytics

    from app.config import get_settings
    from app.schemas import AnalyseIn
    from app.services import experimental_x3d as x3d
    from app.services import verification
    from app.services.detectors import theft, weapon
    s = get_settings()
    models = {}
    for p in ["backend/models/yolov8s.pt", "backend/models/x3d_m/x3d_m_best.pt",
              "backend/models/experimental/weapon/cctv_gun_detector.pt",
              ".devdata/models/torch/hub/checkpoints/resnet50-11ad3fa6.pth"]:
        q = ROOT / p
        if q.exists():
            models[p] = {"sha256": sha(q), "bytes": q.stat().st_size}
    try:
        ol = subprocess.run(["curl", "-s", "http://127.0.0.1:11435/api/tags"], capture_output=True, text=True, timeout=10).stdout
        ollama = [{"name": m["name"], "digest": m.get("digest"), "size": m.get("size")} for m in json.loads(ol)["models"]
                  if m["name"].startswith("gemma4")]
    except Exception as e:  # noqa: BLE001
        ollama = str(e)
    x3d_py = ROOT / "backend" / ".venv-x3d" / "bin" / "python"
    x3d_ver = subprocess.run([str(x3d_py), "-c", "import torch, pytorchvideo; print(torch.__version__)"],
                             capture_output=True, text=True).stdout.strip() if x3d_py.exists() else None
    out = {
        "machine": {"platform": platform.platform(), "processor": subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                    capture_output=True, text=True).stdout.strip(), "cpu_count": os.cpu_count(),
                    "ram_gb": round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 1e9, 1),
                    "torch_device_main": "mps" if torch.backends.mps.is_available() else "cpu"},
        "versions": {"python": sys.version.split()[0], "torch": torch.__version__, "ultralytics": ultralytics.__version__,
                     "opencv": cv2.__version__, "x3d_venv_torch": x3d_ver},
        "models": models,
        "model_names": {"people": str(s.yolo_model), "fight": x3d.MODEL_NAME, "firearm": weapon.MODEL_VERSION,
                        "firearm_expected_sha256": weapon.EXPECTED_SHA256},
        "configs": {"analysis_params_default": AnalyseIn().model_dump(), "x3d": x3d.CONFIG, "weapon": weapon.CONFIG,
                    "theft": theft.CONFIG, "verification_categories": list(verification.CATEGORIES)},
        "ollama_models": ollama,
        "settings_rows_copied_from_dev": json.load(open(HERE / "results" / "frozen_settings.json")),
    }
    json.dump(out, open(HERE / "results" / "manifest.json", "w"), indent=1, default=str)
    print(json.dumps({k: out[k] for k in ("machine", "versions")}, indent=1))


if __name__ == "__main__":
    main()
