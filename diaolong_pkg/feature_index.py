"""Cheap full-text feature index for nomination without a generative model (Astra round 4, step 2).

The index records, per sentence, quoted strings and the wording around them:
- inscription / record wording (刻著, 刻有, 寫著, 深刻著, 辨出 ...) -> attribute "inscription"
- seal wording (印文, 私印, 蓋著) -> attribute "seal_text"
- a quoted string directly followed by an object noun (「X」古碑) -> attribute "appellation"
- naming verbs (名叫, 叫做, 稱為, 改名, 改刻 ...) -> attribute "name" or "recarved"

Each record keeps raw string, object noun, entity candidates, attribute, chapter order (valid time proxy),
narrator/speaker hint and source sentence id separately. When the referent is uncertain, all possible
entity links are kept and none is merged into a definite fact.

Nothing here depends on specific names, chapter numbers or case ids.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence

QUOTE_RE = re.compile(r"[「『]([^「」『』]{1,12})[」』]")
INSCRIBE_RE = re.compile(r"刻著|刻有|深刻著|刻了|寫著|寫有|記載|辨出|辨得|題著")
RECARVE_RE = re.compile(r"改刻|重刻|重新刻|磨去.{0,6}刻|剷去.{0,6}刻")
SEAL_RE = re.compile(r"印文|私印|印章|蓋著|鈐")
NAMING_RE = re.compile(r"名叫|叫做|叫作|稱為|稱作|喚作|人稱|改名|原名|本名")
# object nouns, longest first so 古碑 wins over 碑
OBJECT_NOUNS = [
    "古碑", "殘碑", "斷碑", "石碑", "墓碑", "界碑", "碑",
    "私印", "印章", "印",
    "牌匾", "匾額", "匾", "門楣", "牌坊",
    "木牌", "腰牌", "銅牌", "牌",
    "石樁", "測樁", "木匣", "木盒", "銅扣", "標籤",
]
# nouns that refer to the same kind of object (used only to propose links, never to merge facts)
OBJECT_FAMILIES = {
    "stele": {"古碑", "殘碑", "斷碑", "石碑", "墓碑", "界碑", "碑"},
    "seal": {"私印", "印章", "印"},
    "plaque": {"牌匾", "匾額", "匾", "門楣", "牌坊"},
    "tablet": {"木牌", "腰牌", "銅牌", "牌"},
}
_NOUN_ALT = "|".join(sorted(map(re.escape, OBJECT_NOUNS), key=len, reverse=True))
APPELLATION_RE = re.compile(r"[「『]([^「」『』]{1,12})[」』](" + _NOUN_ALT + r")")
NOUN_RE = re.compile(_NOUN_ALT)


def family_of(noun: str) -> str:
    for fam, members in OBJECT_FAMILIES.items():
        if noun in members:
            return fam
    return noun


def _speaker_hint(sentence: str) -> str:
    if "『" in sentence:
        return "character_inner_or_quoted"
    if "「" in sentence and re.search(r"道|說|問|喊|答", sentence):
        return "character_speech"
    return "narration"


def extract_records(sentences: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """sentences: dicts with sid, chapter, para, text (stable sentence ids)."""
    records: List[Dict[str, Any]] = []
    s_index = {s["sid"]: i for i, s in enumerate(sentences)}
    records_pos = records
    # running list of object mentions per family, for candidate linking
    mentions: List[Dict[str, Any]] = []
    for s in sentences:
        text = s["text"]
        for m in NOUN_RE.finditer(text):
            mentions.append({"sid": s["sid"], "chapter": s["chapter"], "noun": m.group(0), "family": family_of(m.group(0))})
        seen_spans = set()
        for m in APPELLATION_RE.finditer(text):
            raw, noun = m.group(1), m.group(2)
            seen_spans.add(m.span(1))
            records.append(_record(s, raw, noun, "appellation", "quoted_plus_noun"))
        for m in QUOTE_RE.finditer(text):
            if m.span(1) in seen_spans:
                continue
            raw = m.group(1)
            before = text[max(0, m.start() - 14): m.start()]
            window = text[max(0, m.start() - 30): m.end() + 6]
            attr: Optional[str] = None
            cue = None
            if RECARVE_RE.search(window):
                attr, cue = "recarved", RECARVE_RE.search(window).group(0)
            elif SEAL_RE.search(window) and not INSCRIBE_RE.search(before):
                attr, cue = "seal_text", SEAL_RE.search(window).group(0)
            elif INSCRIBE_RE.search(before) or INSCRIBE_RE.search(window):
                attr, cue = "inscription", (INSCRIBE_RE.search(before) or INSCRIBE_RE.search(window)).group(0)
            elif SEAL_RE.search(window):
                attr, cue = "seal_text", SEAL_RE.search(window).group(0)
            elif NAMING_RE.search(before):
                attr, cue = "name", NAMING_RE.search(before).group(0)
            elif re.fullmatch(r"[「『]" + re.escape(raw) + r"[」』]。?", text.strip()):
                # a standalone quoted line: inherit the attribute cue from the immediately preceding sentence
                attr, cue = "standalone_quote", None
            if attr is None:
                continue
            nouns = NOUN_RE.findall(window)
            noun = nouns[-1] if nouns else None
            if noun is None:
                i = len(records_pos)
                prev = sentences[s_index[s["sid"]] - 1]["text"] if s_index[s["sid"]] > 0 else ""
                pn = NOUN_RE.findall(prev)
                noun = pn[-1] if pn else None
            records.append(_record(s, raw, noun, attr, cue))
    # standalone quote: look back one sentence for the inscription/seal cue and object noun
    by_sid = {s["sid"]: i for i, s in enumerate(sentences)}
    for r in records:
        if r["attribute"] == "standalone_quote":
            i = by_sid[r["source_sid"]]
            prev = sentences[i - 1]["text"] if i > 0 else ""
            if SEAL_RE.search(prev):
                r["attribute"] = "seal_text"
            elif INSCRIBE_RE.search(prev):
                r["attribute"] = "inscription"
            else:
                r["attribute"] = "quoted_unknown"
            nouns = NOUN_RE.findall(prev)
            r["object_noun"] = nouns[-1] if nouns else None
            r["cue"] = "previous_sentence"
    records = [r for r in records if r["attribute"] != "quoted_unknown"]
    for r in records:
        r["entity_candidates"] = _link(r, mentions)
        r["link_status"] = "unique" if len(r["entity_candidates"]) == 1 else ("none" if not r["entity_candidates"] else "ambiguous")
    return records


def _record(s, raw, noun, attr, cue):
    return {
        "raw": raw,
        "object_noun": noun,
        "attribute": attr,
        "cue": cue,
        "chapter": s["chapter"],
        "para": s.get("para"),
        "valid_time": None,  # story time unknown unless stated; chapter order is kept separately
        "narrator": _speaker_hint(s["text"]),
        "source_sid": s["sid"],
        "source_text": s["text"],
    }


def _link(rec: Dict[str, Any], mentions: List[Dict[str, Any]]) -> List[str]:
    """Candidate entity links: earlier mentions of the same object family, nearest first, plus same-sentence noun.
    Returns mention ids like 'stele@C06.S68'. Keeps several when uncertain."""
    noun = rec.get("object_noun")
    fam = family_of(noun) if noun else None
    if fam is None:
        # appellation without noun cannot happen; inscription without noun: use any family mentioned in the sentence
        nouns = NOUN_RE.findall(rec["source_text"])
        fam = family_of(nouns[-1]) if nouns else None
    if fam is None:
        return []
    cands = [m for m in mentions if m["family"] == fam and (m["chapter"], m["sid"]) <= (rec["chapter"], rec["source_sid"])]
    # group by family; keep distinct earlier mention sentences (up to 3 nearest) as possible links
    ids: List[str] = []
    for m in reversed(cands):
        key = f"{fam}@{m['sid']}"
        if key not in ids:
            ids.append(key)
        if len(ids) >= 3:
            break
    return ids


def nominate_appellation_conflicts(records: Sequence[Dict[str, Any]], mode: str = "manuscript") -> List[Dict[str, Any]]:
    """Nominate quoted-string + object-noun uses whose string differs from an inscription of the same object family.

    mode 'writing': only earlier sentences are visible. mode 'manuscript': the whole book is visible.
    Output nominations carry the candidate sentence, the compared records and the differing attributes.
    """
    noms: List[Dict[str, Any]] = []
    for r in records:
        if r["attribute"] != "appellation":
            continue
        fam = family_of(r["object_noun"])
        related = []
        for o in records:
            if o is r or o["attribute"] not in ("inscription", "seal_text", "recarved", "name"):
                continue
            if mode == "writing" and (o["chapter"], o["source_sid"]) > (r["chapter"], r["source_sid"]):
                continue
            ofam = family_of(o["object_noun"]) if o["object_noun"] else None
            same_family = ofam == fam
            related.append({**{k: o[k] for k in ("raw", "object_noun", "attribute", "source_sid", "chapter")},
                            "same_family": same_family, "same_raw": o["raw"] == r["raw"]})
        diff_same_family = [x for x in related if x["same_family"] and not x["same_raw"] and x["attribute"] in ("inscription", "recarved")]
        same_raw_other = [x for x in related if x["same_raw"] and not x["same_family"]]
        if diff_same_family or same_raw_other:
            noms.append({
                "source": "feature_index",
                "sid": r["source_sid"],
                "slot": "appellation_vs_inscription",
                "raw": r["raw"],
                "object_noun": r["object_noun"],
                "family": fam,
                "chapter": r["chapter"],
                "compared": related,
                "different_inscription_same_family": diff_same_family,
                "same_raw_other_object": same_raw_other,
            })
    return noms
