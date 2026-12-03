# Hardware Requirements, Performance and Model Limitations

## Measured performance (this build, Apple M4 Max, 36 GB RAM)

Full pipeline (decode → YOLOv8 → ByteTrack → heuristics → ResNet50 embeddings), 960×540 test clip,
5 fps sampling. "Realtime factor" = minutes of footage processed per minute.

| Detector | CPU (12 P-cores) | Apple GPU (MPS) |
|---|---|---|
| YOLOv8n | 36 sampled fps · 7.2× | 35 fps · 7.0× |
| YOLOv8s | 25 fps · 4.9× | 63 fps · 12.7× |
| YOLOv8m | 12 fps · 2.3× | 43 fps · 8.6× |

Real jobs on 1080p, 3.6-minute recordings (YOLOv8s, MPS): 18–25 s each (≈10× realtime), 102–121 tracks.
API under load (single uvicorn process, 12 concurrent sessions, 300 requests over timeline/events/evidence/
dashboard/tracks): 93 req/s, p50 113 ms, p95 196 ms, 0 errors.

## Sizing guidance (estimates, not measured on server hardware)

| Deployment | Hardware | Expectation |
|---|---|---|
| CPU-only, small station | 8–16 server cores, 32 GB | YOLOv8n/s; roughly 1–4× realtime per worker on typical Xeon/EPYC cores (slower than the M4 figures above). An 8-hour DVR export may take 2–8 hours. Live analysis: 1–2 streams. |
| Single GPU | RTX 4060/A2000-class, 8–16 GB VRAM, 64 GB RAM | YOLOv8m at ~10–20× realtime; 4–8 live analysis streams. Local LLM (7B) fits alongside. |
| Multi-GPU | 2+ GPUs, one worker each | Linear scaling of analysis throughput. |
| Storage | encrypted disk/NAS | ~1–3 GB per camera-hour of 1080p H.264; plan 2× for derived clips/proxies and backups. |
| Local LLM | 7B model (qwen2.5:7b) | ~8 GB RAM/VRAM; CPU-only works but answers take 30–120 s. Deterministic answers need no LLM. |

## What the models can and cannot do

**Detection (YOLOv8, COCO):** person, bicycle, car, motorcycle, bus, truck, backpack, handbag, suitcase,
umbrella, cell phone are enabled. It is *not* a weapon, face, licence-plate or behaviour detector. Reference
accuracy (NewVis evaluation, YOLOv8n): precision 0.969 / recall 0.892 on 30 annotated frames; recall 0.765
in a crowded indoor scene. Night/IR, heavy compression and very small (distant) people reduce recall.

**Tracking (ByteTrack):** IDs are per recording. ID switches happen at crossings and occlusions; a person
can become several tracks. The reference project's tracking metrics were not independently verified.

**Appearance similarity (ResNet50, ImageNet):** generic features, not trained for re-identification.
Observed on real two-camera footage: a cyclist was ranked first (0.71) for the same cyclist on the other
camera, but many different people in similar clothing also score 0.5–0.7. Treat as a ranking aid only.
Purpose-trained Re-ID weights (e.g. OSNet on Market-1501) would materially improve this; they are not
bundled, and the reference project's OSNet path was not available either.

**Event heuristics:**

| Event | Status | Evidence |
|---|---|---|
| Running | heuristic, *suspected* | Reference evaluation: precision 0.0 / recall 0.0 (n = 6; cyclists flagged as runners). Our real-footage run flagged cyclists too. |
| Fall | heuristic, *suspected* | Logic tests only; no real-world accuracy. Bending/sitting/lying-from-above can trigger. |
| Altercation | heuristic, *suspected* | Logic tests only. **Missed both visible fights** in a real CCTV video (exploratory validation, doc 14): pair relative motion peaked near 1.0 body-heights/s against the 1.8 threshold. Do not read "no event" as "no altercation". |
| Loitering | rule (dwell timer) | Correct given tracking; ID switches split dwell time. |
| Line crossing | rule | Correct given tracking; requires configured lines. |
| Occupancy | rule | Correct given detection; requires configured maximum. |
| Uniform detection | **not implemented** | Reference version compared shirts to 3 hard-coded colours; not meaningful for policing. |

Absence of a flagged event never means the event did not happen.

**Assistant:** the deterministic engine understands a closed set of intents (events in a window, last
seen, similar appearances, contradictions, coverage gaps, chronology, unverifiable claims). Time parsing
handles "between 8 PM and 9 PM", "after 20:30", "before the incident"; it states the date it assumed.
Contradiction checks are limited to: overlapping confirmed matches on different cameras, metadata vs
entered start time, and conflicting reviews. It does not compare what the footage shows.
