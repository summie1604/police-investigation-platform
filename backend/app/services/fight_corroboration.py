"""Fight-incident corroboration (docs/25 phase 1). X3D-M itself is unchanged: its windows are scored and stored exactly as
before and grouped into incidents by the original rule. This module only measures, for each incident, things the
benchmark showed separate real fights from false alarms, and applies a versioned rule:

  persistence   how many 4 s windows inside the incident score >= the X3D-M threshold
  smoothed      the highest mean of `smooth_k` consecutive window scores
  people        share of sampled frames in the incident with 2+ tracked people (measured from stored tracks)
  contact       share of sampled frames where two tracked people are within `contact_d` x body height

Rule v1 = no corroboration (the original behaviour, the default). Candidate rules are declared in CANDIDATES before any
development result is seen; the harness (benchmark/dev/fight_candidates.py) picks one by the decision rule in
docs/25 §3.1, and only an administrator switches the platform to it. Incidents that do not pass are NOT deleted: they
stay in the Fight tab, marked as not corroborated, with the measurements that decided it.
"""
from __future__ import annotations

from collections import defaultdict

V1 = {"version": 1, "rule": "none"}

# Pre-registered candidates (docs/25 §3.1). Do not add values after looking at development results.
CANDIDATES = {
    "F1_persist2": {"rule": "persist", "min_windows": 2},
    "F1_persist3": {"rule": "persist", "min_windows": 3},
    "F2_people25": {"rule": "people", "min_two_people": 0.25},
    "F2_people50": {"rule": "people", "min_two_people": 0.50},
    "F3_contact10": {"rule": "contact", "contact_d": 0.5, "min_contact": 0.10},
    "F3_contact25": {"rule": "contact", "contact_d": 0.5, "min_contact": 0.25},
    "F4_smooth3": {"rule": "smooth", "smooth_k": 3, "smooth_min": 0.7},
    "F6_persist2_or_people25": {"rule": "any", "parts": ["F1_persist2", "F2_people25"]},
    "F6_persist2_and_people25": {"rule": "all", "parts": ["F1_persist2", "F2_people25"]},
    "F6_persist2_or_contact10": {"rule": "any", "parts": ["F1_persist2", "F3_contact10"]},
}


def people_by_time(observations) -> dict[float, list[tuple[float, float, float, float]]]:
    """observations: iterable of (media_t, x1, y1, x2, y2) for PERSON tracks only."""
    out: dict = defaultdict(list)
    for t, x1, y1, x2, y2 in observations:
        out[round(float(t), 2)].append((x1, y1, x2, y2))
    return out


def _closest_gap(boxes) -> float | None:
    best = None
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, c = boxes[i], boxes[j]
            gx = max(0.0, max(a[0], c[0]) - min(a[2], c[2]))
            gy = max(0.0, max(a[1], c[1]) - min(a[3], c[3]))
            h = max(1.0, ((a[3] - a[1]) + (c[3] - c[1])) / 2)
            d = (gx * gx + gy * gy) ** 0.5 / h
            best = d if best is None else min(best, d)
    return best


def features(start: float, end: float, windows: list[tuple[float, float, float]], people: dict, threshold: float,
             contact_d: float = 0.5, smooth_k: int = 3) -> dict:
    """windows: (start, end, score) of every X3D-M window overlapping the incident."""
    ws = sorted(w for w in windows if w[0] < end and w[1] > start)
    scores = [w[2] for w in ws]
    sm = max((sum(scores[i:i + smooth_k]) / smooth_k for i in range(len(scores) - smooth_k + 1)), default=max(scores, default=0.0))
    ts = [t for t in people if start <= t <= end]
    counts = [len(people[t]) for t in ts]
    gaps = [g for g in (_closest_gap(people[t]) for t in ts) if g is not None]
    n = len(ts)
    return {"windows": len(ws), "windows_over": sum(s >= threshold for s in scores), "smoothed_max": round(sm, 4),
            "sampled_frames": n, "max_people": max(counts, default=0),
            "two_people_share": round(sum(c >= 2 for c in counts) / n, 3) if n else 0.0,
            "contact_share": round(sum(g <= contact_d for g in gaps) / n, 3) if n else 0.0}


def passes(f: dict, rule: dict) -> bool:
    r = rule.get("rule", "none")
    if r == "none":
        return True
    if r == "persist":
        return f["windows_over"] >= rule["min_windows"]
    if r == "people":
        return f["two_people_share"] >= rule["min_two_people"]
    if r == "contact":
        return f["contact_share"] >= rule["min_contact"]
    if r == "smooth":
        return f["smoothed_max"] >= rule["smooth_min"]
    parts = [passes(f, CANDIDATES[p]) for p in rule["parts"]]
    return any(parts) if r == "any" else all(parts)


def explain(f: dict) -> list[str]:
    """Measured observations, in plain words, for the evidence trail."""
    return [f"{f['windows_over']} of {f['windows']} four-second windows at or above the threshold",
            f"two or more tracked people in {round(f['two_people_share'] * 100)}% of sampled frames (most at once: {f['max_people']})",
            f"two tracked people within half a body height of each other in {round(f['contact_share'] * 100)}% of sampled frames"]
