"""LLM providers (ADR-006). Local first; external only when an administrator enables it.

The LLM never sees video, images, thumbnails or embeddings — only the text of the already-retrieved
records for this case. For the external provider the payload is further minimised (no notes, no
filenames, no evidence descriptions) unless the administrator explicitly allows notes.
"""

from __future__ import annotations

import json
import re
import urllib.request

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import SystemSetting

SYSTEM_PROMPT = """You assist police investigators by summarising CCTV analysis records for ONE case.
Rules you must follow:
- Use ONLY the records provided. Never add events, people, places or times that are not in a record.
- After every sentence that states a fact, cite the record id(s) in square brackets, e.g. [E3] or [A2][R1].
- Copy times exactly as written in the records. If a time is unknown, say so.
- Records marked SUSPECTED come from heuristics and are unverified; say "possible" or "flagged", never "confirmed",
  unless the record says investigator-confirmed.
- Never state or imply that any person committed a crime, is guilty, is a suspect, or had intent.
- Track numbers are not identities. Similar appearances are not identifications.
- If the records do not answer the question, say that the evidence is insufficient.
- Keep it under 200 words. Plain text only."""


def llm_settings(db: Session) -> dict:
    row = db.get(SystemSetting, "llm")
    base = {"provider": get_settings().llm_provider, "external_enabled": False, "external_include_notes": False}
    if row:
        base.update(row.value)
    return base


def _post(url: str, body: dict, headers: dict, timeout: float) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
                                                                               **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def ollama_available() -> bool:
    try:
        with urllib.request.urlopen(get_settings().ollama_url.rstrip("/") + "/api/tags", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def choose_provider(db: Session) -> str:
    cfg = llm_settings(db)
    p = cfg["provider"]
    if p == "external":
        s = get_settings()
        return "external" if cfg.get("external_enabled") and s.external_llm_url and s.external_llm_api_key else "none"
    if p in ("ollama", "auto"):
        return "ollama" if ollama_available() else "none"
    return "none"


def build_context(records: list, provider: str, include_notes: bool) -> str:
    lines = []
    for r in records:
        if provider == "external":
            if r.kind == "note" and not include_notes:
                continue
            if r.kind == "evidence":
                continue
            text = re.sub(r"\([^()]*\.(mp4|avi|mov|mkv|dav|jpg|png)[^()]*\)", "", r.text, flags=re.I)
        else:
            text = r.text
        lines.append(f"[{r.cid}] {text}")
    return "\n".join(lines)


MAX_LLM_RECORDS = 30        # the narrative summarises; the full cited list is always in the deterministic findings
MAX_CONTEXT_CHARS = 9000
LLM_DEADLINE_S = 90.0       # hard wall-clock limit; the deterministic answer is returned regardless


def _call(provider: str, user: str) -> tuple[str, str]:
    s = get_settings()
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]
    if provider == "ollama":
        out = _post(s.ollama_url.rstrip("/") + "/api/chat",
                    {"model": s.ollama_model, "stream": False, "messages": msgs,
                     "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 400}}, {}, LLM_DEADLINE_S)
        return out["message"]["content"].strip(), f"ollama:{s.ollama_model} (local)"
    out = _post(s.external_llm_url.rstrip("/") + "/chat/completions",
                {"model": s.external_llm_model, "temperature": 0.1, "max_tokens": 400, "messages": msgs},
                {"Authorization": f"Bearer {s.external_llm_api_key}"}, LLM_DEADLINE_S)
    return out["choices"][0]["message"]["content"].strip(), f"external:{s.external_llm_model}"


def generate(db: Session, question: str, records: list, provider: str) -> tuple[str | None, str, str | None]:
    """Returns (text, provider_label, error). Never blocks longer than LLM_DEADLINE_S."""
    import concurrent.futures as cf

    if provider not in ("ollama", "external"):
        return None, "none", None
    cfg = llm_settings(db)
    context = build_context(records[:MAX_LLM_RECORDS], provider, cfg.get("external_include_notes", False))
    context = context[:MAX_CONTEXT_CHARS]
    note = (f"\n(Only the first {MAX_LLM_RECORDS} of {len(records)} records are shown; say the summary is partial.)"
            if len(records) > MAX_LLM_RECORDS else "")
    user = f"Question: {question}\n\nRecords:\n{context}{note}"
    pool = cf.ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(_call, provider, user)
    try:
        text, label = fut.result(timeout=LLM_DEADLINE_S)
        return text, label, None
    except cf.TimeoutError:
        return None, provider, f"LLM did not answer within {LLM_DEADLINE_S:.0f}s"
    except Exception as exc:
        return None, provider, f"LLM call failed: {type(exc).__name__}"
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
