"""Evaluation & miss-diagnosis helpers for 雕龍 v14.

Separates blind-test misses into:
- not_retrieved: the relevant prior chapter or entity clue never appeared in the packet sent to the AI
- retrieved_but_misjudged: the relevant prior clue WAS present in the packet, but the AI did not report the issue
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence


def _extract_chapter_seq(location: str) -> Optional[int]:
    m = re.search(r"Ch\.?\s*(\d+)", location or "")
    return int(m.group(1)) if m else None


def classify_misses(
    answer_key: Sequence[Dict[str, Any]],
    ai_requests: Sequence[Dict[str, Any]],
    reported_issues: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Match reported issues against an answer key and classify every missed item."""
    req_by_ch: Dict[int, List[str]] = {}
    for r in ai_requests:
        tc = r.get("tool_context") or {}
        ch = tc.get("chapter_seq") or _extract_chapter_seq(r.get("location", ""))
        if ch is not None:
            req_by_ch.setdefault(int(ch), []).append(str(r.get("span", "")))

    matched_gold: List[str] = []
    misses: List[Dict[str, Any]] = []

    for gold in answer_key:
        gid = str(gold.get("id", ""))
        gch = int(gold.get("chapter", 0))
        kws = [str(k) for k in (gold.get("keywords") or []) if k]
        prior_ch = gold.get("prior_chapter")

        hit = False
        for pred in reported_issues:
            pch = _extract_chapter_seq(str(pred.get("location", "")))
            if pch != gch:
                continue
            blob = " ".join([
                str(pred.get("quote_anchor", "")),
                str(pred.get("message", "")),
                str(pred.get("evidence_quote", "")),
            ])
            if not kws or any(k in blob for k in kws):
                hit = True
                break

        if hit:
            matched_gold.append(gid)
            continue

        spans = "\n".join(req_by_ch.get(gch, []))
        retrieved = False
        if spans:
            has_kw = any(k in spans for k in kws) if kws else True
            has_prior = (
                prior_ch is None
                or f"Ch.{prior_ch}" in spans
                or f"Ch{prior_ch}" in spans
                or f"第{prior_ch}章" in spans
            )
            retrieved = bool(has_kw and has_prior)

        misses.append({
            "id": gid,
            "chapter": gch,
            "prior_chapter": prior_ch,
            "category": gold.get("category", "unknown"),
            "cause": "retrieved_but_misjudged" if retrieved else "not_retrieved",
        })

    total_gold = len(answer_key)
    total_pred = len(reported_issues)
    tp = len(matched_gold)
    not_retrieved = [m for m in misses if m["cause"] == "not_retrieved"]
    misjudged = [m for m in misses if m["cause"] == "retrieved_but_misjudged"]

    return {
        "total_gold": total_gold,
        "total_pred": total_pred,
        "tp": tp,
        "recall": round(tp / total_gold, 4) if total_gold else 0.0,
        "precision": round(tp / total_pred, 4) if total_pred else 0.0,
        "recall_str": f"{tp}/{total_gold}",
        "precision_str": f"{tp}/{total_pred}",
        "not_retrieved_count": len(not_retrieved),
        "retrieved_but_misjudged_count": len(misjudged),
        "misses": misses,
    }
