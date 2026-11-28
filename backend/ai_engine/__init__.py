"""Reusable CCTV AI engine.

Pure library: no FastAPI, no database. Components were extracted from the reference projects:

- video.py       VideoReader / FrameSampler        ← cctv_nlp-main/src/ingestor
- detector.py    YOLOv8 wrapper                    ← cctv_nlp-main/src/detector/yolo_detector.py
- tracker.py     ByteTrack (supervision)           ← NewVis.AI-main/tracker.py
- appearance.py  ResNet50 appearance embedder      ← NewVis.AI-main/reid.py (ResNet50 + fallback branches)
- attributes.py  dominant colour                   ← cctv_nlp-main/src/detector/attribute_extractor.py
- events/        running, fall, altercation        ← NewVis.AI-main/running.py, fall_detector.py, anomaly_detector.py
                 loitering, line crossing, occupancy (re-implemented from NewVis incident_manager / line_counter)
"""

__version__ = "1.0.0"
