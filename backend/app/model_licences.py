"""Model licence register and the production gate (roadmap Phase 1; human-readable copy in docs/models.md).

Every model the platform can run is listed here with its licence and a clearance status. In production
(PIP_ENVIRONMENT=production) a model runs only if its status is "cleared" or an operator has recorded a legal
approval for it in PIP_APPROVED_MODELS, e.g.  PIP_APPROVED_MODELS="yolo:LEGAL-2027-003,x3d:LEGAL-2027-004".
The reference is the approving document's identifier; administrators see it in System Settings
(GET /api/settings, "model_licences"). Development and test environments are not gated (they are not operational use).

Nothing here decides a licence question: it only stops an uncleared model from running in production by accident.
"""
from __future__ import annotations

from app.config import get_settings

CLEARED, NEEDS_DECISION, NOT_CLEARED = "cleared", "needs_decision", "not_cleared"

REGISTER: dict[str, dict] = {
    "yolo": {
        "name": "YOLOv8 person and vehicle detector (Ultralytics yolov8*.pt)",
        "used_for": "detection and tracking of every upload and camera (all other analysis depends on it)",
        "licence": "AGPL-3.0 (Ultralytics code and weights)",
        "status": NEEDS_DECISION,
        "note": "Operational use needs AGPL-3.0 compliance or an Ultralytics enterprise licence.",
    },
    "reid_resnet50": {
        "name": "ResNet50 appearance features (torchvision, ImageNet weights)",
        "used_for": "person search (appearance similarity); only when PIP_APPEARANCE_BACKEND=resnet50",
        "licence": "BSD-3-Clause code; weights trained on ImageNet, whose terms restrict use to non-commercial research",
        "status": NEEDS_DECISION,
        "note": "PIP_APPEARANCE_BACKEND=histogram needs no model and no approval.",
    },
    "x3d": {
        "name": "X3D-M fight classifier (visionlab-ai/school-violence-detection-models)",
        "used_for": "fight detection",
        "licence": ("Model card tagged MIT, but its text limits use to research and non-commercial purposes and "
                    "excludes public surveillance without consent and production deployment (docs/18 §2)"),
        "status": NOT_CLEARED,
        "note": "Needs the author's written permission, or replacement by a model with clear terms.",
    },
    "weapon": {
        "name": "PAWS firearm detector (cctv_gun_detector.pt)",
        "used_for": "experimental firearm detection",
        "licence": "AGPL-3.0 (Ultralytics fine-tune); training data undocumented",
        "status": NEEDS_DECISION,
        "note": "Same AGPL-3.0 question as YOLO, plus unknown training-data provenance.",
    },
    "vision_llm": {
        "name": "Local vision language model for firearm verification (default gemma4:26b)",
        "used_for": "second-stage firearm verification (a note for the reviewer only)",
        "licence": "Gemma Terms of Use (for the default model)",
        "status": NEEDS_DECISION,
        "note": "The terms depend on the model configured in the verification setting.",
    },
}


class LicenceNotCleared(ValueError):
    """Raised when production would run a model without clearance. A ValueError, so jobs fail without retrying."""


def approvals() -> dict[str, str]:
    out = {}
    for part in (get_settings().approved_models or "").split(","):
        key, _, ref = part.strip().partition(":")
        if key.strip() and ref.strip():
            out[key.strip()] = ref.strip()
    return out


def problem(key: str) -> str | None:
    """None if the model may run here; otherwise why not (production only)."""
    if not get_settings().is_production:
        return None
    m = REGISTER[key]
    if m["status"] == CLEARED or key in approvals():
        return None
    return (f"{m['name']}: licence not cleared for operational use ({m['licence']}). After legal sign-off, record the "
            f"approval as PIP_APPROVED_MODELS={key}:<reference> (docs/models.md).")


def require(*keys: str) -> None:
    probs = [p for k in keys if (p := problem(k))]
    if probs:
        raise LicenceNotCleared(" ".join(probs))


def analysis_keys() -> tuple[str, ...]:
    """Models used by detection and tracking: YOLO always, ResNet50 only for that appearance backend."""
    return ("yolo", "reid_resnet50") if get_settings().appearance_backend == "resnet50" else ("yolo",)


def status() -> list[dict]:
    s, appr = get_settings(), approvals()
    return [{"key": k, **m, "approved_reference": appr.get(k), "environment": s.environment,
             "may_run": problem(k) is None} for k, m in REGISTER.items()]
