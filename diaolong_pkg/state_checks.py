"""Deterministic checks for unique displayed states (e.g. a clock face) - Astra round 5 experiment C.

A prior sentence states that one identified object uniquely displays a value.
A candidate states the same object's unique display with a different value -> C.
Exceptions: a different object, an adjustment between the two statements, or a guess rather than a display.
If the object identity cannot be established -> U.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

DISPLAY_RE = re.compile(r"(?:只|正)?顯示([一二三四五六七八九十兩]+時|[0-9]+點)")
UNIQUE_RE = re.compile(r"只顯示|唯一")
CLOCK_RE = re.compile(r"座鐘|時鐘|掛鐘|小鐘|鐘")
OTHER_OBJECT_RE = re.compile(r"另一座|另一個|別座|別的|其他")
ADJUST_RE = re.compile(r"校過|校正|調過|撥過|重新對時|對過時")
GUESS_RE = re.compile(r"估摸|大概|也許|或許|猜想|以為|應該是")
NOT_LOOK_RE = re.compile(r"沒看鐘|沒有看鐘|未看鐘")


def _clock_kind(text: str):
    m = re.findall(r"座鐘|時鐘|掛鐘|小鐘", text)
    return m[-1] if m else ("鐘" if "鐘" in text else None)


def check_unique_display(prior: List[str], candidate: str) -> Dict[str, Any]:
    cm = DISPLAY_RE.search(candidate)
    if not cm or not CLOCK_RE.search(candidate):
        if GUESS_RE.search(candidate) or NOT_LOOK_RE.search(candidate):
            return {"pred": "S", "reason": "candidate_is_guess_not_display"}
        return {"pred": "U", "reason": "candidate_has_no_display"}
    if GUESS_RE.search(candidate):
        return {"pred": "S", "reason": "candidate_is_guess_not_display"}
    ck = _clock_kind(candidate)
    for p in reversed(prior):
        pm = DISPLAY_RE.search(p)
        if not pm or not CLOCK_RE.search(p):
            continue
        between = prior[prior.index(p) + 1:]
        if any(ADJUST_RE.search(b) for b in between) or ADJUST_RE.search(candidate):
            return {"pred": "S", "reason": "adjusted_between"}
        pk = _clock_kind(p)
        if OTHER_OBJECT_RE.search(candidate) or (pk and ck and pk != ck and "鐘" not in (pk, ck)):
            return {"pred": "S", "reason": "different_object"}
        if not (UNIQUE_RE.search(p) and UNIQUE_RE.search(candidate)):
            return {"pred": "U", "reason": "display_not_stated_as_unique"}
        if pm.group(1) != cm.group(1):
            return {"pred": "C", "reason": "same_object_unique_display_differs", "prior_value": pm.group(1), "candidate_value": cm.group(1)}
        return {"pred": "S", "reason": "same_display"}
    return {"pred": "U", "reason": "no_prior_display"}
