# 24 · Benchmark execution plan (draft, 2026-12-03)

Status: **plan only. Nothing has been run for this benchmark yet.** No model, threshold or configuration is changed by it.

## 1. What is being evaluated (as configured today)

| # | Capability | Model / method | Weights in repo | State | Output |
|---|---|---|---|---|---|
| 1 | Person and vehicle detection | YOLOv8s (COCO), Ultralytics | `backend/models/yolov8s.pt` | enabled | boxes per sampled frame |
| 2 | Tracking + appearance features | ByteTrack + ResNet-50 (ImageNet) features | torch hub `resnet50-11ad3fa6.pth` | enabled | tracks; similarity (never identity) |
| 3 | Fight detection | X3D-M, fine-tuned on RWF-2000 (hotel demo), 4 s windows, review threshold 0.7 | `backend/models/x3d_m/x3d_m_best.pt` | enabled | fight incidents |
| 4 | Rule events: running, falls, loitering (line crossing, occupancy optional) | geometric rules on tracks | n/a | enabled | events |
| 5 | Firearm detection | PAWS `cctv_gun_detector.pt` (YOLO), frame cut-off 0.40, ≥3 hits in 4 s, display threshold 0.77 | `backend/models/experimental/weapon/` | experimental, on | firearm episodes |
| 6 | Item handling ("theft check") | rules on tracks (dwell ≥ 8 s, upper/lower motion ratio) | n/a | experimental, on | item-handling episodes |
| 7 | Second-stage firearm verification | gemma4:26b via local Ollama | Ollama store | experimental, firearm only | a note (never filters) |
| 8 | Final output | `investigation_overview` → Investigation results UI | n/a | | listed results |

## 2. Footage and labels available locally

| Set | Contents | Labels | Who labelled | Usable for |
|---|---|---|---|---|
| UCF-Crime test subset (`police-model-research/data/ucf`) | 74 clips: Shoplifting 21, Burglary 13, Stealing 5, Robbery 5, Normal 30 | official temporal annotations (start/end of each anomaly) | dataset authors (Sultani et al., 2018) | item handling (positives vs normals); negatives for fight and firearm |
| Seville Mock Attack (`.../mock_attack/Images`) | 10,298 frames, cameras 1, 5 and 7, 2 fps | box per weapon: Handgun 1,714, Short_rifle 797, Knife 210 | dataset authors | firearm, frame level (held-out cameras 5 and 7, as in docs/22) |
| Dev evidence in the platform | MockAttack_Cam5_guns, Shoplifting028, cam1_20s_sample, street_25s, Pune street fight, video171 | **none verified** | none | throughput only; Pune/video171 only if manually labelled |

**Gaps:**
- **Fight:** no labelled fight footage is stored locally. The UCF-Crime test set has Fighting 5, Assault 3, Abuse 2 and Arrest 5 clips with official labels (~530 MB), but they are not downloaded.
- **Firearm, video level:** UCF Shooting has 23 clips (~570 MB), not downloaded.
- **Person detection, tracking, rule events (running, falls, loitering):** no box, identity or event labels exist for any local footage. These cannot be scored without new manual annotation.
- **All of it is small.** Even with the downloads, a fight has about 15 positive clips. Results will be reported as **preliminary**, with 95% Wilson confidence intervals, and never as statistically reliable.

## 3. Benchmark protocol (per capability)

- **Ground truth:** published human annotations only, never model output. Each clip gets: video ID, category, event present/absent, start/end, label, annotator status (`published-dataset` or `manually-verified-by-<name>`).
- **Matching:** an event is a TP if a predicted episode overlaps a labelled interval (temporal IoU ≥ 0.1 or start within 2 s, `evaluation/metrics.py`). Clip-level and event-level results are both reported. A duplicate alert counts as an FP. False alarms are also given per hour of footage.
- **Metrics:** accuracy, precision, recall, F1, FPR, FNR and a confusion matrix, each with 95% CI. Also timestamp error (start/end offset), detection delay, processing FPS, latency per clip, and CPU % and peak RSS (psutil, sampled at 2 Hz).
- **Conditions:** each clip is tagged by hand for indoor/outdoor, day/night, crowd size and camera height, and results are broken down by tag.
- **Configuration:** the configuration is frozen. Thresholds are read from the running config and recorded in the report. Nothing is tuned.
- **Pipeline (end to end):** clips are run through the platform's own job chain on an **isolated benchmark database** (not the dev DB). This gives ingestion → YOLO + ByteTrack → X3D-M / firearm / item handling → `investigation_overview` → what the Investigation results page would list. We count how many labelled events survive every stage, and which stage drops each one (including "measured but not listed").
- **Hardware:** Apple M4 Max (14 cores, 38.7 GB). CPU-only timings are also taken with 8 threads to approximate the Windows target.

## 4. Deliverables

- PDF report: method, dataset table, per-model tables, P/R/F1 bars, confusion matrices, FPS/latency and CPU/RAM charts, a list of detected and missed events with timestamps, a stage-by-stage pipeline funnel, and limitations.
- `benchmark/` folder: annotations CSV, frozen config, commands, raw JSON results, logs, run manifest (git-less, so a SHA-256 of each model and clip is recorded), and UI screenshots from the benchmark DB.
- Verdict sections, each tagged **Verified / Preliminary / Insufficiently tested / Not benchmarked**.
