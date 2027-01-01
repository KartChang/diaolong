"""Evidence assembly for round 4 (Astra round 4, step 3).

- Local context: always include the two preceding paragraphs of the same scene (same chapter, paragraphs p-2 and p-1),
  plus the other sentences of the candidate's own paragraph.
- Long range: fetch original setting, state change and release condition separately, each with provenance.
- Packs: never cram everything into one 256-token input. Evidence is split into packs; the candidate is kept whole
  in every pack. If the candidate alone exceeds the budget, the pack is flagged instead of cutting the candidate.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence

STATE_CHANGE_RE = re.compile(r"不再|變成|改為|改成|換成|從此|自此|已經不|恢復|解開|解除|治好|痊癒|斷了|裂")
RELEASE_RE = re.compile(r"除非|唯一例外|例外|除非是|只要.{0,12}就|若.{0,12}便|才能")
SETTING_RE = re.compile(r"刻著|刻有|寫著|名叫|叫做|稱為|向來|一向|規矩|規定|鐵律|從不敢|從未|從來")


def local_context(sentences: Sequence[Dict[str, Any]], sid: str) -> List[Dict[str, Any]]:
    """Two preceding paragraphs in the same chapter, plus other sentences of the same paragraph."""
    idx = next(i for i, s in enumerate(sentences) if s["sid"] == sid)
    cur = sentences[idx]
    out = []
    for s in sentences[:idx]:
        if s["chapter"] != cur["chapter"]:
            continue
        if cur["para"] - 2 <= s["para"] <= cur["para"]:
            out.append({**s, "provenance": "local_same_paragraph" if s["para"] == cur["para"] else "local_prev_paragraph"})
    return out


def long_range(sentences: Sequence[Dict[str, Any]], sid: str, related: Callable[[Dict[str, Any]], bool],
               mode: str = "writing", per_kind: int = 3) -> Dict[str, List[Dict[str, Any]]]:
    """Separate lists for original setting, state change and release condition, each item with provenance."""
    idx = next(i for i, s in enumerate(sentences) if s["sid"] == sid)
    pool = [s for i, s in enumerate(sentences) if i != idx and (mode == "manuscript" or i < idx)]
    pool = [s for s in pool if related(s)]
    kinds = {"setting": SETTING_RE, "state_change": STATE_CHANGE_RE, "release": RELEASE_RE}
    out: Dict[str, List[Dict[str, Any]]] = {}
    for kind, rx in kinds.items():
        hits = [s for s in pool if rx.search(s["text"])]
        # nearest first, tie broken by stable sid
        hits = sorted(hits, key=lambda s: (abs(idx - next(i for i, x in enumerate(sentences) if x["sid"] == s["sid"])), s["sid"]))
        out[kind] = [{**s, "provenance": f"long_range_{kind}"} for s in hits[:per_kind]]
    return out


def make_packs(candidate: str, evidence: Sequence[Dict[str, Any]], count_tokens: Callable[[str], int],
               budget: int = 256, reserve: int = 8) -> List[Dict[str, Any]]:
    """Split evidence into packs that fit the budget together with the full candidate.

    count_tokens(text) returns token count. Each pack: {'evidence': [...], 'candidate': candidate, 'tokens': n, 'flags': [...]}.
    """
    cand_tokens = count_tokens(candidate)
    packs: List[Dict[str, Any]] = []
    if cand_tokens + reserve >= budget:
        return [{"evidence": list(evidence), "candidate": candidate, "tokens": cand_tokens,
                 "flags": ["candidate_exceeds_budget_not_cut"]}]
    cur: List[Dict[str, Any]] = []
    def fits(items):
        text = " ".join(e["text"] for e in items) + " " + candidate
        return count_tokens(text) + reserve <= budget
    for e in evidence:
        if fits(cur + [e]):
            cur.append(e)
            continue
        if cur:
            packs.append(cur)
        cur = [e]
        if not fits(cur):
            # single evidence sentence too long: keep it whole but flag; do not cut the candidate
            packs.append(cur)
            cur = []
            packs[-1] = {"_flag": True, "items": packs[-1]}
    if cur:
        packs.append(cur)
    result = []
    for p in packs:
        flags = []
        if isinstance(p, dict):
            flags.append("single_evidence_exceeds_budget")
            p = p["items"]
        text = " ".join(e["text"] for e in p) + " " + candidate
        result.append({"evidence": p, "candidate": candidate, "tokens": count_tokens(text), "flags": flags})
    return result
