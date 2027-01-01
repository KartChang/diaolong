"""正文與作品設定集（第 0 章權威事實）的比對。

正文和設定集衝突時分成兩類回報：
- text_error：正文寫錯，應修改正文。
- bible_update_needed：文中明白寫出設定改變，或新寫法在後續章節持續出現，應更新設定集並留下版本紀錄。
正文和前文衝突的情況仍由既有的跨章檢查處理，這裡只處理「正文對設定集」。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .bible import cn_to_int, effective_entry, iter_facts

CHANGE_CUE = re.compile(
    r"從此|從今以後|從那天起|自此|改名|更名|換上|染成|剪成|不再是|如今已(?:經)?改|正式改為|"
    r"脫胎換骨|易容|易容成|換了(?:一張|個)?(?:臉|髮型|名字)|變成了另一個人|設定改"
)
SPECULATION = re.compile(r"如果|假如|要是|夢(?:裡|中)|回憶|聽說|傳說|難道|也許|可能|假裝|謊稱")

OPPOSITE_SIDE = {"左": "右", "右": "左"}
OPPOSITE_EAR = {"剪耳": "完整", "缺口": "完整"}

COLOR_WORDS = ["黑", "白", "灰", "銀", "金", "紅", "棕", "褐", "藍", "青", "綠", "紫", "黃", "橘"]


def _paras(ch: Dict[str, Any]) -> List[Tuple[int, str]]:
    return [(i, p.strip()) for i, p in enumerate(ch.get("paragraphs", []), start=1) if p and p.strip()]


def _sentences(p: str) -> List[str]:
    return [s for s in re.split(r"(?<=[。！？])", p) if s.strip()]


def _subject_in(sent: str, names: Sequence[str]) -> bool:
    return any(n and n in sent for n in names)


def _age_claims(sent: str) -> List[Tuple[int, int]]:
    out = []
    for m in re.finditer(r"(今年|年方|年僅|時年|芳齡|現年|已經)?\s*([0-9]{1,3}|[一二三四五六七八九十百]{1,5})\s*歲", sent):
        v = cn_to_int(m.group(2))
        if v is not None and 1 <= v <= 120:
            out.append((m.start(), v))
    return out


def _nearest_name_before(sent: str, pos: int, all_names: Dict[str, str]) -> Optional[str]:
    best = None
    best_pos = -1
    for surface, canon in all_names.items():
        idx = sent.rfind(surface, 0, pos)
        if idx > best_pos:
            best_pos = idx
            best = canon
    # pronouns: if a pronoun is closer than any name, attribution is unclear
    if best is not None:
        between = sent[best_pos:pos]
        if len(between) > 24:
            return None
    return best


def _trait_conflicts(trait: str, sent: str) -> Optional[str]:
    """Return a description when the sentence contradicts a fixed appearance trait."""
    # side swap: trait says 左X, sentence says 右X for the same feature noun
    for m in re.finditer(r"(左|右)(耳|手|腕|眼|臂|腿|肩|腳|臉)", trait):
        side, part = m.group(1), m.group(2)
        other = OPPOSITE_SIDE[side]
        feature = None
        tail = trait[m.end(): m.end() + 12]
        fm = re.search(r"(剪耳|缺口|疤|斷|缺|手套|刺青|胎記)", tail)
        if fm:
            feature = fm.group(1)
        if feature and re.search(other + part + r"[^。，]{0,8}" + feature, sent) and not re.search(side + part + r"[^。，]{0,8}" + feature, sent):
            return f"設定寫的是{side}{part}{feature}，正文寫成{other}{part}"
    # missing limb vs intact
    m = re.search(r"(左|右)?(前|後)?腿(?:缺損|少了一截|缺了)", trait)
    if m and re.search(r"四條(?:完整的?)?腿|四肢健全|四隻腳都", sent):
        return "設定寫明缺了一條腿，正文卻寫成四肢完整"
    # always wears X
    m = re.search(r"(左手|右手|左腕|右腕)[^，。]{0,6}(?:永遠|常年|始終|一直)?戴(?:著)?(?:一隻)?([^，。]{1,8}手套)", trait)
    if m and re.search(r"(?:脫下|摘下|沒戴|沒有戴|未戴|光著)" , sent) and "手套" in sent:
        if not re.search(r"從不|不曾|沒有脫|始終沒", sent):
            return f"設定寫明{m.group(1)}戴著{m.group(2)}，正文卻寫成沒有戴或已脫下"
    # scar position: 右腕內側 vs 手背
    if "疤" in trait and "內側" in trait and "疤" in sent and "手背" in sent and "內側" not in sent:
        return "設定寫明疤在內側，正文卻寫在手背"
    if "疤" in trait and "右腕" in trait and "疤" in sent and re.search(r"左腕|左手", sent) and "右" not in sent:
        return "設定寫明疤在右腕，正文卻寫在左手"
    return None


def check_bible_conflicts(
    chapters: Sequence[Dict[str, Any]],
    bible: Dict[str, Any],
    active_seqs: Optional[set] = None,
) -> List[Dict[str, Any]]:
    issues: List[Dict[str, Any]] = []
    chars = bible.get("characters", []) or []
    all_names: Dict[str, str] = {}
    for c in chars:
        for n in [c.get("name", "")] + list(c.get("aliases", []) or []):
            if n:
                all_names[n] = c.get("name", "")
    ordered = sorted(chapters, key=lambda c: c["seq"])

    def later_texts(seq: int) -> List[str]:
        return ["\n".join(c.get("paragraphs", [])) for c in ordered if c["seq"] > seq]

    raw_conflicts: List[Dict[str, Any]] = []

    for ch in ordered:
        seq = ch["seq"]
        if active_seqs is not None and seq not in active_seqs:
            continue
        for pi, p in _paras(ch):
            for sent in _sentences(p):
                if SPECULATION.search(sent):
                    continue
                # --- age
                for pos, val in _age_claims(sent):
                    canon = _nearest_name_before(sent, pos, all_names)
                    if not canon:
                        continue
                    centry = next((c for c in chars if c.get("name") == canon), None)
                    if centry is None:
                        continue
                    eff = effective_entry(centry, seq)
                    if eff is None or eff.get("age") is None:
                        continue
                    if int(eff["age"]) != int(val):
                        raw_conflicts.append({
                            "kind": "age", "chapter": seq, "paragraph": pi, "subject": canon,
                            "entry_id": centry.get("id"), "bible_value": eff["age"], "text_value": val,
                            "quote": sent.strip()[:100],
                            "bible_text": f"設定集記載{canon}是 {eff['age']} 歲",
                            "claim_key": f"{canon}:age:{val}",
                        })
                # --- appearance traits
                for c in chars:
                    names = [c.get("name", "")] + list(c.get("aliases", []) or [])
                    eff = effective_entry(c, seq)
                    if eff is None:
                        continue
                    traits = list(eff.get("appearance_traits", []) or [])
                    if eff.get("appearance"):
                        traits.append(eff["appearance"])
                    mentioned = _subject_in(sent, names)
                    for t in traits:
                        # the sentence must be about this character, or mention the distinctive feature and no other character
                        if not mentioned:
                            continue
                        desc = _trait_conflicts(t, sent)
                        if desc:
                            raw_conflicts.append({
                                "kind": "appearance", "chapter": seq, "paragraph": pi, "subject": c.get("name"),
                                "entry_id": c.get("id"), "bible_value": t, "text_value": desc,
                                "quote": sent.strip()[:100],
                                "bible_text": f"設定集記載{c.get('name')}的固定特徵：{t}",
                                "claim_key": f"{c.get('name')}:appearance:{desc}",
                            })
                            break
                # --- item owner
                for it in bible.get("items", []) or []:
                    eff = effective_entry(it, seq)
                    if eff is None or not eff.get("owner"):
                        continue
                    keys = [eff.get("name", "")] + list(eff.get("aliases", []) or [])
                    if not any(k and k in sent for k in keys):
                        continue
                    owner = eff["owner"]
                    m = re.search(r"([\u4e00-\u9fff]{2,4})(?:自己)?的(?:" + "|".join(re.escape(k) for k in keys if k) + ")", sent)
                    if m:
                        claimed = m.group(1)
                        claimed_canon = all_names.get(claimed, claimed)
                        if claimed_canon != owner and claimed in all_names and not re.search(r"交給|送給|借給|還給|留下", sent):
                            raw_conflicts.append({
                                "kind": "item_owner", "chapter": seq, "paragraph": pi, "subject": eff.get("name"),
                                "entry_id": it.get("id"), "bible_value": owner, "text_value": claimed_canon,
                                "quote": sent.strip()[:100],
                                "bible_text": f"設定集記載{eff.get('name')}的持有人是{owner}",
                                "claim_key": f"{eff.get('name')}:owner:{claimed_canon}",
                            })

    # classify each conflict
    for rc in raw_conflicts:
        seq = rc["chapter"]
        ch = next(c for c in ordered if c["seq"] == seq)
        para = next((p for i, p in _paras(ch) if i == rc["paragraph"]), "")
        explicit_change = bool(CHANGE_CUE.search(para))
        persists = 0
        if rc["kind"] == "age":
            for t in later_texts(seq):
                if re.search(re.escape(rc["subject"]) + r"[^。]{0,12}" + str(rc["text_value"]) + r"\s*歲", t) or (
                    rc["subject"] in t and re.search(r"(?<![0-9])" + str(rc["text_value"]) + r"\s*歲", t)
                ):
                    persists += 1
        elif rc["kind"] == "item_owner":
            for t in later_texts(seq):
                if rc["subject"] in t and rc["text_value"] in t:
                    persists += 1
        earlier_change = any(
            prev["claim_key"] == rc["claim_key"] and prev["chapter"] < seq and prev.get("_explicit_change")
            for prev in raw_conflicts
        )
        rc["_explicit_change"] = explicit_change
        if explicit_change or persists >= 2 or earlier_change:
            verdict = "bible_update_needed"
            if explicit_change:
                why = "文中明白寫出設定改變"
            elif earlier_change:
                why = "前文已明白寫出這項設定改變，這裡沿用改變後的寫法"
            else:
                why = f"新的寫法在後續 {persists} 章持續出現"
        else:
            verdict = "text_error"
            why = "只有這一處和設定集不同，前後沒有交代設定改變"
        issues.append({
            "code": "N-BIBLE-CHANGE" if verdict == "bible_update_needed" else "N-BIBLE-TEXT",
            "verdict": verdict,
            "kind": rc["kind"],
            "chapter": seq,
            "paragraph": rc["paragraph"],
            "quote": rc["quote"],
            "severity": "warning",
            "message": (
                f"{rc['bible_text']}，但第 {seq} 章寫成「{rc['text_value']}{'歲' if rc['kind'] == 'age' else ''}」。"
                + (f"判斷為設定變更，需要更新設定集（{why}）。" if verdict == "bible_update_needed" else f"判斷為正文錯誤（{why}）。")
            ),
            "evidence": {
                "provenance": "bible",
                "bible_entry": rc["entry_id"],
                "bible_value": rc["bible_value"],
                "text_value": rc["text_value"],
                "classification_reason": why,
            },
        })
    # dedupe
    seen = set()
    out = []
    for i in issues:
        k = (i["chapter"], i["paragraph"], i["kind"], str(i["evidence"]["text_value"]))
        if k not in seen:
            seen.add(k)
            out.append(i)
    # a declared setting change is reported once, at the chapter where the change happens;
    # later chapters that keep the changed value are listed as supporting evidence
    merged: List[Dict[str, Any]] = []
    first_change: Dict[Tuple[Any, str, str], Dict[str, Any]] = {}
    for i in out:
        key = (i["evidence"]["bible_entry"], i["kind"], str(i["evidence"]["text_value"]))
        if i["verdict"] == "bible_update_needed" and key in first_change:
            first_change[key]["evidence"].setdefault("continued_in", []).append(f"Ch.{i['chapter']} P.{i['paragraph']}")
            continue
        if i["verdict"] == "bible_update_needed":
            first_change[key] = i
        merged.append(i)
    for i in merged:
        cont = i["evidence"].get("continued_in")
        if cont:
            i["message"] += "改變後的寫法在" + "、".join(cont) + "繼續出現。"
    return merged


def relevant_bible_lines(bible: Dict[str, Any], seq: int, chunk_text: str, max_chars: int = 520, max_facts: int = 8) -> List[str]:
    """Retrieve bible facts relevant to a chunk, honouring validity intervals at this chapter."""
    facts = iter_facts(bible, chapter=seq)
    scored = []
    for f in facts:
        keys = [k for k in f.get("keywords", []) if k and len(k) >= 2]
        hit = sum(1 for k in keys if k in chunk_text)
        if f["attribute"] == "relationship":
            others = [k for k in f.get("keywords", []) if k != f["subject"]]
            if not others or not any(o in chunk_text for o in others):
                continue
        if f["attribute"] == "gender":
            hit = 0
        if f["attribute"] in ("age", "appearance_trait", "ability_caps") and hit:
            hit += 1
        if f["section"] == "world_rules":
            # world rules are relevant when any distinctive term overlaps
            terms = set(re.findall(r"[\u4e00-\u9fff]{2,4}", str(f.get("value", ""))))
            overlap = sum(1 for t in terms if t in chunk_text)
            if overlap >= 3:
                hit += 1
        if hit:
            scored.append((hit, f))
    scored.sort(key=lambda x: -x[0])
    lines: List[str] = []
    used = 0
    for _, f in scored[:max_facts]:
        ln = f"[{f['entry_id']}] " + f["text"]
        if len(ln) > 150:
            ln = ln[:148] + "…"
        if used + len(ln) + 1 > max_chars:
            continue
        lines.append(ln)
        used += len(ln) + 1
    return lines


def attach_bible_to_ledger(ledger: Any, bible: Dict[str, Any]) -> int:
    """Store bible facts on the ledger as authoritative chapter-0 facts (provenance=bible)."""
    if ledger is None:
        return 0
    facts = iter_facts(bible)
    try:
        setattr(ledger, "bible_facts", facts)
    except Exception:
        return 0
    # also mirror world rules into the ledger's own world_rules list with chapter 0
    try:
        from modules_draft.ledger.schema import WorldRule  # type: ignore
        existing = {(r.rule, r.chapter) for r in getattr(ledger, "world_rules", [])}
        for f in facts:
            if f["section"] == "world_rules" and (f["text"], 0) not in existing:
                ledger.world_rules.insert(0, WorldRule(rule=f["text"], category="bible", chapter=0, paragraph=0, quote="provenance=bible"))
    except Exception:
        pass
    return len(facts)
