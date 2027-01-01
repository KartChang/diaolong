"""Object-state relation: possession, carrying mode, and condition of one object.

An object gets a state interval that starts at an explicit statement and ends at the next explicit
change of that state. A later sentence that asserts an incompatible state inside the interval is
proposed for review. Counterexamples end the interval: taking the object out, putting it down,
switching how it is carried, drying or wetting, opening or closing, lighting or extinguishing.
Only generic object nouns are used. No sentence ids.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

SOURCE = "object_state"

OBJECTS = (
    "竹籃", "藥籃", "籃子", "木牌", "帳本", "簿子", "藥箱", "木盒", "鐵箱", "書", "信",
    "劍", "刀", "傘", "包袱",
)
PERSON_SUFFIX = re.compile(r"劍士|刀客")
OBJ_RE = re.compile("|".join(sorted(OBJECTS, key=len, reverse=True)))

# state families: (family, state, pattern)
STATE_PATTERNS = [
    ("carry", "stored", re.compile(r"貼身收|收進|收妥|收入|放進|塞進|收好")),
    ("carry", "hand", re.compile(r"拎起|拎著|提著|拿著|端起|捧著")),
    ("carry", "back", re.compile(r"背著|背上")),
    ("carry", "taken_out", re.compile(r"取出|拿出|摸出|掏出|抽出")),
    ("condition", "dried", re.compile(r"陰乾|曬乾|晾乾|乾透")),
    ("condition", "fresh", re.compile(r"鮮嫩|新鮮|水靈")),
    ("open", "closed", re.compile(r"合上|關上|關閉|闔上")),
    ("open", "open", re.compile(r"打開|翻開|開啟|推開")),
    ("light", "lit", re.compile(r"點亮|點燃|亮著")),
    ("light", "out", re.compile(r"熄滅|熄了|吹熄|滅了")),
]

# Opening a closed book, or lighting a lamp that went out, is a normal change, not a conflict.
# Only carrying mode and dried-versus-fresh are treated as states that persist until released.
INCOMPATIBLE = {
    ("carry", "stored", "hand"),
    ("carry", "stored", "back"),
    ("carry", "hand", "back"),
    ("carry", "back", "hand"),
    ("condition", "dried", "fresh"),
}

# a change that ends the previous interval even if it is not itself a conflict
RELEASE = {
    "carry": re.compile(r"取出|拿出|摸出|掏出|抽出|放下|擱下|遞給|交給|放下"),
    "condition": re.compile(r"泡|浸|淋|澆|重新採|新採"),
    "open": re.compile(r"打開|翻開|合上|關上"),
    "light": re.compile(r"點亮|吹熄|熄滅"),
}


def _objects(text: str) -> List[str]:
    found = []
    for m in OBJ_RE.finditer(text):
        name = m.group(0)
        if name in ("劍", "刀") and PERSON_SUFFIX.match(text[m.start():]):
            continue
        if name in ("籃子", "藥籃"):
            name = "竹籃"
        if name not in found:
            found.append(name)
    return found


def _states(text: str) -> List[Tuple[str, str]]:
    out = []
    for family, state, pat in STATE_PATTERNS:
        if pat.search(text):
            out.append((family, state))
    return out


def object_proposals(rows: List[Dict[str, Any]], mode: str = "live") -> List[Dict[str, Any]]:
    # last state per (object, family): (state, sid, index)
    last: Dict[Tuple[str, str], Tuple[str, str, int]] = {}
    chapter_of = {}
    out: List[Dict[str, Any]] = []
    for i, r in enumerate(rows):
        t = r["text"]
        objs = _objects(t)
        states = _states(t)
        chapter = r.get("scene")
        # a state verb in a sentence with several objects cannot be tied to one of them
        if len(objs) != 1 or not states:
            # a release without naming the object cannot safely close an interval
            continue
        for obj in objs:
            for family, state in states:
                key = (obj, family)
                prev = last.get(key)
                if prev and chapter_of.get(key) != chapter:
                    prev = None
                if prev and prev[1] == r["sid"]:
                    prev = None
                if prev and (family, prev[0], state) in INCOMPATIBLE:
                    # an explicit release between the two statements ends the interval
                    released = False
                    for j in range(prev[2] + 1, i):
                        mid = rows[j]["text"]
                        if obj in mid or (obj == "竹籃" and ("籃" in mid)):
                            if RELEASE[family].search(mid) and not any(s == state for _, s in _states(mid)):
                                released = True
                                break
                    if not released:
                        out.append({"sid": r["sid"], "slot": "object_state", "source": SOURCE,
                                    "focus": obj, "ranked": [[prev[1]]]})
                last[key] = (state, r["sid"], i)
                chapter_of[key] = chapter
    # one proposal per sentence
    seen = set()
    uniq = []
    for p in out:
        if p["sid"] in seen:
            continue
        seen.add(p["sid"])
        uniq.append(p)
    return uniq
