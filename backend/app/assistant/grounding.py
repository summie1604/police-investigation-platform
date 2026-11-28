"""Grounding verification of LLM text — reimplementation of NewVis.AI-main/investigation_llm.py
`verify_grounding()` for this platform's citation ids ([E1], [A3], …).

Checks: (1) every citation exists among supplied records, (2) claim-type match against the cited
event's type, (3) every clock time in the answer appears in a cited record, (4) no uncited sentence
asserts an event, (5) no guilt/intent/legal characterisation, (6) no identity assertion.
These are deterministic pattern checks, not semantic proof; the result says so.
"""

from __future__ import annotations

import re

from app.assistant.engine import EVENT_VOCAB, UNDETECTABLE

_CIT = re.compile(r"\[([A-Z]\d+)\]")
_TIME = re.compile(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b")
ALLEGATION = ("criminal", "guilty", "perpetrator", "culprit", "the suspect", "committed", "intentionally",
              "deliberately", "maliciously", "is the thief", "attacker", "offender", "assailant")
IDENTITY = ("is the same person", "same individual", "identified as", "was identified", "his name", "her name")
NEGATION = ("no ", "not ", "never", "without", "none", "insufficient", "cannot", "can't", "unable")


def _types_in(sentence: str) -> set[str]:
    s = f" {sentence.lower()} "
    return {t for t, words in EVENT_VOCAB.items() if any(w in s for w in words)}


def verify(text: str, records: list) -> dict:
    by_id = {r.cid: r for r in records}
    sentences = [s.strip(" -*\t") for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip(" -*\t")]
    unknown, mismatches, uncited, allegations, identity, invented_times = [], [], [], [], [], []
    for sent in sentences:
        cites = _CIT.findall(sent)
        low = sent.lower()
        negated = any(n in low for n in NEGATION)
        if not cites:
            if (_types_in(sent) or any(w in low for ws in UNDETECTABLE.values() for w in ws)) and not negated:
                uncited.append(sent)
        for c in cites:
            if c not in by_id:
                unknown.append(c)
        cited_types = {by_id[c].event_type for c in cites if c in by_id and by_id[c].kind == "event"}
        claimed = _types_in(sent)
        if cites and claimed and not negated and cited_types and not (claimed & cited_types):
            mismatches.append({"sentence": sent, "claimed": sorted(claimed), "cited": sorted(cited_types)})
        if any(a in low for a in ALLEGATION) and not negated:
            allegations.append(sent)
        if any(i in low for i in IDENTITY):
            identity.append(sent)
        cited_text = " ".join(by_id[c].text for c in cites if c in by_id)
        for t in _TIME.findall(sent):
            if t not in cited_text:
                invented_times.append(t)
    passed = not (unknown or mismatches or uncited or allegations or identity or invented_times)
    return {"passed": passed, "unknown_citations": sorted(set(unknown)), "claim_type_mismatches": mismatches,
            "uncited_claims": uncited, "allegation_language": allegations, "identity_assertions": identity,
            "times_not_in_cited_records": sorted(set(invented_times)),
            "cited_ids": sorted({c for c in _CIT.findall(text) if c in by_id}),
            "method": "deterministic pattern checks (not semantic verification)"}
