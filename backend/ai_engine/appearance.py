"""Person appearance embeddings for cross-recording *candidate* matching.

Reused from NewVis.AI-main/reid.py `NeuralReIDEmbedder`:
- ResNet50 branch: torchvision ResNet50 (ImageNet weights, `fc = Identity`, 2048-d), 128x64 input,
  ImageNet normalisation, L2-normalised output.
- Fallback branch: 84-d HSV histogram + edge histogram + geometry (`_extract_fallback_embedding`).

LIMITATIONS (shown to users): these ResNet50 weights are trained for ImageNet object classification,
not person re-identification. Similarity mostly reflects clothing colour/texture and pose, so
different people in similar clothes can score highly and the same person in different lighting can
score low. Scores are *ranking signals for human review*, never identity evidence. No face features
are used. Dropping in purpose-trained Re-ID weights (e.g. OSNet) is supported via `backend`.

Removed from the reference: `GlobalIdentityManager` (automatic cross-camera identity merging) —
see ADR-004. Its test suite had 2 failing tests and the behaviour is unsafe for investigations.
"""

from __future__ import annotations

import cv2
import numpy as np


def l2_normalise(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return (v / n).astype(np.float32) if n > 0 else v.astype(np.float32)


def histogram_embedding(crop_bgr: np.ndarray) -> np.ndarray:
    """84-d colour/edge/geometry descriptor (NewVis `_extract_fallback_embedding`, crop-based)."""
    h, w = crop_bgr.shape[:2]
    geometry = np.array([w / max(1.0, h), min((w / max(1.0, h)) / 4.0, 1.0), 0.0, 0.0], dtype=np.float32)
    if crop_bgr.size == 0 or h < 2 or w < 2:
        return l2_normalise(np.zeros(84, dtype=np.float32) + 1e-6)
    resized = cv2.resize(crop_bgr, (64, 128), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
    hist = np.concatenate([cv2.calcHist([hsv], [0], None, [16], [0, 180]).flatten(),
                           cv2.calcHist([hsv], [1], None, [16], [0, 256]).flatten(),
                           cv2.calcHist([hsv], [2], None, [16], [0, 256]).flatten()]).astype(np.float32)
    edges = cv2.Canny(cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY), 100, 200)
    edge_hist = cv2.calcHist([edges], [0], None, [32], [0, 256]).flatten().astype(np.float32)
    return l2_normalise(np.concatenate([hist, edge_hist, geometry * 4.0]))


class AppearanceEmbedder:
    LIMITATION = ("ImageNet-trained ResNet50 features (not a trained re-identification model). "
                  "Similarity reflects clothing colour, texture and pose; it is not identity evidence.")

    def __init__(self, backend: str = "resnet50", device: str = "auto") -> None:
        self.backend = "histogram"
        self.dim = 84
        self._model = None
        if backend == "resnet50":
            try:
                import torch
                import torchvision.models as models
                import torchvision.transforms as T
                from torchvision.models import ResNet50_Weights

                from ai_engine.detector import best_device

                self.device = best_device(device)
                model = models.resnet50(weights=ResNet50_Weights.DEFAULT)
                model.fc = torch.nn.Identity()
                model.to(self.device).eval()
                self._model = model
                self._torch = torch
                self._pre = T.Compose([T.ToPILImage(), T.Resize((128, 64)), T.ToTensor(),
                                       T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])])
                self.backend, self.dim = "resnet50-imagenet", 2048
            except Exception as exc:  # weights unavailable offline etc.
                self.load_error = str(exc)

    @property
    def info(self) -> dict:
        return {"backend": self.backend, "dim": self.dim,
                "limitation": self.LIMITATION if self.backend.startswith("resnet50")
                else "Colour/edge histogram descriptor; very weak, ranking aid only."}

    def embed(self, crops_bgr: list[np.ndarray]) -> list[np.ndarray]:
        if not crops_bgr:
            return []
        if self._model is None:
            return [histogram_embedding(c) for c in crops_bgr]
        torch = self._torch
        batch = torch.stack([self._pre(cv2.cvtColor(c, cv2.COLOR_BGR2RGB)) for c in crops_bgr]).to(self.device)
        with torch.no_grad():
            feats = self._model(batch).cpu().numpy()
        return [l2_normalise(f) for f in feats]


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(l2_normalise(a), l2_normalise(b)))


def best_pair_similarity(query: list[np.ndarray], candidate: list[np.ndarray]) -> float:
    """Max cosine similarity over all crop pairs (robust to one bad crop on either side)."""
    if not query or not candidate:
        return 0.0
    q = np.stack([l2_normalise(v) for v in query])
    c = np.stack([l2_normalise(v) for v in candidate])
    return float((q @ c.T).max())
