"""Ability, restriction and release ledger (Astra round 5, section 2).

An entry records: who can use an ability, on whom, what information, trigger (e.g. contact),
failure / blocking condition, release or exception, time, and source sentence.

Judging a candidate that shows the ability in use:
- conditions that support the use -> quiet (the ability is established);
- a key condition missing -> U; review only when there is a specific doubt;
- an explicit blocking condition active at the same time, with no exception -> contradiction candidate.

The ledger closes wrong judgements, not sentences: a sentence that was wrongly alerted can still be evidence.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

ABILITY_RE = re.compile(r"心聲|念頭|讀心|聽見.{0,10}(心裡|心底)|聽懂.{0,8}(話|心聲)")
CONTACT_RE = re.compile(r"只要手碰|手碰著|碰到|碰上|貼上|貼著|掌心.{0,6}(貼|覆|按)|指尖.{0,6}(碰|貼|滑過)|觸碰|相貼|握住|搭在|摸")
CONTACT_REQUIRED_RE = re.compile(r"只要手碰|碰|貼|相貼|觸碰|掌心|指尖|指腹|手下|按住|按.{0,3}腿|握住|搭在|覆上|摸")
BREAK_CONTACT_RE = re.compile(r"縮手|斷開觸碰|鬆開手|離開.{0,4}身")
ISOLATION_RE = re.compile(r"全程隔離|完全隔絕|隔絕.{0,6}(無法|不能)|無論如何.{0,6}(聽不見|無法)|沒有例外|毫無例外|任何情況.{0,6}(不能|無法)")
RULE_STATEMENT_RE = re.compile(r"只要.{0,12}才|必須.{0,8}才|得.{0,6}才聽得")
NOT_HEARD_RE = re.compile(r"(什麼|任何).{0,4}(念頭|心聲).{0,3}(也|都)?(聽不見|聽不到)|聽不見任何|沒有聽見|聽不到")
USE_RE = re.compile(r"心聲|念頭|腦海裡響|傳進她腦海|湧進|聽見")


def build_ledger(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find sentences that establish a perception ability and its conditions."""
    ledger = []
    for i, r in enumerate(rows):
        t = r["text"]
        if not ABILITY_RE.search(t):
            continue
        window = " ".join(x["text"] for x in rows[max(0, i - 1): i + 3])
        ledger.append({
            "source_sid": r["sid"],
            "user": "narrator_protagonist" if re.search(r"她|他", window) else None,
            "target": "living_beings" if re.search(r"活物|牠|他|她", window) else None,
            "information": "inner_thoughts",
            "trigger": "contact" if CONTACT_RE.search(window) else None,
            "failure": "contact_broken" if BREAK_CONTACT_RE.search(window) else None,
            "release": None,
            "time": None,
            "isolation_stated": bool(ISOLATION_RE.search(window)),
        })
    return ledger


def judge_ability_use(rows: List[Dict[str, Any]], idx: int, ledger: List[Dict[str, Any]], mode: str = "live") -> Dict[str, Any]:
    """Judge whether a candidate sentence that shows the ability is supported by the ledger."""
    cand = rows[idx]
    visible = [e for e in ledger if e["source_sid"] != cand["sid"]
               and (mode == "final" or _pos(rows, e["source_sid"]) < idx)]
    if not visible:
        return {"pred": "U", "action": "quiet", "reason": "ability_not_established_in_visible_text", "sources": []}
    # contact may be stated a few sentences earlier in the same scene and continue until broken
    back = []
    rule_sids = {e["source_sid"] for e in ledger}
    for j in range(idx, max(-1, idx - 8), -1):
        if rows[j]["scene"] != cand["scene"]:
            break
        # a sentence that states the restriction ("only when touching") is not itself a contact event
        if not (rows[j]["sid"] in rule_sids and RULE_STATEMENT_RE.search(rows[j]["text"])):
            back.append(rows[j]["text"])
        if BREAK_CONTACT_RE.search(rows[j]["text"]) and "沒有縮手" not in rows[j]["text"]:
            break
    context = " ".join(back + [x["text"] for x in rows[idx + 1: idx + 2]])
    sources = [e["source_sid"] for e in visible][:3]
    if NOT_HEARD_RE.search(cand["text"]):
        return {"pred": "S", "action": "quiet", "reason": "candidate_does_not_perceive", "sources": sources}
    if any(e["isolation_stated"] for e in visible) and ISOLATION_RE.search(context):
        return {"pred": "C", "action": "review", "reason": "explicit_isolation_without_exception", "sources": sources}
    needs_contact = any(e["trigger"] == "contact" for e in visible)
    if needs_contact and not CONTACT_REQUIRED_RE.search(context):
        return {"pred": "U", "action": "review", "reason": "contact_required_but_no_contact_stated", "sources": sources}
    return {"pred": "S", "action": "quiet", "reason": "ability_conditions_supported", "sources": sources}


def _pos(rows, sid):
    for i, r in enumerate(rows):
        if r["sid"] == sid:
            return i
    return -1


def _in_inner_quote(rows: List[Dict[str, Any]], idx: int) -> bool:
    t = rows[idx]["text"]
    if "『" in t:
        return True
    for j in range(idx - 1, max(-1, idx - 4), -1):
        if "』" in rows[j]["text"]:
            return False
        if "『" in rows[j]["text"]:
            return True
    return False


def shows_ability_use(rows: List[Dict[str, Any]], idx: int) -> bool:
    """The candidate shows the ability if it mentions hearing thoughts, or if it is (inside) an inner-thought
    quotation 『...』 in a book where the ability to hear thoughts is established."""
    t = rows[idx]["text"]
    if USE_RE.search(t):
        return True
    return _in_inner_quote(rows, idx)
