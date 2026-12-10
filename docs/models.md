# Model register

Every model the platform can run, with its licence and clearance status. The code copy, which enforces the
production gate, is `backend/app/model_licences.py`. Keep the two in step.

**Rule.** In production (`PIP_ENVIRONMENT=production`), a model runs only if its status is *cleared* or an approval
is recorded in `PIP_APPROVED_MODELS` (`deploy/.env`) as `key:reference`. The reference is the identifier of the
legal sign-off document. Recording an approval is an operator's action taken **after** legal sign-off. It is not a
licence decision in itself. Development and test environments are not gated.

What the gate does in production:
- an uncleared model cannot be switched on (the settings API refuses it);
- its jobs fail with the reason instead of running;
- uploads are still stored, hashed and kept under chain of custody when detection is blocked; only analysis is refused.

| Key | Model | Used for | Licence | Status | Pinned SHA-256 | What is needed |
|---|---|---|---|---|---|---|
| `yolo` | YOLOv8s (Ultralytics), `yolov8s.pt` | detection and tracking of every upload and camera | AGPL-3.0 (code and weights) | **needs decision** | `1f47a78bf100391c2a140b7ac73a1caae18c32779be7d310658112f7ac9aa78a` | AGPL-3.0 compliance (source offer for network use) or an Ultralytics enterprise licence; or replacement by an Apache-2.0 detector, benchmarked first |
| `reid_resnet50` | torchvision ResNet50, ImageNet weights | person search (appearance similarity) when `PIP_APPEARANCE_BACKEND=resnet50` | BSD-3-Clause code; weights trained on ImageNet (non-commercial research terms) | **needs decision** | torchvision `resnet50-11ad3fa6.pth` | Legal view on ImageNet-trained weights; `histogram` needs no model. Re-identification is reworked in roadmap Phase 7 |
| `x3d` | X3D-M fight classifier (`visionlab-ai/school-violence-detection-models`) | fight detection | Model card tagged MIT, but its text limits use to research and non-commercial purposes and excludes public surveillance without consent and production deployment (docs/18 §2) | **not cleared** | `5b8e4f95d3b7aa0d9df941f3fffbf07b8b35dac82ded4e994c60b91daa138a50` | The author's written permission for police CCTV use, or replacement by a model with clear terms (roadmap Phases 1 and 4) |
| `weapon` | PAWS `cctv_gun_detector.pt` | experimental firearm detection | AGPL-3.0 (Ultralytics fine-tune); training data undocumented | **needs decision** | `b51fdc4c17f977721a21296ed6b2afc4954dd14e44386459d6ff1f72ce5872c3` | Same AGPL-3.0 question as `yolo`, plus training-data provenance. Reworked in roadmap Phase 5 |
| `vision_llm` | Gemma 4 26B (default verification model) | second-stage firearm verification (a reviewer note only) | Gemma Terms of Use | **needs decision** | Ollama `gemma4:26b` | Legal view on the Gemma terms. In testing it never confirmed a gun (docs/26), so it can stay off |

Not gated:
- the item-handling detector (rules over stored tracks; no model of its own);
- the assistant's text model (`PIP_OLLAMA_MODEL`, default `qwen2.5:7b`, Apache-2.0), which sees text records only.

## Decisions log

| Date | Key | Decision | Reference | Recorded by |
|---|---|---|---|---|
| | | | | |
