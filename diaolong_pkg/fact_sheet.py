"""Deterministic fact-sheet extractor.

From the chapters before a target chapter, collect compact entries. Each entry keeps its source
sentence id and quotes that sentence verbatim. Entries relevant to the target chapter are chosen by
entity and keyword overlap, under a character cap. No model is called.

Version 2 widens what counts as a fact: quoted speech, including a quote that continues across
sentence boundaries, with a resolved speaker when one is stated; plain declarative sentences about
a named entity or an object; counts and quantities; ordinal and position statements; plus the
original marker kinds (action, time, names, abilities and rules).
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

KINDS = ("speech", "action", "time", "ordinal", "object", "name", "ability", "state", "quantity", "position")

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
QUANTITY_RE = re.compile(
    r"([一二三四五六七八九十百千萬兩\d]+(?:個|本|隻|只|條|張|塊|枚|把|間|盞|頁|人|位|兩|錢|斤|噸|公尺|步|丈|尺|寸|碗|包|束|顆|根|片|座|扇|匹|頭|輛|封|份|道|層))"
)
POSITION_RE = re.compile(
    r"(前面|後面|前頭|後頭|左邊|右邊|左側|右側|上方|下方|裡面|外面|裡頭|外頭|中間|對面|旁邊|底下|盡頭|最裡|最外|第[一二三四五六七八九十\d]+頁)"
)
STATE_RE = re.compile(r"(是|有|在|沒有|不是|仍|還|已經|只剩|剩下|擺著|放著|躺著|停在|留著|寫著|刻著|蓋著)")

STOP = set("的了是在我你他她它們有和就都而及與或也被把讓給對從到說道問著過還又再很不沒這那一個上下中裡為以於之其並且但因所如果因為所以然後已經可以沒有什麼自己知道看見聽見")

TOKEN_PER_CHAR = 2.58

OPEN_Q = "「『"
CLOSE_Q = "」』"
SPEAKER_RE = re.compile(r"([\u4e00-\u9fff]{1,4}?)(說|問|道|答|喊|叫|低聲道|笑道)[，,：:「『]?")
PRONOUNS = {"他", "她", "牠", "它", "我", "你", "妳"}


def classify(text: str) -> List[str]:
    """Original marker kinds, kept for version 1 behaviour and tests."""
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


def discover_names(sentences: Sequence[Dict[str, Any]]) -> List[str]:
    """Names stated as speakers at least twice, longest first. Deterministic."""
    counts: Counter = Counter()
    for s in sentences:
        text = s["text"]
        for m in SPEAKER_RE.finditer(text):
            who = m.group(1)
            if who and who not in PRONOUNS and len(who) >= 2:
                counts[who] += 1
        m2 = re.match(r"([\u4e00-\u9fff]{2,3})(把|將|從|在|看|走|站|坐|回|拿|推|抬|低|轉)", text)
        if m2:
            counts[m2.group(1)] += 1
    names = [n for n, c in counts.items() if c >= 2 and not any(ch in STOP for ch in n[:1])]
    names.sort(key=lambda n: (-len(n), n))
    return names


def _speaker_in(text: str, names: Sequence[str]) -> Optional[str]:
    best = None
    for m in SPEAKER_RE.finditer(text):
        who = m.group(1)
        for n in names:
            if who.endswith(n) or n in who:
                best = n
    if best:
        return best
    for n in names:
        if n in text and SAY_RE.search(text):
            return n
    return None


def annotate(sentences: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Attach quote state and speaker to each sentence, in manuscript order."""
    names = discover_names(sentences)
    out = []
    in_quote = False
    quote_speaker: Optional[str] = None
    last_named: Optional[str] = None
    for s in sentences:
        text = s["text"]
        started_inside = in_quote
        speaker = _speaker_in(text, names)
        mentioned = [n for n in names if n in text]
        if speaker:
            last_named = speaker
        elif len(mentioned) == 1:
            last_named = mentioned[0]
        opens = sum(text.count(c) for c in OPEN_Q)
        closes = sum(text.count(c) for c in CLOSE_Q)
        is_speech = started_inside or opens > 0 or bool(SAY_RE.search(text))
        if speaker is None and is_speech:
            speaker = quote_speaker if started_inside else (mentioned[0] if len(mentioned) == 1 else last_named)
        if started_inside and quote_speaker:
            speaker = speaker or quote_speaker
        depth = in_quote
        for ch in text:
            if ch in OPEN_Q:
                depth = True
            elif ch in CLOSE_Q:
                depth = False
        if opens and not started_inside:
            quote_speaker = speaker
        in_quote = depth
        if not in_quote:
            quote_speaker = None
        out.append({**s, "speech": is_speech, "speaker": speaker if is_speech else None, "names": mentioned,
                    "quote_open": started_inside, "opens_quote": opens > 0})
    return out


def classify_v2(row: Dict[str, Any], names: Sequence[str]) -> List[str]:
    text = row["text"]
    kinds = classify(text)
    if row.get("speech") and "speech" not in kinds:
        kinds.insert(0, "speech")
    if QUANTITY_RE.search(text):
        kinds.append("quantity")
    if POSITION_RE.search(text):
        kinds.append("position")
    named = any(n in text for n in names)
    if "state" not in kinds and STATE_RE.search(text) and (named or OBJECT_RE.search(text) or "「" not in text):
        if named or len(text) >= 8:
            kinds.append("state")
    # stable order
    order = {k: i for i, k in enumerate(KINDS)}
    return sorted(set(kinds), key=lambda k: order[k])


def extract_entries(sentences: Sequence[Dict[str, Any]], before_chapter: int, version: int = 2) -> List[Dict[str, Any]]:
    """Entries from chapters strictly before before_chapter, in manuscript order."""
    if version == 1:
        entries = []
        for s in sentences:
            if int(s["chapter"]) >= before_chapter:
                continue
            kinds = classify(s["text"])
            if not kinds:
                continue
            entries.append({"sid": s["sid"], "chapter": int(s["chapter"]), "kinds": kinds, "quote": s["text"]})
        return entries
    # Resolve a prior statement only from the prefix, never a later chapter.
    earlier = [s for s in sentences if int(s["chapter"]) < before_chapter]
    rows = annotate(earlier)
    names = discover_names(earlier)
    entries = []
    for s in rows:
        if int(s["chapter"]) >= before_chapter:
            continue
        kinds = classify_v2(s, names)
        if not kinds:
            continue
        entry = {"sid": s["sid"], "chapter": int(s["chapter"]), "kinds": kinds, "quote": s["text"]}
        if s.get("speaker"):
            entry["speaker"] = s["speaker"]
        entry["_quote_open"] = bool(s.get("quote_open"))
        entries.append(entry)
    # A quote that runs across sentence boundaries is one unit: the continuation
    # carries the words, the opening sentence carries the speaker.
    group = None
    for e in entries:
        if e.pop("_quote_open", False) and group is not None:
            e["quote_group"] = group
        else:
            group = e["sid"]
            if "speech" in e["kinds"]:
                e["quote_group"] = group
    return entries


def render_entry(e: Dict[str, Any]) -> str:
    who = f" <{e['speaker']}>" if e.get("speaker") else ""
    return f"{e['sid']} [{','.join(e['kinds'])}]{who} {e['quote']}"


def _keywords(text: str) -> set:
    chars = [c for c in text if "\u4e00" <= c <= "\u9fff"]
    grams = set()
    for n in (2, 3):
        for i in range(len(chars) - n + 1):
            g = "".join(chars[i:i + n])
            if any(c in STOP for c in g):
                continue
            grams.add(g)
    return grams



def _phrase_hits(quote: str, target_text: str) -> int:
    """Count shared runs of at least 4 Han characters. A repeated line is strong evidence."""
    q = "".join(c for c in quote if "\u4e00" <= c <= "\u9fff")
    best = 0
    for i in range(len(q)):
        n = best + 1
        while i + n <= len(q) and q[i:i + n] in target_text:
            best = n
            n += 1
    return best * best // 4 if best >= 4 else 0

def select_entries(
    entries: Sequence[Dict[str, Any]],
    target_text: str,
    cap_chars: int = 1500,
    version: int = 2,
    names: Optional[Sequence[str]] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Keep entries overlapping the target chapter, highest score first, under the cap."""
    if version == 1:
        target = _grams(target_text)
        scored = []
        for i, e in enumerate(entries):
            overlap = len(_grams(e["quote"]) & target)
            if overlap:
                scored.append((-overlap, i, e))
    else:
        target_bi = _grams(target_text)
        target_kw = _keywords(target_text)
        names = list(names or [])
        target_names = {n for n in names if n in target_text}
        scored = []
        for i, e in enumerate(entries):
            quote = e["quote"]
            kw = len(_keywords(quote) & target_kw)
            bi = len(_grams(quote) & target_bi)
            ent = sum(1 for n in target_names if n in quote or e.get("speaker") == n)
            score = kw + bi + 3 * ent + _phrase_hits(quote, target_text)
            if score:
                scored.append((-score, i, e))
    scored.sort()
    chosen = []
    used = 0
    picked = set()
    by_group = {}
    if version != 1:
        for i, e in enumerate(entries):
            if e.get("quote_group"):
                by_group.setdefault(e["quote_group"], []).append(i)
    for _, i, e in scored:
        if i in picked:
            continue
        members = by_group.get(e.get("quote_group"), [i]) if version != 1 else [i]
        members = [j for j in members if j not in picked]
        cost = sum(len(render_entry(entries[j])) + 1 for j in members)
        if used + cost > cap_chars:
            continue
        for j in members:
            chosen.append((j, entries[j]))
            picked.add(j)
        used += cost
    chosen.sort(key=lambda x: x[0])
    selected = [e for _, e in chosen]
    stats = {
        "candidates": len(entries),
        "overlapping": len(scored),
        "selected": len(selected),
        "chars": used,
        "token_estimate": round(used * TOKEN_PER_CHAR),
        "cap_chars": cap_chars,
        "version": version,
    }
    return selected, stats


def build_fact_sheet(
    sentences: Sequence[Dict[str, Any]], target_chapter: int, cap_chars: int = 1500, version: int = 2
) -> Dict[str, Any]:
    sentences = [s for s in sentences if int(s["chapter"]) <= target_chapter]
    entries = extract_entries(sentences, target_chapter, version=version)
    target_text = "".join(s["text"] for s in sentences if int(s["chapter"]) == target_chapter)
    names = discover_names(sentences) if version != 1 else []
    selected, stats = select_entries(entries, target_text, cap_chars, version=version, names=names)
    return {"target_chapter": target_chapter, "entries": selected, "stats": stats}


def render_sheet(sheet: Dict[str, Any]) -> str:
    return "\n".join(render_entry(e) for e in sheet["entries"])
