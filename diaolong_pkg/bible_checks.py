"""Bible-seeded ability checks.

From the author's setting files, collect perception abilities whose trigger is stated as physical contact
(e.g. a rule sentence saying the user must touch the target). For each chapter sentence that shows the
ability being used, look back a few sentences in the same chapter for a contact event. If none is stated,
nominate the sentence for review, citing the bible line as the rule source (recorded in notes).
Generic vocabulary only; no work-specific names.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from .bible_ledger import build_bible_ledger

PERCEIVE_ABILITY_RE = re.compile(r"聽見|聽懂|聽到|心聲|念頭|讀心")
CONTACT_TRIGGER_RE = re.compile(r"手貼|貼著|貼上|碰到|碰上|接觸|觸碰|按上|按住|掌心|指尖|握住|搭上")
# a thought word alone is often the protagonist's own thought; require an animal mind-reading cue
USE_RE = re.compile(r"心聲|念頭|腦海")
ANIMAL_CUE_RE = re.compile(r"心聲|牠|它")
CONTACT_EVENT_RE = re.compile(r"貼|碰|觸|按上|按住|按著|掌心|指尖|指腹|握住|搭上|摸|撫|摟|抱|挨著|靠著|擦過|蹭|舔|扶|覆|搭")
# 「隔著皮毛」 is still contact (the setting says contact through fur counts), so only separation counts
DISTANCE_RE = re.compile(r"遠處|數步之外|幾步之外|不遠處|離得遠|沒有碰|沒碰|未碰|不曾碰")


def bible_contact_rules(path) -> List[Dict[str, Any]]:
    rules = []
    for e in build_bible_ledger(path):
        t = e["text"]
        # a rule states the trigger and the perception as a condition, not a past event
        m = CONTACT_TRIGGER_RE.search(t)
        if m and re.search(r"(便|就|才|即可)能?(聽見|聽懂|聽到)", t[m.end(): m.end() + 30]):
            rules.append(e)
    return rules


def bible_contact_proposals(rows: List[Dict[str, Any]], rules: List[Dict[str, Any]], mode: str = "live",
                            lookback: int = 6) -> List[Dict[str, Any]]:
    if not rules:
        return []
    out = []
    for i, r in enumerate(rows):
        t = r["text"]
        if not USE_RE.search(t) or not ANIMAL_CUE_RE.search(t) or t.lstrip().startswith(("『", "「")):
            continue
        # rule statements and explicit non-perception are not uses of the ability
        if re.search(r"只要|必須|才能|便能|聽不見|聽不到", t):
            continue
        # the narration must say the protagonist receives the thought, not merely mention one
        if not re.search(r"她|他|腦海|聽見|傳來|傳進|落在|湧進|撞進", t):
            continue
        prev = [rows[j] for j in range(max(0, i - lookback), i) if rows[j].get("scene") == r.get("scene")]
        ctx = " ".join(x["text"] for x in prev) + " " + t
        if CONTACT_EVENT_RE.search(ctx) and not DISTANCE_RE.search(t):
            continue
        ranked = [[x["sid"]] for x in prev[::-1]]
        out.append({"sid": r["sid"], "slot": "bible_contact", "source": "bible_ledger", "focus": "",
                    "ranked": ranked, "bible_rules": [f"{x['source']}:{x['line']}" for x in rules]})
    return out
