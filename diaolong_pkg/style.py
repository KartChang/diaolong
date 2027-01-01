"""Wording & style checker for 雕龍 Round 6 (v1.2).

Detects four categories per novel-writing-rules.md (用語規範):
1. AI-style clichés and AI slop (stock phrases, empty summaries, slogan parallelism)
2. Mainland Chinese terms that should use Taiwan local wording (with context exemptions)
3. Corporate/marketing buzzwords (痛點、賦能、閉環、抓手、底層邏輯、顆粒度、對齊…)
4. Compressed/telegraphic text (arrows, slash shorthand, fragmented telegraphic chains)

Designed for interleaved Code lexicon pass + AI context judgment.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_DEFAULT_LEXICON_PATH = Path(__file__).resolve().parent / "resources" / "style_lexicon.json"


@lru_cache(maxsize=2)
def load_style_lexicon(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_LEXICON_PATH
    return json.loads(p.read_text("utf-8"))


def _inside_quotes(text: str, pos: int) -> bool:
    """Return True if char index pos falls inside 「…」 or 『…』 dialogue."""
    depth = 0
    for i, ch in enumerate(text):
        if i >= pos:
            break
        if ch in ("「", "『"):
            depth += 1
        elif ch in ("」", "』"):
            depth = max(0, depth - 1)
    return depth > 0


def _has_accent_exemption(paragraph: str, chapter_text: str, cues: List[str]) -> bool:
    """Check whether surrounding context signals deliberate mainland accent/character speech."""
    for c in cues:
        if c in paragraph:
            return True
    # Also check chapter-level explicit accent/character cue combined with dialogue
    for c in ("口音", "腔調", "兒化音", "京片子", "陸客", "大陸來", "北京人", "上海人", "東北人"):
        if c in chapter_text:
            return True
    return False


def scan_style_paragraph(
    paragraph: str,
    *,
    chapter_text: str = "",
    lexicon: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Run deterministic code-side wording/style scan on one paragraph.

    Returns structured hit dicts:
      {category, term, suggestion, confidence, needs_ai_context, reason}
    """
    if not paragraph or not paragraph.strip():
        return []
    lex = lexicon or load_style_lexicon()
    hits: List[Dict[str, Any]] = []
    seen: set = set()

    # 1. AI slop phrases & patterns
    ai_cfg = lex.get("ai_slop", {})
    high_slop = [p for p in ai_cfg.get("high_confidence", []) if p in paragraph]
    med_slop = [p for p in ai_cfg.get("medium_confidence", []) if p in paragraph]

    for p in high_slop:
        key = ("ai_slop", p)
        if key not in seen:
            seen.add(key)
            hits.append({
                "category": "ai_slop",
                "term": p,
                "suggestion": "改用具體動作、感官細節或角色當下反應取代 AI 套話",
                "confidence": "high",
                "needs_ai_context": True,
                "reason": f"偵測到典型 AI 套話「{p}」",
            })

    # Medium-confidence AI slop: flag when clustered (>=2 in same paragraph) or paired with high slop
    if len(med_slop) >= 2 or (med_slop and high_slop):
        joined = "、".join(med_slop[:4])
        hits.append({
            "category": "ai_slop",
            "term": joined,
            "suggestion": "精簡堆疊的 AI 慣用詞，改為自然具體的台灣本地敘述",
            "confidence": "medium",
            "needs_ai_context": True,
            "reason": f"同段堆疊多個 AI 慣用詞（{joined}）",
        })

    for pat in ai_cfg.get("parallelism_patterns", []):
        m = re.search(pat["regex"], paragraph)
        if m:
            key = ("ai_slop_pattern", pat["id"])
            if key not in seen:
                seen.add(key)
                hits.append({
                    "category": "ai_slop",
                    "term": m.group(0)[:32],
                    "suggestion": "刪去空泛總結或口號式排比，讓情節本身收尾",
                    "confidence": "medium",
                    "needs_ai_context": True,
                    "reason": pat["desc"],
                })

    # 2. Mainland Chinese terms -> Taiwan usage (with context exemptions)
    accent_cues = lex.get("mainland_accent_cues", [])
    has_accent = _has_accent_exemption(paragraph, chapter_text, accent_cues)
    for term, info in lex.get("mainland_to_taiwan", {}).items():
        idx = paragraph.find(term)
        if idx < 0:
            continue
        if info.get("taiwan_ok"):
            # Round 8 audit: normal Taiwan usage, never flag.
            continue
        only_re = info.get("flag_only_regex")
        if only_re and not re.search(only_re, paragraph):
            continue
        if info.get("taiwan_ok"):
            # Round 8 audit: normal Taiwan usage, never flag.
            continue
        only_re = info.get("flag_only_regex")
        if only_re and not re.search(only_re, paragraph):
            continue
        exempt_re = info.get("exempt_regex")
        if exempt_re and re.search(exempt_re, paragraph):
            continue
        in_quote = _inside_quotes(paragraph, idx)
        if in_quote and has_accent:
            # Explicit mainland-accent dialogue exemption -> skip flagging
            continue
        conf = info.get("confidence", "medium")
        if in_quote and conf == "medium":
            # Keep as low-priority AI context check in dialogue
            conf = "low"
        key = ("mainland_term", term)
        if key not in seen:
            seen.add(key)
            hits.append({
                "category": "mainland_term",
                "term": term,
                "suggestion": f"改用台灣慣用語「{info['tw']}」",
                "confidence": conf,
                "needs_ai_context": True,
                "in_dialogue": in_quote,
                "reason": f"疑似大陸用語「{term}」（建議台灣用語：{info['tw']}）",
            })

    # 3. Buzzwords (痛點、賦能、閉環、抓手、底層邏輯、顆粒度、對齊…)
    for bw in lex.get("buzzwords", []):
        idx = paragraph.find(bw)
        if idx >= 0:
            in_quote = _inside_quotes(paragraph, idx)
            key = ("buzzword", bw)
            if key not in seen:
                seen.add(key)
                hits.append({
                    "category": "buzzword",
                    "term": bw,
                    "suggestion": "改用平實具體的白話描述，避免行銷／職場流行詞",
                    "confidence": "medium" if in_quote else "high",
                    "needs_ai_context": True,
                    "in_dialogue": in_quote,
                    "reason": f"偵測到禁用流行詞「{bw}」",
                })

    # 4. Compressed / telegraphic text (exempt game/system UI panel lines like 【…】)
    comp = lex.get("compressed_text", {})
    ui_exempt = comp.get("ui_panel_exempt_regex")
    is_ui_line = bool(ui_exempt and re.search(ui_exempt, paragraph))
    if not is_ui_line:
        # Strip URLs before checking arrows/slashes
        clean_p = re.sub(r"https?://\S+", "", paragraph)
        arrow_re = comp.get("arrow_regex")
        if arrow_re:
            m = re.search(arrow_re, clean_p)
            if m:
                hits.append({
                    "category": "compressed_text",
                    "term": clean_p[max(0, m.start() - 8): m.end() + 10],
                    "suggestion": "改寫為完整自然的敘述句，不用箭頭代替連接詞",
                    "confidence": "high",
                    "needs_ai_context": True,
                    "reason": f"正文出現箭頭縮寫「{m.group(0)}」",
                })
        slash_re = comp.get("slash_shorthand_regex")
        if slash_re:
            m = re.search(slash_re, clean_p)
            if m:
                hits.append({
                    "category": "compressed_text",
                    "term": m.group(0)[:30],
                    "suggestion": "展開斜線串接的壓縮詞組為完整句子",
                    "confidence": "medium",
                    "needs_ai_context": True,
                    "reason": f"正文出現斜線壓縮電報語法「{m.group(0)[:24]}」",
                })
        tele_re = comp.get("telegraphic_chain_regex")
        if tele_re:
            m = re.search(tele_re, clean_p)
            if m:
                hits.append({
                    "category": "compressed_text",
                    "term": m.group(0).strip()[:32],
                    "suggestion": "展開連續超短電報碎片為流暢完整的敘述句",
                    "confidence": "medium",
                    "needs_ai_context": True,
                    "reason": "偵測到連續電報式短語碎片",
                })
        kv_re = comp.get("kv_telegraphic_regex")
        if kv_re:
            m = re.search(kv_re, clean_p)
            if m:
                hits.append({
                    "category": "compressed_text",
                    "term": m.group(0).strip()[:32],
                    "suggestion": "若非檔案／系統面板，請改寫為自然完整句子",
                    "confidence": "medium",
                    "needs_ai_context": True,
                    "reason": "偵測到條列鍵值碎片代替正文敘述",
                })

    # 5. Taiwan Traditional Chinese character / measure-word / stray-simplified checks (Round 12)
    # 5a. 「只」誤作量詞「隻」(e.g. 那只木箱 / 一只手)
    _ZHI_ADVERB_FOLLOW = re.compile(r"^(?:是|有|能|會|要|好|得|見|剩|怕|管|顧|憑|因|為|不過|可惜|差|缺|夠|占|佔|值|算|在|對|求|等|須|需|消|恨|怪|當|想|說|聽|看|知|覺|記|肯|敢|願|該|配|可|都|也|又|還|就|才|便|卻|竟|偏|不|沒|無|未|非)")
    for m in re.finditer(r"(?<![不])([這那哪某每另]|另一|[一二兩三四五六七八九十幾])只([\u4e00-\u9fff]{1,8})", paragraph):
        follow = m.group(2)
        if _ZHI_ADVERB_FOLLOW.match(follow):
            continue
        term = m.group(0)[:10]
        key = ("tw_typo", f"只->{term}")
        if key not in seen:
            seen.add(key)
            hits.append({
                "category": "tw_typo",
                "term": term,
                "suggestion": f"「只」作量詞時，台灣繁體應改寫為「隻」（如「{m.group(1)}隻{follow[:4]}」）",
                "confidence": "high",
                "needs_ai_context": True,
                "reason": f"台灣繁體量詞誤用：「{term}」中的「只」作量詞應寫作「隻」",
            })

    # 5b. Common Taiwan Traditional Chinese typo pairs (里/裡, 后/後, 于/於, 么/麼, 面/麵, 伙/夥, stray simplified)
    _TW_TYPO_RULES = [
        (re.compile(r"(屋|房|店|箱|袋|手|嘴|眼|心|夜|水|院|車|夢|鍋|碗|杯|盒|包|洞|巷|街|村|城|山|海|霧|雨|風|火|光|影|暗|懷|衣|袖|兜)里(?![長民辦公處鄰])"), "裡", "方位詞「里」在台灣繁體應寫作「裡」"),
        (re.compile(r"(以|之|然|最|背|身|今|日|隨|前|午|事|此|其|爾|稍|過|往|而|先|幕|善|退|落|延|推|滯|殿)后(?![座宮位冠])"), "後", "時間／方位詞「后」在台灣繁體應寫作「後」"),
        (re.compile(r"(終|關|對|屬|至|由|急|敢|善|樂|易|難|限|介|位|立|處|置|歸|源|基|近|遠|等|同|異|免|忠|勇|勤|精|忙|沉|陷|迷|醉|溺|困|安|便|利|適|合)于"), "於", "介詞「于」在台灣繁體應寫作「於」"),
        (re.compile(r"(什|怎|那|這|多|要|哪)么"), "麼", "「么」在台灣繁體應寫作「麼」"),
        (re.compile(r"(泡|拉|陽春|牛肉|炒|乾|湯|煮|吃|義大利|涼|麻醬|炸醬|烏龍|蕎麥|油|細|寬|刀削|手工)面"), "麵", "食物「面」在台灣繁體應寫作「麵」"),
        (re.compile(r"(家|同|合|搭|入|散)伙|伙伴"), "夥", "「伙」在台灣繁體此用法應寫作「夥」"),
        (re.compile(r"头顶|说话|他们|她们|我们|你们|这个|那个|什么|怎么|没有|已经|因为|还是|虽然|不过|觉得|发现|时候|东西|问题|声音|时间|系统|任务|记录|纪录|巡逻|红纸|灯光|铁门"), "繁體字", "偵測到簡體字，請改寫為台灣繁體用字"),
    ]
    for rx, fix_ch, desc in _TW_TYPO_RULES:
        for m in rx.finditer(paragraph):
            term = m.group(0)
            key = ("tw_typo", term)
            if key not in seen:
                seen.add(key)
                hits.append({
                    "category": "tw_typo",
                    "term": term,
                    "suggestion": f"台灣繁體應改用「{fix_ch}」",
                    "confidence": "high",
                    "needs_ai_context": True,
                    "reason": f"台灣繁體用字疑義：「{term}」（{desc}）",
                })
    return hits
