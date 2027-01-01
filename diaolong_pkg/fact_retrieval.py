"""Entity- and object-keyed retrieval of earlier-chapter facts.

For a target chapter, collect the names, aliases, objects and places it mentions, pull every
earlier sentence that mentions one of them, group those sentences by entity, retain distinct
occurrences, and keep the first and latest mentions. Selection policies then apply a per-entity
cap, a global character cap, or neither. Deterministic; no model is called.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .fact_sheet import TOKEN_PER_CHAR, discover_names, render_entry
from .object_state import _objects
from .r6_names.names import ALIAS, extract as extract_names

HAN = re.compile(r"[\u4e00-\u9fff]")
PLACE_RE = re.compile(
    r"[\u4e00-\u9fff]{1,4}(?:街|巷|房|院|樓|店|鋪|舖|谷|山|廊|井|堂|廳|閣|橋|寺|廟|鎮|縣|城|門|窗|坡|溪|河)"
)
STOP_GRAMS = set("的了是在我你他她它們有和就都而及與或也被把讓給對從到說道問著過還又再很不沒這那一個上下中裡為以於之其並且但因所如果因為所以然後已經可以沒有什麼自己知道看見聽見")

OBJECT_SUFFIX = re.compile(
    r"[\u4e00-\u9fff]{0,3}(?:箱|盒|籃|牌|簿|書|信|劍|刀|傘|鍬|針|燈|門|鎖|符|袋|包|瓶|罐|繩|鏈|尺|鋤|刀|印|契|紙|布|被|床|桌|椅)"
)


def _han(text: str) -> str:
    return "".join(c for c in text if HAN.match(c))


def _bigrams(text: str) -> Set[str]:
    chars = [c for c in text if HAN.match(c)]
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)}



LEFT_STOP = set("的了是在我你他她它們有和就都而及與或也被把讓給對從到說道問著過還又再很不沒這那一個上下中裡為以於之其並且但因所如果然後已經可以沒有什麼自己知道看見聽見將向往從把被讓使令叫請要會能可就才又再還只都也卻但而與及或並且則乃即便就已曾經正正在正在")


def _trim_left(word: str) -> str:
    """Drop leading function words and verbs so the key is the noun itself."""
    i = 0
    while i < len(word) - 1 and word[i] in LEFT_STOP:
        i += 1
    word = word[i:]
    # keep at most the last 3 characters: modifier + noun
    return word[-3:] if len(word) > 3 else word


def _longest_shared(quote: str, target_text: str) -> int:
    q = "".join(c for c in quote if HAN.match(c))
    best = 0
    for i in range(len(q)):
        n = best + 1
        while i + n <= len(q) and q[i:i + n] in target_text:
            best = n
            n += 1
    return best

def target_keys(sentences: Sequence[Dict[str, Any]], target_chapter: int) -> Dict[str, List[str]]:
    """Named entities, aliases, objects and places mentioned in the target chapter."""
    target = [s for s in sentences if int(s["chapter"]) == target_chapter]
    earlier = [s for s in sentences if int(s["chapter"]) < target_chapter]
    sentences = earlier + target
    names: Set[str] = set(discover_names(sentences))
    aliases: Set[str] = set()
    for s in sentences:
        row = {"uid": s["sid"], "text": s["text"]}
        for m in extract_names(row):
            names.add(m.name)
            if m.kind == "alias":
                aliases.add(m.name)
        for m in ALIAS.finditer(s["text"]):
            aliases.add(m.group(1))
    target_text = "".join(s["text"] for s in target)
    names_in = sorted(n for n in names | aliases if n and n in target_text)

    objects: Set[str] = set()
    for s in target:
        objects.update(_objects(s["text"]))
        for m in OBJECT_SUFFIX.finditer(s["text"]):
            word = m.group(0)
            if len(word) >= 2:
                objects.add(word)
    objects_in = sorted(o for o in objects if o in target_text and len(o) >= 2)

    places = sorted({m.group(0) for s in target for m in PLACE_RE.finditer(s["text"]) if len(m.group(0)) >= 2})

    # repeated n-grams inside the target chapter that also occur earlier
    counts: Counter = Counter()
    for s in target:
        h = _han(s["text"])
        seen = set()
        for n in (2, 3):
            for i in range(len(h) - n + 1):
                seen.add(h[i:i + n])
        counts.update(seen)
    earlier_text = "".join(s["text"] for s in earlier)
    repeats = sorted(
        g for g, c in counts.items()
        if c >= 2 and g in earlier_text and not any(ch in STOP_GRAMS for ch in g)
    )
    keys = []
    for group in (names_in, objects_in, places, repeats):
        for k in group:
            if k not in keys:
                keys.append(k)
    return {
        "names": names_in,
        "objects": objects_in,
        "places": places,
        "repeats": repeats,
        "keys": keys,
    }


def _mentions(text: str, keys: Sequence[str]) -> List[str]:
    return [k for k in keys if k in text]


def candidates(sentences: Sequence[Dict[str, Any]], target_chapter: int, keys: Sequence[str]) -> List[Dict[str, Any]]:
    out = []
    for s in sentences:
        if int(s["chapter"]) >= target_chapter:
            continue
        hit = _mentions(s["text"], keys)
        if not hit:
            continue
        out.append({
            "sid": s["sid"],
            "chapter": int(s["chapter"]),
            "quote": s["text"],
            "kinds": ["ref"],
            "keys": hit,
        })
    return out


def group_and_dedupe(
    cands: Sequence[Dict[str, Any]], *, keep_occurrences: bool = False
) -> Dict[str, List[Dict[str, Any]]]:
    """Exact matches only. Live retrieval keeps repeated events at distinct positions."""
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    seen = set()
    for c in cands:
        for k in c["keys"]:
            signature = (k, c["sid"]) if keep_occurrences else (k, c["chapter"], c["quote"])
            if signature not in seen:
                seen.add(signature)
                groups[k].append(c)
    return dict(groups)


def _quote_units(sentences: Sequence[Dict[str, Any]], target_chapter: int) -> Dict[str, list]:
    """Atomic sentence bundles for balanced, same-chapter, multi-sentence quotes."""
    pairs = {"「": "」", "『": "』", "“": "”"}
    expected: List[str] = []
    run: list = []
    bundles: Dict[str, list] = {}
    chapter = None
    for row in sentences:
        ch = int(row["chapter"])
        if ch >= target_chapter:
            continue
        if ch != chapter:
            chapter, run, expected = ch, [], []
        if expected:
            run.append(row)
        for char in row["text"]:
            if char in pairs:
                if not run:
                    run = [row]
                expected.append(pairs[char])
            elif expected and char == expected[-1]:
                expected.pop()
        if not expected and run:
            if len(run) > 1:
                for member in run:
                    bundles[member["sid"]] = run
            run = []
    return bundles


def _anchors(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """First and latest mentions, which may not be states."""
    if not rows:
        return []
    picked = [rows[0]]
    if rows[-1]["sid"] != rows[0]["sid"]:
        picked.append(rows[-1])
    return picked


def select_policy(
    groups: Dict[str, List[Dict[str, Any]]],
    keys: Sequence[str],
    per_entity: Optional[int] = None,
    global_cap: Optional[int] = None,
    neighbours: bool = False,
    sentences: Optional[Sequence[Dict[str, Any]]] = None,
    target_chapter: Optional[int] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    if per_entity is not None and per_entity < 0:
        raise ValueError("per_entity must be nonnegative")
    if global_cap is not None and global_cap < 0:
        raise ValueError("global_cap must be nonnegative")
    chosen: Dict[str, Dict[str, Any]] = {}
    order = {k: i for i, k in enumerate(keys)}
    for key in sorted(groups, key=lambda k: order.get(k, 10**6)):
        rows = groups[key]
        if per_entity is None:
            picked = list(rows)
        else:
            anchors = _anchors(rows)
            picked = list(anchors)
            for row in reversed(rows):
                if len(picked) >= per_entity:
                    break
                if all(row["sid"] != p["sid"] for p in picked):
                    picked.append(row)
            picked = picked[:per_entity]
        for row in picked:
            chosen.setdefault(row["sid"], row)

    if neighbours and sentences is not None and target_chapter is not None:
        index = [s for s in sentences if int(s["chapter"]) < target_chapter]
        pos = {s["sid"]: i for i, s in enumerate(index)}
        extra = []
        for sid in list(chosen):
            i = pos.get(sid)
            if i is None:
                continue
            for j in (i - 1, i + 1):
                if 0 <= j < len(index) and index[j]["chapter"] == index[i]["chapter"]:
                    extra.append(index[j])
        for s in extra:
            chosen.setdefault(s["sid"], {
                "sid": s["sid"], "chapter": int(s["chapter"]), "quote": s["text"], "kinds": ["near"], "keys": [],
            })

    pos = {s["sid"]: i for i, s in enumerate(sentences or [])}

    def manuscript(e):
        # S100 precedes S99 in lexical order. Use source order, with numeric fallback.
        sid = e["sid"]
        tail = sid.rsplit(".S", 1)[-1]
        return (int(e["chapter"]), pos.get(sid, int(tail) if tail.isdigit() else 0), sid)

    selected = sorted(chosen.values(), key=manuscript)
    ranked = selected
    if global_cap is not None:
        # Prefer anchors: sentences that are the first or latest mention of some key.
        anchor_ids = set()
        for rows in groups.values():
            for row in _anchors(rows):
                anchor_ids.add(row["sid"])
        target_text = "".join(
            s["text"] for s in (sentences or []) if target_chapter is not None and int(s["chapter"]) == target_chapter
        )
        target_grams = _bigrams(target_text)

        def relevance(e):
            grams = _bigrams(e["quote"])
            overlap = len(grams & target_grams)
            phrase = _longest_shared(e["quote"], target_text)
            return overlap + (phrase * phrase // 4 if phrase >= 4 else 0)

        ranked = sorted(
            selected,
            key=lambda e: (-relevance(e), 0 if e["sid"] in anchor_ids else 1, -e["chapter"], manuscript(e)),
        )
    bundles = (_quote_units(sentences, target_chapter)
               if sentences is not None and target_chapter is not None else {})
    filled: Dict[str, Dict[str, Any]] = {}
    visited = set()
    used = extra_rows = skipped_bundles = 0
    for e in ranked:
        sid = e["sid"]
        if sid in visited:
            continue
        source_rows = bundles.get(sid, ())
        if source_rows:
            members = [chosen.get(r["sid"]) or {
                "sid": r["sid"], "chapter": int(r["chapter"]), "quote": r["text"],
                "kinds": ["quote_context"], "keys": [],
            } for r in source_rows]
        else:
            members = [e]
        visited.update(x["sid"] for x in members)
        cost = sum(len(render_entry(x)) + 1 for x in members)
        if global_cap is not None and used + cost > global_cap:
            skipped_bundles += int(bool(source_rows))
            continue
        used += cost
        for member in members:
            filled[member["sid"]] = member
            extra_rows += int(member["sid"] not in chosen)
    selected = sorted(filled.values(), key=manuscript)
    chars = sum(len(render_entry(e)) + 1 for e in selected)
    stats = {
        "selected": len(selected),
        "quote_context_added": extra_rows,
        "quote_units_over_budget": skipped_bundles,
        "chars": chars,
        "token_estimate": round(chars * TOKEN_PER_CHAR),
        "per_entity": per_entity,
        "global_cap": global_cap,
        "neighbours": neighbours,
    }
    return selected, stats


def prefix_chars(sentences: Sequence[Dict[str, Any]], target_chapter: int) -> int:
    return sum(len(s["text"]) + len(s["sid"]) + 1 for s in sentences if int(s["chapter"]) < target_chapter)


def retrieve(
    sentences: Sequence[Dict[str, Any]],
    target_chapter: int,
    per_entity: Optional[int] = None,
    global_cap: Optional[int] = None,
    neighbours: bool = False,
) -> Dict[str, Any]:
    sentences = [s for s in sentences if int(s["chapter"]) <= target_chapter]
    if len({s["sid"] for s in sentences}) != len(sentences):
        raise ValueError("duplicate sentence id in the visible manuscript")
    info = target_keys(sentences, target_chapter)
    cands = candidates(sentences, target_chapter, info["keys"])
    groups = group_and_dedupe(cands, keep_occurrences=True)
    selected, stats = select_policy(
        groups, info["keys"], per_entity, global_cap, neighbours, sentences, target_chapter
    )
    prefix = prefix_chars(sentences, target_chapter)
    stats["prefix_chars"] = prefix
    stats["prefix_tokens"] = round(prefix * TOKEN_PER_CHAR)
    stats["sheet_over_prefix"] = round(stats["chars"] / prefix, 4) if prefix else None
    stats["candidates"] = len(cands)
    stats["keys"] = len(info["keys"])
    return {"target_chapter": target_chapter, "keys": info, "entries": selected, "stats": stats}
