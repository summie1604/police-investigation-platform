"""Case-scoped appearance similarity search (ADR-004, ADR-005).

Only embeddings with `case_id == query.case_id` are ever loaded, so a search cannot return or even
score appearances from another case. Results are *candidates* for investigator review.
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_engine.appearance import best_pair_similarity
from app.models import AppearanceEmbedding, ReidCandidate, Track, User, utcnow

DISCLAIMER = ("Candidates are ranked by visual appearance similarity (clothing colour, texture, pose) using "
              "generic ImageNet ResNet50 features. A high score is NOT evidence that two appearances are the same "
              "person; a low score does not exclude it. Every candidate requires investigator review. "
              "No facial recognition is used.")


def _vectors(db: Session, track_ids) -> dict:
    out: dict = {}
    for e in db.execute(select(AppearanceEmbedding).where(AppearanceEmbedding.track_id.in_(track_ids))).scalars():
        out.setdefault(e.track_id, []).append(np.frombuffer(e.vector, dtype=np.float32))
    return out


def find_similar(db: Session, query: Track, user: User, limit: int = 20, min_score: float = 0.0,
                 exclude_same_recording: bool = True) -> list[tuple[ReidCandidate, Track]]:
    q_vecs = _vectors(db, [query.id]).get(query.id, [])
    if not q_vecs:
        return []
    q_backend = db.execute(select(AppearanceEmbedding.backend).where(AppearanceEmbedding.track_id == query.id)).scalar()
    cands = select(Track.id).where(Track.case_id == query.case_id, Track.class_name == "person", Track.id != query.id)
    if exclude_same_recording:
        cands = cands.where(Track.recording_id != query.recording_id)
    rows = db.execute(select(AppearanceEmbedding).where(AppearanceEmbedding.case_id == query.case_id,
                                                        AppearanceEmbedding.track_id.in_(cands),
                                                        AppearanceEmbedding.backend == q_backend)).scalars()
    by_track: dict = {}
    for e in rows:
        by_track.setdefault(e.track_id, []).append(np.frombuffer(e.vector, dtype=np.float32))
    scored = sorted(((best_pair_similarity(q_vecs, v), tid) for tid, v in by_track.items()), reverse=True)
    out = []
    for score, tid in scored[:limit]:
        if score < min_score:
            continue
        cand = db.execute(select(ReidCandidate).where(ReidCandidate.query_track_id == query.id,
                                                      ReidCandidate.candidate_track_id == tid)).scalar_one_or_none()
        if cand is None:
            cand = ReidCandidate(case_id=query.case_id, query_track_id=query.id, candidate_track_id=tid,
                                 score=score, backend=q_backend, searched_by=user.id)
            db.add(cand)
        else:
            cand.score, cand.searched_at, cand.searched_by = score, utcnow(), user.id
        out.append((cand, db.get(Track, tid)))
    db.flush()
    return out
