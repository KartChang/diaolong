"""Time relation: elapsed duration versus stated clock, and a dawn anchor versus a completed morning.

Each claim becomes an allowed interval on a day line (hours). A review is proposed only when the
interval implied by the earlier statement plus the elapsed duration does not overlap the interval
stated later. A counterexample is any text that makes the intervals overlap: a longer elapsed time,
a later arrival clock, or an explicit later time of day before the claim.
Generic time words only. No sentence ids or work-specific names.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

SOURCE = "time_relation"

# 時辰 centres. 正 is the middle of the double-hour.
SHICHEN = {"子": 0, "丑": 2, "寅": 4, "卯": 6, "辰": 8, "巳": 10, "午": 12, "未": 14, "申": 16, "酉": 18, "戌": 20, "亥": 22}
CLOCK_RE = re.compile(r"([子丑寅卯辰巳午未申酉戌亥])(正|初)")
ELAPSED_RE = re.compile(r"(近|約|大約|差不多)?([一二兩三四五六七八九十半]+)個?時辰")
NUM = {"半": 0.5, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

DAWN_RE = re.compile(r"清晨|天剛透亮|天剛亮|黎明|破曉")
MORNING_DONE_RE = re.compile(r"(?<![上中下傍昨前每])一上午|整個上午|一早上")
LATER_DAY_RE = re.compile(r"中午|午時|午後|下午|傍晚|黃昏|入夜|晚上|日頭偏西|太陽偏西")
PAST_RE = re.compile(r"昨天|昨日|前日|那天|平日|每天|往常|從前|以前|當年")


def _clock_interval(text: str) -> Optional[Tuple[float, float, str]]:
    m = CLOCK_RE.search(text)
    if not m:
        return None
    centre = SHICHEN[m.group(1)]
    if m.group(2) == "正":
        return centre - 0.5, centre + 0.5, m.group(0)
    # 初 is the start of the double-hour; allow the first hour
    start = centre - 1
    return start, start + 1.0, m.group(0)


def _elapsed_hours(text: str) -> Optional[Tuple[float, float]]:
    m = ELAPSED_RE.search(text)
    if not m:
        return None
    n = NUM.get(m.group(2))
    if n is None:
        return None
    hours = n * 2.0
    if m.group(1):
        return hours - 1.0, hours + 0.5
    return hours - 0.5, hours + 0.5


def _overlap(a: Tuple[float, float], b: Tuple[float, float]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]


def time_proposals(rows: List[Dict[str, Any]], mode: str = "live") -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, r in enumerate(rows):
        t = r["text"]
        # 1) elapsed 時辰 between an earlier clock and a later clock
        elapsed = _elapsed_hours(t)
        arrival = _clock_interval(t)
        if elapsed and arrival and not PAST_RE.search(t):
            chapter = r.get("scene")
            for j in range(i - 1, max(-1, i - 8), -1):
                if rows[j].get("scene") != chapter:
                    break
                start = _clock_interval(rows[j]["text"])
                if not start:
                    continue
                implied = (start[0] + elapsed[0], start[1] + elapsed[1])
                stated = (arrival[0], arrival[1])
                if not _overlap(implied, stated):
                    out.append({"sid": r["sid"], "slot": "time_interval", "source": SOURCE, "focus": arrival[2],
                                "ranked": [[rows[j]["sid"]]]})
                break
        # 2) chapter opens at dawn, and a later sentence claims a completed morning, before any later time of day
        if MORNING_DONE_RE.search(t) and not PAST_RE.search(t):
            chapter = r.get("scene")
            first = None
            later = False
            for j in range(i):
                if rows[j].get("scene") != chapter:
                    continue
                if first is None:
                    first = j
                if LATER_DAY_RE.search(rows[j]["text"]):
                    later = True
            if first is not None and DAWN_RE.search(rows[first]["text"]) and not later and not LATER_DAY_RE.search(t):
                out.append({"sid": r["sid"], "slot": "time_interval", "source": SOURCE, "focus": "一上午",
                            "ranked": [[rows[first]["sid"]]]})
    return out
