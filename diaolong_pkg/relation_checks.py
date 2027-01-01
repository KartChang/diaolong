"""Checks before the model (Astra round 4, step 4).

1. Compare same object, same attribute, same time and same narrative layer; record what is missing.
2. Compare exact strings, dates, counts and ranges in code.
3. Routing: definite contradictions and editor-review items have separate alert budgets.
   A high-risk candidate is never dropped because a model answered S.
   An S must cite a supporting sentence, otherwise it is downgraded to U.
   U stays quiet unless there is a specific risk.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

DIMENSIONS = ("object", "attribute", "time", "layer")


def compare_relation(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """a, b: dicts with optional keys object, attribute, time, layer.
    Returns per-dimension status: same / different / missing, and the list of missing dimensions."""
    status = {}
    for d in DIMENSIONS:
        va, vb = a.get(d), b.get(d)
        if va in (None, "", "unknown") or vb in (None, "", "unknown"):
            status[d] = "missing"
        elif va == vb:
            status[d] = "same"
        else:
            status[d] = "different"
    return {"status": status, "missing": [d for d in DIMENSIONS if status[d] == "missing"],
            "different": [d for d in DIMENSIONS if status[d] == "different"]}


_NUM = r"[0-9０-９零一二三四五六七八九十百千兩]+"
COUNT_RE = re.compile(r"(" + _NUM + r")s*(個|塊|枚|隻|條|張|把|人|次|天|日|年|月|兩|錢|文|尺|寸|丈|里)")
RANGE_RE = re.compile(r"(" + _NUM + r")s*(?:到|至|～|~|-)s*(" + _NUM + r")")

_CN = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(s: str) -> Optional[int]:
    s = s.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    total, cur = 0, 0
    units = {"十": 10, "百": 100, "千": 1000}
    for ch in s:
        if ch in _CN:
            cur = _CN[ch]
        elif ch in units:
            total += (cur or 1) * units[ch]
            cur = 0
        else:
            return None
    return total + cur


def extract_counts(text: str) -> List[Tuple[int, str]]:
    out = []
    for m in COUNT_RE.finditer(text or ""):
        v = cn_to_int(m.group(1))
        if v is not None:
            out.append((v, m.group(2)))
    return out


def compare_strings(a: str, b: str) -> str:
    return "same" if (a or "").strip() == (b or "").strip() else "different"


def compare_counts(evidence: str, candidate: str) -> Dict[str, Any]:
    """Compare counts with the same unit. different only when both sides state a count of that unit and they disagree."""
    ev = extract_counts(evidence)
    cd = extract_counts(candidate)
    diffs = []
    for v, u in cd:
        same_unit = [x for x, uu in ev if uu == u]
        if same_unit and v not in same_unit:
            diffs.append({"unit": u, "candidate": v, "evidence": same_unit})
    return {"evidence": ev, "candidate": cd, "differences": diffs,
            "status": "different" if diffs else ("same" if cd and ev else "missing")}


def route(pred: Optional[str], high_risk: bool, specific_risk: bool, supporting_sentence: Optional[str] = None,
          code_verdict: Optional[str] = None) -> Dict[str, Any]:
    """Decide the display action.

    code_verdict: 'C' when code proved a conflict on the same object/attribute/time/layer.
    Returns action alert / review / quiet and the effective prediction.
    """
    eff = pred
    notes = []
    if pred == "S" and not supporting_sentence:
        eff = "U"
        notes.append("S_without_support_downgraded_to_U")
    if code_verdict == "C":
        return {"action": "alert", "pred": "C", "notes": notes + ["code_proved_conflict"]}
    if high_risk and specific_risk:
        # keep for relation review even if the model said S
        return {"action": "review", "pred": eff, "notes": notes + ["high_risk_kept_for_review"]}
    if eff == "C":
        return {"action": "review", "pred": eff, "notes": notes + ["model_C_without_code_proof"]}
    return {"action": "quiet", "pred": eff, "notes": notes}


def apply_budgets(items: List[Dict[str, Any]], alert_budget: int, review_budget: int) -> List[Dict[str, Any]]:
    """Separate budgets for definite alerts and editor reviews. Items keep their order; overflow becomes quiet with a note."""
    a = r = 0
    out = []
    for it in items:
        it = dict(it)
        if it["action"] == "alert":
            if a < alert_budget:
                a += 1
            else:
                it["action"] = "quiet"
                it.setdefault("notes", []).append("alert_budget_exceeded")
        elif it["action"] == "review":
            if r < review_budget:
                r += 1
            else:
                it["action"] = "quiet"
                it.setdefault("notes", []).append("review_budget_exceeded")
        out.append(it)
    return out
