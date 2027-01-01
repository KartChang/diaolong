"""Deterministic fact-sheet extractor.

From the chapters before a target chapter, collect compact entries. Each entry keeps its source
sentence id and quotes that sentence verbatim. Entries relevant to the target chapter are chosen by
entity overlap, under a character cap. No model is called.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence, Tuple

KINDS = ("speech", "action", "time", "ordinal", "object", "name", "ability")

SPEECH_RE = re.compile(r"[「『][^」』]{1,}")
SAY_RE = re.compile(r"(說|問|答|喊|叫|吼|罵|低語|開口|回道|笑道)")
ACTION_RE = re.compile(
    r"(拿起|拿出|取出|放下|收進|收妥|放進|塞進|交給|遞給|打開|推開|關上|合上|點亮|吹熄|"
    r"拎起|背著|提著|握住|拔出|插入|藏在|鎖在|放在|擱在|走到|離開|推回|夾在)"
)
TIME_RE = re.compile(
    r"(第[一二三四五六七八九十\d]+[天日]|昨天|昨日|前天|前日|今天|今日|明天|翌日|當晚|昨夜|昨晚|"
    r"清晨|早上|上午|中午|午後|下午|傍晚|黃昏|晚上|夜裡|凌晨|[子丑寅卯辰巳午未申酉戌亥][正初]|"
    r"[一二三四五六七八九十\d]+個?時辰|民國[一二三四五六七八九十\d]+年|[一二三四五六七八九十\d]+月[一二三四五六七八九十\d]+日|"
    r"[一二三四五六七八九十\d]+點)"
)
ORDINAL_RE = re.compile(r"(第一|第二|第三|最後|首先|起初|頭一回|第一次|最後一次)")
OBJECT_RE = re.compile(
    r"(收在|放在|放進|收進|交給|持有|帶在|藏在|鎖在|留在|拿著|握著|背著|拎著|夾在|擱在|塞進|貼身)"
)
NAME_RE = re.compile(r"(名叫|叫做|叫作|稱為|稱作|喚作|別名|小名|又名|人稱)")
ABILITY_RE = re.compile(r"(只能|必須|不得|不能|才能|才聽|才看|限制|反噬|只要|便能|能力|規則)")

STOP = set("的了是在我你他她它們有和就都而及與或也被把讓給對從到說道問著過還又再很不沒這那一個上下中裡為以於之其並且但因所如果因為所以然後已經可以沒有什麼自己知道看見聽見")

TOKEN_PER_CHAR = 2.58  # earlier measured ratio of AI tokens to source characters


def classify(text: str) -> List[str]:
    kinds = []
    if SPEECH_RE.search(text) or SAY_RE.search(text):
        kinds.append("speech")
    if ACTION_RE.search(text):
        kinds.append("action")
    if TIME_RE.search(text):
        kinds.append("time")
    if ORDINAL_RE.search(text):
        kinds.append("ordinal")
    if OBJECT_RE.search(text):
        kinds.append("object")
    if NAME_RE.search(text):
        kinds.append("name")
    if ABILITY_RE.search(text):
        kinds.append("ability")
    return kinds


def _grams(text: str) -> set:
    chars = [c for c in text if "\u4e00" <= c <= "\u9fff" and c not in STOP]
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}


def extract_entries(sentences: Sequence[Dict[str, Any]], before_chapter: int) -> List[Dict[str, Any]]:
    """Entries from chapters strictly before before_chapter, in manuscript order."""
    entries = []
    for s in sentences:
        if int(s["chapter"]) >= before_chapter:
            continue
        kinds = classify(s["text"])
        if not kinds:
            continue
        entries.append({
            "sid": s["sid"],
            "chapter": int(s["chapter"]),
            "kinds": kinds,
            "quote": s["text"],
        })
    return entries


def render_entry(e: Dict[str, Any]) -> str:
    return f"{e['sid']} [{','.join(e['kinds'])}] {e['quote']}"


def select_entries(
    entries: Sequence[Dict[str, Any]], target_text: str, cap_chars: int = 1500
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Keep entries that share content bigrams with the target chapter, highest overlap first.

    The cap counts rendered line lengths. Ties keep manuscript order. The result is in manuscript order.
    """
    target = _grams(target_text)
    scored = []
    for i, e in enumerate(entries):
        overlap = len(_grams(e["quote"]) & target)
        if overlap:
            scored.append((-overlap, i, e))
    scored.sort()
    chosen = []
    used = 0
    for _, i, e in scored:
        line = render_entry(e)
        if used + len(line) + 1 > cap_chars:
            continue
        chosen.append((i, e))
        used += len(line) + 1
    chosen.sort(key=lambda x: x[0])
    selected = [e for _, e in chosen]
    stats = {
        "candidates": len(entries),
        "overlapping": len(scored),
        "selected": len(selected),
        "chars": used,
        "token_estimate": round(used * TOKEN_PER_CHAR),
        "cap_chars": cap_chars,
    }
    return selected, stats


def build_fact_sheet(
    sentences: Sequence[Dict[str, Any]], target_chapter: int, cap_chars: int = 1500
) -> Dict[str, Any]:
    entries = extract_entries(sentences, target_chapter)
    target_text = "".join(s["text"] for s in sentences if int(s["chapter"]) == target_chapter)
    selected, stats = select_entries(entries, target_text, cap_chars)
    return {"target_chapter": target_chapter, "entries": selected, "stats": stats}


def render_sheet(sheet: Dict[str, Any]) -> str:
    return "\n".join(render_entry(e) for e in sheet["entries"])
