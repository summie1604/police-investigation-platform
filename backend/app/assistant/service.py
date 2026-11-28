"""Assistant orchestration: deterministic answer (always) + optional LLM narrative (verified)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.assistant import engine, grounding, llm
from app.models import AssistantMessage, Camera, Case, CaseCamera, Recording, User


def _camera_meta(db: Session, case_id: uuid.UUID) -> dict[str, tuple[str, str]]:
    ids = {r for (r,) in db.execute(select(Recording.camera_id).where(Recording.case_id == case_id)) if r}
    ids |= {c for (c,) in db.execute(select(CaseCamera.camera_id).where(CaseCamera.case_id == case_id))}
    return {str(c.id): (c.name, c.location or "") for c in db.execute(select(Camera).where(Camera.id.in_(ids))).scalars()}


def ask(db: Session, case: Case, user: User, question: str, focus_track_id: uuid.UUID | None,
        ip: str | None) -> AssistantMessage:
    ans = engine.answer(db, case, question, focus_track_id, _camera_meta(db, case.id))
    cited = ans.cited_records()
    provider = llm.choose_provider(db)
    narrative, provider_label, llm_error, verification = None, "none", None, None
    if provider != "none" and cited:
        narrative, provider_label, llm_error = llm.generate(db, question, cited, provider)
        if narrative:
            verification = grounding.verify(narrative, cited)
    payload = {
        "intent": ans.intent,
        "summary": ans.summary,
        "findings": [{"category": f.category, "text": f.text, "citations": f.citations} for f in ans.findings],
        "citations": [r.citation() for r in cited],
        "ai_narrative": narrative,
        "ai_narrative_label": "AI-generated interpretation — verify against cited evidence" if narrative else None,
        "grounding": verification,
        "llm_error": llm_error,
        "time_window": [t.isoformat() if t else None for t in ans.parsed.window] if ans.parsed.window else None,
        "gaps": ans.gaps,
        "safeguards": ["Answers use only records from this case.",
                       "Findings are generated deterministically from structured records; the AI narrative (if any) "
                       "is checked for invented citations, times, identity and guilt statements.",
                       "Heuristic events are suspected, not confirmed; model confidence is not proof."],
    }
    deterministic = "\n".join(f"[{f.category.upper()}] {f.text} {' '.join('[' + c + ']' for c in f.citations)}"
                              for f in ans.findings)
    msg = AssistantMessage(case_id=case.id, user_id=user.id, question=question, answer=deterministic,
                           mode="deterministic+llm" if narrative else "deterministic", provider=provider_label,
                           payload=payload)
    db.add(msg)
    audit.record(db, "assistant.ask", actor=user, case_id=case.id, ip=ip,
                 details={"intent": ans.intent, "provider": provider_label, "cited": len(cited),
                          "grounding_passed": verification["passed"] if verification else None})
    db.commit()
    return msg
