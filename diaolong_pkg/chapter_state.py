"""逐章狀態快照（chapter_states/<ch>.json）與跨章狀態比對。

每一章結束時記錄：
- 在場角色：位置、身體狀況／傷勢、衣著、攜帶物、等級／能力、心情、已知資訊
- 重要道具：持有人、位置、狀態（完好／受損／已消耗）
- 環境：故事內日期與時間、天氣、地點、場景的損壞或變化

來源有兩種：作者寫作時自行填寫（source="writer"），或雕龍審稿時從正文抽取（source="diaolong_extract"）。
審稿時，雕龍把第 N 章開頭和前幾章的章末快照比對，並把相關快照放進 AI 判讀封包。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCHEMA_VERSION = "diaolong-chapter-state-v1"
_PLACE_VOCAB: List[str] = []
_STATE_NAMES: List[str] = []

TIME_ORDER = {"凌晨": 1, "清晨": 2, "早上": 3, "上午": 3, "中午": 4, "下午": 5, "傍晚": 6, "黃昏": 6, "晚上": 7, "夜裡": 7, "深夜": 8}
TIME_WORDS = [
    ("深夜", r"深夜|半夜|午夜"),
    ("凌晨", r"凌晨"),
    ("清晨", r"清晨|黎明|拂曉|天剛亮|天亮了|破曉"),
    ("早上", r"早上|早晨|一早|晨光|晨曦"),
    ("上午", r"上午"),
    ("中午", r"中午|正午|晌午"),
    ("下午", r"下午|午後"),
    ("傍晚", r"傍晚|黃昏|夕陽|薄暮|暮色"),
    ("晚上", r"晚上|夜裡|夜色|入夜|夜晚|夜間|今晚|這一夜|夜班|月光|紅燈籠"),
]
NIGHT = {"晚上", "夜裡", "深夜"}
DAYBREAK = {"清晨", "早上", "上午"}

TIME_SKIP_CUE = re.compile(
    r"隔天|隔日|翌日|次日|第二天|第二日|第\s*[0-9一二三四五六七八九十百]+\s*[日天]|隔了一?[天日夜]|一夜過去|過了一夜|睡了一覺|一覺醒來|醒來時|"
    r"天亮(?:後|之後|時|了才)|到了(?:早上|清晨|隔天)|[0-9一二三四五六七八九十兩幾]+(?:天|日)後|"
    r"數日後|幾天後|過了[0-9一二三四五六七八九十兩幾]+(?:天|日|個時辰)|轉眼|不知不覺|時光飛逝|日子一天天|"
    r"回憶|回想|想起當年|多年前|當年|夢(?:裡|中)|閃回|"
    r"星期[一二三四五六日天](?:早上|清晨|上午|白天)|禮拜[一二三四五六日天](?:早上|清晨|上午|白天)|"
    r"[一二三四五六七八九十\d]+月[一二三四五六七八九十初廿\d]+[日號](?:早上|清晨|上午|白天)"
)
HEAL_CUE = re.compile(r"痊癒|傷(?:勢)?(?:已|已經)?(?:好|癒|愈)|養(?:了|好)|休養|敷藥|上藥|包紮|療傷|治好|結痂|拆線|靈藥|丹藥|恢復如初|好了大半|好得差不多")
FLASHBACK_CUE = re.compile(r"回憶|回想|想起|當年|多年前|夢(?:裡|中)|閃回|那時")

INJURY_RE = re.compile(
    r"(左臂|右臂|左腿|右腿|左肩|右肩|左手|右手|左腳|右腳|胸口|腹部|後背|背部|額頭|臉頰|手腕|膝蓋|肋骨|頭部|腰側)?"
    r"[^。！？]{0,6}?(骨折|骨裂|重傷|刀傷|劍傷|割傷|刺傷|灼傷|燙傷|燒傷|扭傷|流血不止|血流不止|傷口|中毒|昏迷|斷了)"
)
UNHURT_RE = re.compile(r"毫髮無傷|沒有(?:受|任何)傷|一點傷都沒有|完好無損|身上沒有(?:任何)?傷|不曾受傷|並未受傷|沒受(?:什麼|到)?傷")

ITEM_CONSUMED_RE = re.compile(r"吃(?:了|下|完)|服下|吞下|喝(?:了|下|完)|用完|耗盡|用盡|燒成灰|燒毀|焚毀|捏碎|摔碎|碎成")
ITEM_GONE_STATE = {"consumed", "destroyed", "已消耗", "已毀", "已燒毀"}

CARRY_RE = re.compile(r"(?:拿著|握著|提著|背著|揣著|收進懷裡|收入懷中|手裡(?:拿|握)著|腰間(?:掛|繫)著|隨身帶著)([^，。！？「」]{1,12})")
CLOTHING_RE = re.compile(r"(?:穿著|身穿|換上|披著|套上)([^，。！？「」]{1,16})")
MOOD_WORDS = ["高興", "開心", "憤怒", "生氣", "害怕", "緊張", "難過", "傷心", "平靜", "焦急", "驚訝", "疑惑", "沮喪", "興奮", "不安", "放心", "無奈", "得意"]
KNOWLEDGE_RE = re.compile(r"(?:得知|知道了|發現|明白了|意識到|聽說)([^。！？\n]{2,30})")
WEATHER_WORDS = [("雨", r"下雨|大雨|驟雨|細雨|雨夜|雨勢|雨水|暴雨"), ("雪", r"下雪|大雪|雪花|飛雪"), ("晴", r"晴朗|晴空|豔陽|大太陽"), ("陰", r"陰天|烏雲|陰沉")]
PLACE_SUFFIXES = ("客棧", "醫院", "學校", "巷", "街", "城", "村", "鎮", "縣", "山", "溪", "河", "湖", "店", "房", "殿", "閣", "谷", "寺", "廟")
_PLACE_STOP_PREFIX = set("的了在到往從向回走進出入是有和與把被讓給對就也都還又再才只這那我你他她牠它們上下裡外前後中哪某滿整半眼每幾")
_PLACE_BAD_CHARS = set("的了是在有和與把被讓給對就也都還又再才不沒很更最會能要想說看聽著過起來去個些什怎為因所但而或哪嗎呢吧從用往向到進出走跑站坐躺")
_PLACE_TIME_PREFIX_RE = re.compile(
    r"^(?:以前|從前|過去|現在|當時|那時候?|昨天|昨晚|前天|今天|明天|隔天|隔日|當年|先前|原本|本來|"
    r"哪一?[間座個處家條]|某一?[間座個處家條]|這一?[間座個處家條]|那一?[間座個處家條]|一[間座條]|整[條間座]|半[條間]|風從)+"
)
_PLACE_STOP_EXACT = {"滿街", "以前店", "以前學校", "以前家", "哪間廟", "哪一間廟", "眼媽媽房", "風從巷", "一眼東街", "現實房"}
_PLACE_BAD_PREFIX_RE = re.compile(r"^(?:一眼|看一眼|望一眼|瞄一眼|掃一眼|轉眼|眨眼|回頭|抬頭|低頭)")


def find_places(text: str) -> List[str]:
    """Conservative place extraction: short noun ending in a place suffix, not crossing function words or time words."""
    out: List[str] = []
    for m in re.finditer(r"[\u4e00-\u9fff]+", text or ""):
        run = m.group(0)
        for i in range(len(run)):
            for suf in PLACE_SUFFIXES:
                if run.startswith(suf, i):
                    k = i - 1
                    while k >= 0 and i - k <= 3 and run[k] not in _PLACE_BAD_CHARS:
                        k -= 1
                    start = k + 1
                    cand = run[start:i + len(suf)]
                    # Remove action or time fragments before the place noun.
                    prefix, tail = cand[:len(cand) - len(suf)], cand[len(cand) - len(suf):]
                    prefix = _PLACE_TIME_PREFIX_RE.sub("", prefix)
                    cuts = [idx for idx, ch in enumerate(prefix) if ch in _PLACE_ACTION_BOUNDARY]
                    # Keep 開 when it begins the shop name 開鎖店, while removing anything before it.
                    if (prefix + tail).endswith("開鎖店"):
                        idx = prefix.rfind("開")
                        cuts = [c for c in cuts if c != idx]
                        if idx > 0:
                            cuts.append(idx - 1)
                            cuts.sort()
                    if cuts:
                        prefix = prefix[cuts[-1] + 1:]
                    prefix = _PLACE_TIME_PREFIX_RE.sub("", prefix)
                    cand = prefix + tail
                    if cand in _PLACE_STOP_EXACT or _PLACE_BAD_PREFIX_RE.search(cand):
                        break
                    if cand in _GENERIC_PLACES:
                        if (prefix or tail) and cand not in out:
                            out.append(cand)
                    elif len(cand) >= len(suf) + 1 and cand[0] not in _PLACE_STOP_PREFIX and not any(ch in cand for ch in "哪什怎嗎呢"):
                        out.append(cand)
                    break
    return out
_PLACE_ACTION_BOUNDARY = set("到向去來開找住巡當通報動縮請於整離經沿靠跑站坐躺進出入回從用往在")
_GENERIC_PLACES = {"伙房", "病房", "大殿", "祠堂", "城門", "書房", "廚房", "客房", "店面"}

def _mask_names(text: str, names: Optional[Sequence[str]]) -> str:
    ns = sorted({n for n in (names or []) if n and len(n) >= 2}, key=len, reverse=True)
    if not ns:
        return text
    return re.sub("|".join(re.escape(n) for n in ns), "，", text)


def _subject_text(name: str, sents: Sequence[str], known_names: Optional[Sequence[str]]) -> str:
    """Keep only parts of each sentence whose nearest preceding subject is this character."""
    ns = sorted({n for n in list(known_names or []) + [name] if n}, key=len, reverse=True)
    pat = re.compile("|".join(re.escape(n) for n in ns))
    out = []
    for sent in sents:
        matches = list(pat.finditer(sent))
        if not matches:
            continue
        owners = {m.group(0) for m in matches}
        if owners == {name}:
            out.append(sent)
            continue
        # Leading text before the first named person has no explicit owner.
        parts = []
        for idx, m in enumerate(matches):
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(sent)
            if m.group(0) == name:
                parts.append(sent[m.start():end])
        if parts:
            out.append("。".join(parts))
    return "\n".join(out)


_CARRY_TRAIL_RE = re.compile(
    r"(?:的)?(?:手指|手掌|手)|的姿勢|核對完?|睡覺|跑過來|跑過去|跑了|進來|出去|走過來|走過去|"
    r"站著|站在|看著|轉身|離開|回來|低著頭|笑了|說道"
)


def _clean_carry(item: str, names: Optional[Sequence[str]] = None) -> str:
    item = item.strip("的了 ")
    if "睡覺" in item or "休息" in item:
        return ""
    m = _CARRY_TRAIL_RE.search(item)
    if m:
        item = item[:m.start()].strip("的了 ")
    if any(n and len(n) >= 2 and item.endswith("的" + n) for n in (names or [])):
        return ""
    if len(item) < 2 or item.endswith("的"):
        return ""
    if re.search(r"的(?:死稅|事情|原因|時候)$", item):
        return ""
    return item


def _carry_key(item: str) -> str:
    return re.sub(r"^(?:一|兩|二|三|幾)?(?:個|條|支|把|根|張|本|盒|包|塊|份|杯|碗)", "", item) or item


DATE_RE = re.compile(r"([0-9一二三四五六七八九十]+月[0-9一二三四五六七八九十]+日|第[0-9一二三四五六七八九十]+天|隔天|翌日|次日)")
LEVEL_RE = re.compile(r"(Lv\.?\s*[0-9]+|練氣[一二三四五六七八九十0-9]+層|煉氣[一二三四五六七八九十0-9]+層|引火境(?:初期|中期|後期|圓滿)?|築基(?:初期|中期|後期|圓滿)?|金丹(?:初期|中期|後期|圓滿)?)")



_UNFINISHED_RE = re.compile(
    r"(還沒來得及|正要|準備要|剛伸手|剛轉身|約好明天|約好明早|明天再|等會兒再|待會兒再)([^，。！？]{2,24})"
)


def chapter_content_hash(ch: Dict[str, Any]) -> str:
    text = "\n".join(_paragraphs(ch))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _extract_unfinished_actions(paras: Sequence[str]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    tail = paras[-2:] if len(paras) >= 2 else list(paras)
    for p in tail:
        for m in _UNFINISHED_RE.finditer(p):
            out.append({
                "action": m.group(0).strip(),
                "expected_outcome": "resolved_or_cancelled_or_interrupted",
            })
            if len(out) >= 3:
                return out
    return out

def _paragraphs(ch: Dict[str, Any]) -> List[str]:
    return [p.strip() for p in ch.get("paragraphs", []) if p and p.strip()]


def detect_time_of_day(text: str) -> Optional[str]:
    best = None
    best_pos = 10 ** 9
    for label, pat in TIME_WORDS:
        m = re.search(pat, text)
        if m and m.start() < best_pos:
            best, best_pos = label, m.start()
    return best


def _names_in(text: str, names: Sequence[str]) -> List[str]:
    out = []
    for n in names:
        if not n or n not in text:
            continue
        longer = sorted({o for o in names if o and o != n and len(o) > len(n) and n in o}, key=len, reverse=True)
        rest = text
        for o in longer:
            rest = rest.replace(o, "，")
        if n in rest:
            out.append(n)
    return out


def _sentence_with(text: str, name: str) -> List[str]:
    return [s for s in re.split(r"(?<=[。！？])", text) if name in s]


def _level_for(name: str, sents: Sequence[str], known_names: Optional[Sequence[str]]) -> Tuple[str, str]:
    """Attribute a cultivation/game level to `name` only when this name is the closest preceding subject.

    「沈青崖心裡一沉。白芷是築基中期」 must not give 築基中期 to 沈青崖. Returns (level, confidence)."""
    others = [n for n in (known_names or []) if n and n != name]
    best = ("", "")
    for s in sents:
        if re.search(r"死者|怪物|狼王|首領|建議等級", s):
            continue
        for m in LEVEL_RE.finditer(s):
            before = s[:m.start()]
            # nearest name mention before the level, within the same clause
            clause_start = max(before.rfind(c) for c in "。！？；：「」") + 1
            clause = before[clause_start:]
            # a comma right before the level (「白芷，築基中期」) does not end the clause
            if clause.rstrip().endswith(("，", ",")) or not clause.strip("，, "):
                trimmed = before.rstrip().rstrip("，,")
                clause_start = max(trimmed.rfind(c) for c in "。！？；：「」，") + 1
                clause = trimmed[clause_start:]
            pos_self = clause.rfind(name)
            pos_other = max([clause.rfind(o) for o in others] or [-1])
            if pos_self < 0:
                # subject may be in the previous clause (「白芷，築基中期」 handled by comma split) -> low confidence
                prev_pos = before.rfind(name)
                if prev_pos < 0 or len(before) - prev_pos > 18:
                    continue
                if any(before.rfind(o) > prev_pos for o in others):
                    continue
                if not best[0]:
                    best = (m.group(1), "low")
                continue
            if pos_other > pos_self:
                continue
            gap = clause[pos_self + len(name):]
            if len(gap) > 8:
                if not best[0]:
                    best = (m.group(1), "low")
                continue
            return m.group(1), "high"
    return best


def _location_confidence(loc: str) -> str:
    """Low confidence when an extracted 'place' looks like a verb phrase or fragment."""
    if not loc:
        return ""
    if re.search(r"^(跑|轉|走|回|去|來|屬於|一趟|同日|剛好|問|影|人|間|整座|院比|跟|往|到|從|向|在|步)", loc):
        return "low"
    if re.search(r"[比的了著過就都還又再才不沒他她我你往從]", loc) or loc.startswith("用"):
        return "low"
    if re.search(r"如果|陰冷|天巡|找|開咖啡|整條|這棟|那棟|當街|晚華|縮回|通報|請於|^條|爺記", loc):
        return "low"
    if loc in ("整條街", "每條街", "老房", "面開鎖店"):
        return "low"
    return "high"


def _clothing_confidence(cl: str) -> str:
    if not cl:
        return ""
    if re.match(r"^(?:他|她|我|你|對方|別人)的", cl):
        return "low"
    if re.search(r"[；;]|的人|睡著|笑臉|每天", cl) or len(cl) > 14:
        return "low"
    if not re.search(r"衣|袍|裙|褲|衫|褂|服|裝|鞋|帽|甲|巾|外套|制服|勁裝|斗篷|氅|靴|襪|圍巾", cl):
        return "low"
    return "high"


def _char_state(name: str, text: str, prev: Optional[Dict[str, Any]], known_names: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    # Round 10: carry persistent state (injuries, level, knowledge), but reset transient end-of-chapter
    # fields (location, carrying, mood, clothing) so unsupported stale data is dropped rather than asserted.
    st = dict(prev or {})
    st["location"] = ""
    st.setdefault("condition", "")
    st.setdefault("injuries", [])
    st["clothing"] = ""
    # Carry forward items observed in the immediately preceding chapter only (drop after 1 chapter if unmentioned).
    prev_fresh_carry = list(st.get("_fresh_carrying") or [])
    st["carrying"] = prev_fresh_carry
    st.setdefault("level", "")
    st["mood"] = ""
    st.setdefault("knowledge", [])
    sents = _sentence_with(text, name)
    joined = "".join(sents)
    injuries = list(st.get("injuries") or [])
    for s in sents:
        if re.search(r"屍|死者|遺骸|驗屍|傷口不會|格目", s):
            continue
        if not re.search(re.escape(name) + r"[^。]{0,10}(?:受傷|負傷|中了|被[^。]{0,6}(?:砍|刺|咬|打)|傷口|傷勢|流血|骨折)", s):
            continue
        for m in INJURY_RE.finditer(s):
            if FLASHBACK_CUE.search(s):
                continue
            desc = (m.group(1) or "") + m.group(2)
            after = s[m.end(): m.end() + 3]
            if m.group(2) in ("燙傷", "灼傷", "刀傷", "割傷") and re.match(r"留下|留的|留下的", after):
                continue
            if "疤" in s[m.start(): m.end() + 4] and "傷" in m.group(2):
                continue
            if desc not in injuries:
                injuries.append(desc)
        if HEAL_CUE.search(s) and injuries:
            injuries = []
            st["condition"] = "傷勢已處理或痊癒"
    if injuries:
        st["condition"] = "受傷"
    elif not st.get("condition"):
        st["condition"] = "無明顯傷勢"
    st["injuries"] = injuries
    own = _subject_text(name, sents, known_names)
    clothing = list(CLOTHING_RE.finditer(own))
    if clothing:
        cl = clothing[-1].group(1)
        if re.match(r"^(?:他|她|我|你|對方|別人)的", cl):
            st["clothing"] = cl
        else:
            st["clothing"] = cl
    carry = []
    for old in list(st.get("carrying") or []):
        cleaned = _clean_carry(str(old), known_names)
        if cleaned and all(_carry_key(cleaned) != _carry_key(x) for x in carry):
            carry.append(cleaned)
    fresh_here: List[str] = []
    for m in CARRY_RE.finditer(_strip_quotes_and_flashbacks(own)):
        item = _clean_carry(m.group(1), known_names)
        if not item or item.startswith(("—", "-")) or len(item) > 8 or re.search(r"[這種那是]", item):
            continue
        if all(_carry_key(item) != _carry_key(x) for x in fresh_here):
            fresh_here.append(item)
        if all(_carry_key(item) != _carry_key(x) for x in carry):
            carry.append(item)
    st["carrying"] = carry[-4:]
    st["_fresh_carrying"] = fresh_here[-4:]
    lvl, lvl_conf = _level_for(name, sents, known_names)
    if lvl:
        st["level"] = lvl
        st.setdefault("field_confidence", {})["level"] = lvl_conf
    elif not st.get("level"):
        pass
    latest_mood = None
    for w in MOOD_WORDS:
        for mm in re.finditer(re.escape(w), own):
            before = own[max(0, mm.start() - 2):mm.start()]
            if re.search(r"(?:不|沒|別|無|未)$", before):
                continue
            if latest_mood is None or mm.start() >= latest_mood[0]:
                latest_mood = (mm.start(), w)
    if latest_mood:
        st["mood"] = latest_mood[1]
    know = list(st.get("knowledge") or [])
    for m in KNOWLEDGE_RE.finditer(joined):
        k = m.group(1).strip()
        if k and k not in know:
            know.append(k)
    st["knowledge"] = know[-10:]
    last_sents = _sentence_with(_strip_quotes_and_flashbacks(_last_scene_text(text)), name)
    own_last = _subject_text(name, last_sents, known_names) if last_sents else _strip_quotes_and_flashbacks(own)
    place_text = own_last if _PLACE_VOCAB else _mask_names(own_last, list(known_names or []) + [name])
    places = _vocab_hits(place_text, _PLACE_VOCAB)
    places = [pl for pl in places if not any(pl in n for n in (known_names or []) if len(n) > len(pl) or pl == n)]
    clear = [pl for pl in places if _location_confidence(pl) != "low"]
    if clear:
        st["location"] = clear[-1]
    st["on_scene"] = True
    fc = dict(st.get("field_confidence") or {})
    if st.get("location"):
        fc["location"] = _location_confidence(st["location"])
    if st.get("clothing"):
        fc["clothing"] = _clothing_confidence(st["clothing"])
    st["field_confidence"] = fc
    return st


def _strip_quotes_and_flashbacks(text: str) -> str:
    """Remove quoted dialogue and flashback/memory sentences for end-of-chapter scene state."""
    no_q = re.sub(r"「[^」]*」|『[^』]*』", "", text or "")
    kept = []
    for sent in re.split(r"(?<=[。！？\n])", no_q):
        s = sent.strip()
        if not s:
            continue
        if FLASHBACK_CUE.search(s) or re.search(r"以前|從前|曾經|那時候|昨晚|前天", s):
            continue
        kept.append(s)
    return "".join(kept)


def _last_scene_text(text: str) -> str:
    """Derive the chapter's last scene (last 6..12 non-empty paragraphs, or last 35%)."""
    paras = [p.strip() for p in (text or "").splitlines() if p.strip()]
    if not paras:
        return ""
    k = max(6, min(12, int(len(paras) * 0.35) or 6))
    return "\n".join(paras[-k:])



_CS_MONTH_LEN = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
_CS_CN_DIG = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cs_cn2int(s: str) -> Optional[int]:
    s = (s or "").strip().replace("初", "").replace("廿", "二十")
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, b = s.split("十", 1)
        tens = _CS_CN_DIG.get(a, 1) if a else 1
        ones = _CS_CN_DIG.get(b, 0) if b else 0
        return tens * 10 + ones
    if len(s) == 1 and s in _CS_CN_DIG:
        return _CS_CN_DIG[s]
    return None


def _cs_parse_md(s: str) -> Optional[Tuple[int, int]]:
    m = re.match(r"([0-9一二三四五六七八九十]+)月([0-9一二三四五六七八九十初廿]+)[日號]", s or "")
    if not m:
        return None
    mth = _cs_cn2int(m.group(1))
    dd = _cs_cn2int(m.group(2))
    if mth is None or dd is None or not (1 <= mth <= 12 and 1 <= dd <= 31):
        return None
    return (mth, dd)


def _cs_advance_date_str(date_str: str, delta: int) -> str:
    parsed = _cs_parse_md(date_str)
    if not parsed:
        return date_str
    mth, dd = parsed
    total = sum(_CS_MONTH_LEN)
    idx = (sum(_CS_MONTH_LEN[:mth - 1]) + dd - 1 + delta) % total
    new_m, new_d = mth, dd
    for mi, ml in enumerate(_CS_MONTH_LEN, start=1):
        if idx < ml:
            new_m, new_d = mi, idx + 1
            break
        idx -= ml
    suffix = "號" if date_str.endswith("號") else "日"
    return f"{new_m}月{new_d}{suffix}"


_NON_SCENE_DATE_SENT_RE = re.compile(
    r"民國|西元|公元|[一二三四五六七八九十0-9]+年前|多年前|當年|回憶|回想|想起|記得|"
    r"巡邏簿|日誌|紀錄|記錄|名單|報紙|公文|簽名|簽下|第一頁|第二頁|第三頁|那一頁|"
    r"動工|開工|截止|到期|期限|預定|預計|離|距離|只剩|還剩|剩下|失火|火災|停電|住院|內測|封測|那晚|那天"
)
_DAY_ADVANCE_SCENE_RE = re.compile(
    r"(?:^|[。！？\n])[^。！？\n]{0,6}(?:隔天|隔日|翌日|次日|第二天(?:早上|清晨|上午|中午|下午|傍晚|晚上|一早)|一夜過去|過了一夜|睡了一覺|一覺醒來)"
)


def _extract_scene_calendar_date(raw_text: str, full_narr: str, prev_date: str) -> str:
    """Distinguish current scene date from recalled past dates and future deadlines, and advance on 隔天/翌日.
    Round 13: support 初一..初十 without 日/號 (e.g. 四月初二), exclude past-event dates (那是…), and never blindly carry over prev_date."""
    scene_dates: List[str] = []
    for para in (raw_text or "").splitlines():
        p = para.strip()
        if not p:
            continue
        no_q = re.sub(r"「[^」]*」|『[^』]*』", "", p)
        if not no_q.strip():
            continue
        for sent in re.split(r"(?<=[。！？])", no_q):
            s = sent.strip()
            if not s:
                continue
            for m in re.finditer(r"([0-9一二三四五六七八九十]+月(?:初[一二三四五六七八九十]|[0-9一二三四五六七八九十廿]+[日號]))", s):
                d_str = m.group(1)
                before = s[:m.start()]
                after = s[m.end():]
                if re.search(r"(?:離|距離|距|到|直到|預計|預定|將於|定於|訂於|那是|這是|是在|屬於|落在|來自|寄自|寄來|寄於|寫於|發生在|出現於|出現在)\s*$", before):
                    continue
                if re.match(r"^(?:一到|到了|就會|才會|就得|就要|動工|開工|截止|到期|期限|前|以前|之前|那晚|那天)", after):
                    continue
                if re.search(r"(?:那是|這是)[^。！？]{0,24}(?:落在|出現|寄來|收到|發生|留下)", s):
                    continue
                is_opening = m.start() <= 6
                has_tod = bool(re.match(r"^(?:星期[一二三四五六日天])?[，、\s]*(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨)", after))
                has_lead = bool(re.search(r"(?:今天是|現在是|時間來到|來到|到了|進入)\s*$", before))
                if not (is_opening or has_tod or has_lead):
                    continue
                if _NON_SCENE_DATE_SENT_RE.search(s) and not (is_opening and has_tod):
                    continue
                if is_opening and re.search(r"(?:那是|那天晚上|那一晚|那晚|當年|[一二三四五六七八九十0-9]+年前|多年前|最後一晚)", no_q[no_q.find(d_str) + len(d_str):no_q.find(d_str) + len(d_str) + 45]):
                    continue
                scene_dates.append(d_str)
    if scene_dates:
        return scene_dates[-1]
    if prev_date and "月" in prev_date:
        if _DAY_ADVANCE_SCENE_RE.search(full_narr):
            return _cs_advance_date_str(prev_date, 1)
    return ""

def _environment(text: str, prev: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    # Round 10: derive end-of-chapter environment from the chapter's last scene (narrative only),
    # and drop fields the current chapter cannot support instead of carrying stale wrong values.
    prev_env = dict(prev or {})
    env: Dict[str, Any] = {
        "date": "",
        "time_of_day": "",
        "weather": "",
        "place": "",
        "setting_changes": list(prev_env.get("setting_changes") or []),
    }
    last_scene_narr = _strip_quotes_and_flashbacks(_last_scene_text(text))
    full_narr = _strip_quotes_and_flashbacks(text)
    # Time of day: prefer last scene narrative, fall back to full chapter narrative.
    for scope in (last_scene_narr, full_narr):
        t = None
        last = -1
        for label, pat in TIME_WORDS:
            for mm in re.finditer(pat, scope):
                if mm.start() > last:
                    last = mm.start()
                    t = label
        if t:
            env["time_of_day"] = t
            break
    # Round 12: distinguish scene date from recalled past dates and future deadlines, and advance on 隔天/翌日.
    prev_date = prev_env.get("date") or ""
    scene_date = _extract_scene_calendar_date(text, full_narr, prev_date)
    if scene_date:
        env["date"] = scene_date
    else:
        # Round 13: never blindly carry over previous chapter's calendar date; only use explicit ordinal day labels in this chapter.
        prev_is_cal = "月" in prev_date
        if not prev_is_cal:
            # Only accept standalone ordinal day labels (not "施工第二天", "住院第二天", etc.)
            day_matches = [
                m.group(1)
                for m in re.finditer(
                    r"(?<![工期住院開業上任來到搬來進入開始訓練營業開張出院開學放假上班工作值班實習比賽旅行出差施])(第[0-9一二三四五六七八九十]+天)",
                    full_narr,
                )
            ]
            if day_matches:
                env["date"] = day_matches[-1]
    # Weather: only from current chapter narrative (don't carry stale weather across chapters).
    found_weather = []
    for label, pat in WEATHER_WORDS:
        for mm in re.finditer(pat, last_scene_narr or full_narr):
            found_weather.append((mm.start(), label))
    if found_weather:
        env["weather"] = max(found_weather)[1]
    # Place: derive strictly from last scene narrative; prefer POV/protagonist sentence over another character walking away.
    place_src = last_scene_narr if _PLACE_VOCAB else _mask_names(last_scene_narr, _STATE_NAMES)
    places = _vocab_hits(place_src, _PLACE_VOCAB)
    places = [pl for pl in places if not any(pl in n and len(n) > len(pl) for n in _STATE_NAMES)]
    clear = [pl for pl in places if _location_confidence(pl) != "low"]
    if clear:
        # Check if the last mention is someone else walking into another room while POV stays put
        _stay_place = ""
        if _STATE_NAMES:
            _pov_counts = [(last_scene_narr.count(_nm), _nm) for _nm in _STATE_NAMES if _nm in last_scene_narr]
            if _pov_counts:
                _pov = max(_pov_counts)[1]
                for _s in reversed(re.split(r"(?<=[。！？])", last_scene_narr)):
                    if _pov in _s:
                        _pov_pls = [pl for pl in _vocab_hits(_s, _PLACE_VOCAB) if _location_confidence(pl) != "low"]
                        if _pov_pls:
                            _stay_place = _pov_pls[-1]
                            break
        env["place"] = _stay_place or clear[-1]
    changes = list(env.get("setting_changes") or [])
    for m in re.finditer(r"[^。！？]{0,12}(?:倒塌|燒毀|燒燬|坍塌|被拆|夷為平地|炸毀)[^。！？]{0,8}", full_narr):
        c = m.group(0).strip()
        if c not in changes:
            changes.append(c)
    env["setting_changes"] = changes[-6:]
    return env


def _clauses(text: str) -> List[str]:
    """Split into clauses (。！？；，) so an action on another object in the same sentence is not attributed to this item."""
    return [c for c in re.split(r"(?<=[。！？；，])", text or "") if c.strip()]


_DROP_RE = re.compile(r"掉在|掉到|掉落|掉了下去|脫手|滑落|鬆開|掉下")
_PICKUP_RE = re.compile(r"撿起|撿了起|拾起|拾回|撿回|拿回|拾了起|重新拿起|重新握|撿起來")


def _drop_of(clause: str, keys: Sequence[str]) -> bool:
    return any(k in clause for k in keys) and bool(_DROP_RE.search(clause))


def _pickup_of(clause: str, keys: Sequence[str]) -> bool:
    return any(k in clause for k in keys) and bool(_PICKUP_RE.search(clause))


def _consumption_applies(clause: str, key: str, cm: "re.Match") -> bool:
    """The consumption verb must act on this item: same short clause, and no other object noun between them
    unless the verb is right next to the item."""
    ip = clause.find(key)
    if ip < 0:
        return False
    vp = cm.start()
    lo, hi = sorted((ip, vp))
    between = clause[lo:hi]
    if len(between) > 14:
        return False
    # verb before the item ("吃下聚氣丹") or item before verb ("聚氣丹吃完了") are both fine if close
    return True


def _item_states(text: str, items: Sequence[Dict[str, Any]], prev: Dict[str, Any], names: Sequence[str]) -> Dict[str, Any]:
    out = {k: dict(v) for k, v in (prev or {}).items()}
    for it in items:
        nm = it.get("name", "")
        keys = [nm] + list(it.get("aliases", []) or [])
        keys = [k for k in keys if k]
        if not keys:
            continue
        rec = out.setdefault(nm, {"holder": it.get("owner", ""), "location": "", "condition": it.get("state") or "完好"})
        for s in _clauses(text):
            hit = [k for k in keys if k in s]
            if not hit:
                continue
            k0 = hit[0]
            # Round 8: dropping an item is not losing it; picking it up again restores it.
            if _pickup_of(s, keys):
                if rec.get("condition") in ("dropped", "lost_dropped"):
                    rec["condition"] = "完好"
                continue
            if _drop_of(s, keys):
                if rec.get("condition") not in ITEM_GONE_STATE:
                    rec["condition"] = "dropped"
                continue
            cm = ITEM_CONSUMED_RE.search(s)
            if cm and _consumption_applies(s, k0, cm):
                if re.search(r"燒成灰|燒毀|焚毀|捏碎|摔碎|碎成", s):
                    rec["condition"] = "destroyed"
                else:
                    rec["condition"] = "consumed"
            elif re.search(r"裂開|破損|斷成|缺了一角|受損", s):
                rec["condition"] = "damaged"
            for n in names:
                if re.search(re.escape(n) + r"[^。]{0,8}(?:接過|拿起|收下|拾起|奪過|借走|拿走|拿回)", s):
                    rec["holder"] = n
                elif re.search(r"(?:交給|交還給|還給|遞給|送給)" + re.escape(n), s):
                    rec["holder"] = n
            pl = _vocab_hits(s, _PLACE_VOCAB)
            if pl:
                rec["location"] = pl[-1]
    return out


def extract_chapter_states(
    chapters: Sequence[Dict[str, Any]],
    character_names: Sequence[str],
    items: Optional[Sequence[Dict[str, Any]]] = None,
    source: str = "diaolong_extract",
    alias_map: Optional[Dict[str, str]] = None,
    places: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    """Build an ending snapshot for every chapter, carrying forward unchanged state."""
    alias_map = dict(alias_map or {})
    names = list(dict.fromkeys(alias_map.get(n, n) for n in character_names if n))
    global _PLACE_VOCAB, _STATE_NAMES
    _PLACE_VOCAB = list(dict.fromkeys(places or []))
    _STATE_NAMES = list(names)
    items = list(items or [])
    snaps: List[Dict[str, Any]] = []
    prev_chars: Dict[str, Any] = {}
    prev_items: Dict[str, Any] = {}
    prev_env: Dict[str, Any] = {}
    for ch in chapters:
        seq = ch["seq"]
        paras = _paragraphs(ch)
        text = "\n".join(paras)
        for al, canon in alias_map.items():
            if al != canon and al in text:
                text = text.replace(al, canon)
        # Round 13: present characters must actually appear in this chapter's last-scene narrative (not only inside dialogue, and not already departed)
        last_scene_narr = _strip_quotes_and_flashbacks(_last_scene_text(text))
        full_narr_only = _strip_quotes_and_flashbacks(text)
        scene_scope = last_scene_narr if last_scene_narr.strip() else full_narr_only
        raw_on_scene = _names_in(scene_scope, names)
        _DEPART_RE = re.compile(r"(?:離開了|走了出去|推門離開|轉身離開|出門走了|回家去了|上樓去了|掛斷電話|掛了電話)")
        on_scene = []
        for _n in raw_on_scene:
            # Exclude if only mentioned as an object of memory/thinking/talking without physical presence
            _sents = _sentence_with(scene_scope, _n)
            if _sents and all(re.search(r"(?:想起|想到|記得|提到|談到|說起|聽說|打給|傳訊給|訊息|電話裡)" + r"[^。！？]{0,8}" + re.escape(_n), _s) for _s in _sents):
                continue
            # Exclude if character explicitly departed in their last narrative sentence of this scene
            if _sents and _DEPART_RE.search(_sents[-1]) and re.search(re.escape(_n) + r"[^。！？]{0,10}" + _DEPART_RE.pattern, _sents[-1]):
                continue
            on_scene.append(_n)
        chars: Dict[str, Any] = {}
        for n in names:
            if n in on_scene:
                chars[n] = _char_state(n, text, prev_chars.get(n), names)
            elif n in prev_chars:
                c = dict(prev_chars[n])
                c["on_scene"] = False
                chars[n] = c
        env = _environment(text, prev_env)
        item_states = _item_states(text, items, prev_items, names)
        opening_text = "\n".join(paras[:3])
        snap = {
            "schema_version": SCHEMA_VERSION,
            "chapter": seq,
            "chapter_title": ch.get("chapter_title", ""),
            "source": source,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "content_hash": chapter_content_hash(ch),
            "backfilled": False,
            "opening_observed": {
                "time_of_day": detect_time_of_day(opening_text),
                "time_cue_present": bool(TIME_SKIP_CUE.search(opening_text)),
                "characters_on_scene": _names_in(opening_text, names),
                "excerpt": opening_text[:300],
            },
            "ending": {
                "characters": chars,
                "items": item_states,
                "environment": env,
                "unfinished_actions": _extract_unfinished_actions(paras),
                "lost_items": [k for k, v in item_states.items() if v.get("condition") in ITEM_GONE_STATE],
                "cannot_do": [],
                "info_asymmetry": [],
                "new_names": [n for n in on_scene if n not in prev_chars],
            },
        }
        snaps.append(snap)
        prev_chars, prev_items, prev_env = chars, item_states, env
    return snaps


def write_chapter_states(snaps: Sequence[Dict[str, Any]], out_dir: Path | str, keep_writer: bool = True) -> Dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for s in snaps:
        p = out / f"{int(s['chapter']):04d}.json"
        if keep_writer and p.exists():
            try:
                old = json.loads(p.read_text("utf-8"))
                if old.get("source") == "writer":
                    continue
            except Exception:
                pass
        p.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", "utf-8")
        written.append(p.name)
    table = build_state_table(load_chapter_states(out) or list(snaps))
    (out / "state_table.json").write_text(json.dumps(table, ensure_ascii=False, indent=2) + "\n", "utf-8")
    (out / "state_table.md").write_text(render_state_table_md(table), "utf-8")
    return {"written": written, "table_rows": len(table.get("rows", []))}


def load_chapter_states(dir_path: Path | str) -> List[Dict[str, Any]]:
    d = Path(dir_path)
    if not d.is_dir():
        return []
    snaps = []
    for p in sorted(d.glob("[0-9]*.json")):
        try:
            snaps.append(json.loads(p.read_text("utf-8")))
        except Exception:
            continue
    snaps.sort(key=lambda s: int(s.get("chapter", 0)))
    return snaps


def build_state_table(snaps: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rows = []
    for s in snaps:
        end = s.get("ending", {})
        rows.append({
            "chapter": s.get("chapter"),
            "source": s.get("source"),
            "characters": end.get("characters", {}),
            "items": end.get("items", {}),
            "environment": end.get("environment", {}),
        })
    return {"schema_version": SCHEMA_VERSION, "rows": rows}


def render_state_table_md(table: Dict[str, Any]) -> str:
    L = ["# 逐章狀態累積表", "", "每一列是該章結束時的狀態。作者手動維護的快照標為 writer，雕龍從正文抽取的標為 diaolong_extract。", ""]
    L.append("| 章 | 來源 | 時間 | 天氣 | 地點 | 在場角色與狀態 | 道具 |")
    L.append("|---|---|---|---|---|---|---|")
    for r in table.get("rows", []):
        env = r.get("environment", {})
        chars = []
        for n, c in (r.get("characters") or {}).items():
            if not c.get("on_scene", True):
                continue
            bits = [c.get("location", ""), c.get("condition", ""), ("傷：" + "、".join(c["injuries"])) if c.get("injuries") else "",
                    c.get("level", ""), ("持有：" + "、".join(c["carrying"])) if c.get("carrying") else ""]
            chars.append(f"{n}（{'；'.join(b for b in bits if b)}）")
        items = [f"{k}（{v.get('holder', '')}，{v.get('condition', '')}）" for k, v in (r.get("items") or {}).items()]
        L.append(f"| {r.get('chapter')} | {r.get('source')} | {env.get('date', '')} {env.get('time_of_day', '')} | {env.get('weather', '')} | {env.get('place', '')} | {'<br>'.join(chars)} | {'<br>'.join(items)} |")
    L.append("")
    return "\n".join(L)


def merge_states(extracted: List[Dict[str, Any]], provided: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Writer-provided snapshots override extracted ones for the same chapter."""
    by_ch = {int(s["chapter"]): s for s in extracted}
    for s in provided:
        by_ch[int(s["chapter"])] = s
    return [by_ch[k] for k in sorted(by_ch)]


# ---------------------------------------------------------------- comparison

def _opening_paragraphs(ch: Dict[str, Any], n: int = 3) -> List[Tuple[int, str]]:
    out = []
    for pi, p in enumerate(ch.get("paragraphs", []), start=1):
        if p and p.strip():
            out.append((pi, p.strip()))
        if len(out) >= n:
            break
    return out


def compare_chapter_states(
    chapters: Sequence[Dict[str, Any]],
    snaps: Sequence[Dict[str, Any]],
    active_seqs: Optional[set] = None,
) -> List[Dict[str, Any]]:
    """Compare each chapter's opening with the previous chapter's ending snapshot (and earlier ones for items)."""
    issues: List[Dict[str, Any]] = []
    by_ch = {int(s["chapter"]): s for s in snaps}
    ordered = sorted(chapters, key=lambda c: c["seq"])
    for idx, ch in enumerate(ordered):
        seq = ch["seq"]
        if idx == 0:
            continue
        if active_seqs is not None and seq not in active_seqs:
            continue
        prev_seq = ordered[idx - 1]["seq"]
        prev = by_ch.get(prev_seq)
        if prev is None:
            continue
        opening = _opening_paragraphs(ch)
        if not opening:
            continue
        opening_text = "\n".join(p for _, p in opening)
        first_pi = opening[0][0]
        pend = prev.get("ending", {})

        # 1. injuries: injured at previous ending, unhurt at this opening, no healing or time skip
        for name, cst in (pend.get("characters") or {}).items():
            if not cst.get("injuries"):
                continue
            for pi, p in opening:
                if name in p and UNHURT_RE.search(p):
                    window = opening_text
                    if HEAL_CUE.search(window) or TIME_SKIP_CUE.search(window):
                        continue
                    issues.append({
                        "code": "N-STATE-INJURY", "kind": "injury_reset", "chapter": seq, "paragraph": pi,
                        "quote": p[:80], "severity": "warning",
                        "message": f"{name}在第 {prev_seq} 章結束時有傷（{'、'.join(cst['injuries'])}），第 {seq} 章開頭卻寫成沒有受傷，中間也沒有交代療傷或時間經過。",
                        "evidence": {"previous_snapshot": f"chapter_states/{prev_seq:04d}.json", "previous_injuries": cst["injuries"]},
                    })
                    break

        # 2. items consumed/destroyed earlier and used again (deduped per item per chapter)
        flagged_items: set = set()
        _DURABLE_NON_CONSUMABLE = {"手機", "電話", "手電筒", "鑰匙", "巡邏簿", "筆記本", "紙本", "背包", "外套", "保溫箱"}
        for back in [s for s in snaps if int(s["chapter"]) < seq]:
            for inm, irec in ((back.get("ending") or {}).get("items") or {}).items():
                if inm in flagged_items:
                    continue
                if irec.get("condition") == "consumed" and inm in _DURABLE_NON_CONSUMABLE:
                    continue
                if irec.get("condition") not in ITEM_GONE_STATE:
                    continue
                later_restored = any(
                    ((s.get("ending") or {}).get("items") or {}).get(inm, {}).get("condition") not in ITEM_GONE_STATE
                    for s in snaps if int(back["chapter"]) < int(s["chapter"]) < seq
                )
                if later_restored:
                    continue
                for pi, p in enumerate(ch.get("paragraphs", []), start=1):
                    if inm in p and re.search(r"拿(?:出|起)|取出|掏出|握著|使用|用" + re.escape(inm) + r"|喝(?:下|了)|吃(?:下|了)|服下", p):
                        if re.search(r"回憶|想起|曾經|原本|以前", p):
                            continue
                        issues.append({
                            "code": "N-STATE-ITEM", "kind": "consumed_item_reused", "chapter": seq, "paragraph": pi,
                            "quote": p[:80], "severity": "warning",
                            "message": f"「{inm}」在第 {back['chapter']} 章結束時的狀態是{irec.get('condition')}，第 {seq} 章卻又被拿出來使用，文中沒有交代它重新取得或補充。",
                            "evidence": {"snapshot": f"chapter_states/{int(back['chapter']):04d}.json", "condition": irec.get("condition")},
                        })
                        flagged_items.add(inm)
                        break

        # 3. night -> morning without a time cue
        prev_tod = (pend.get("environment") or {}).get("time_of_day")
        open_tod = detect_time_of_day(opening_text)
        if prev_tod in NIGHT and open_tod in DAYBREAK and not TIME_SKIP_CUE.search(opening_text):
            issues.append({
                "code": "N-STATE-TIME", "kind": "night_to_morning_without_cue", "chapter": seq, "paragraph": first_pi,
                "quote": opening[0][1][:80], "severity": "warning",
                "message": f"第 {prev_seq} 章結束時是{prev_tod}，第 {seq} 章開頭卻已是{open_tod}，開頭沒有交代經過一夜或到了隔天。",
                "evidence": {"previous_snapshot": f"chapter_states/{prev_seq:04d}.json", "previous_time_of_day": prev_tod, "opening_time_of_day": open_tod},
            })

        # 4. Round 7 (BT-023): adjacent-chapter unfinished_actions handoff check
        # Only enforce when explicitly provided by writer snapshot (or high-signal explicit handoff)
        prev_unfin = (pend.get("unfinished_actions") or [])
        if prev_unfin and prev.get("source") == "writer":
            full_ch_text = "\n".join(_paragraphs(ch))
            for ua in prev_unfin:
                act = ua.get("action", "") if isinstance(ua, dict) else str(ua)
                kws = [k for k in re.findall(r"[\u4e00-\u9fff]{2,}", act) if k not in ("還沒", "來得及", "正要", "準備", "明天", "等會")]
                if not kws:
                    continue
                in_open = any(k in opening_text for k in kws)
                in_later = (not in_open) and any(k in full_ch_text for k in kws)
                if not in_open and not in_later:
                    issues.append({
                        "code": "N-STATE-HANDOFF", "kind": "unfinished_action_dropped", "chapter": seq, "paragraph": first_pi,
                        "quote": opening[0][1][:80], "severity": "warning",
                        "message": f"第 {prev_seq} 章結尾留有未完成動作「{act}」，但第 {seq} 章開頭與全文皆未交代其完成、取消或被打斷。",
                        "evidence": {"previous_snapshot": f"chapter_states/{prev_seq:04d}.json", "unfinished_action": act, "handoff_status": "unresolved"},
                    })

        # 5. Round 7 (BT-017/018): snapshot staleness check when writer snapshot has a mismatched content_hash
        cur_snap = by_ch.get(seq)
        if cur_snap and cur_snap.get("source") == "writer" and cur_snap.get("content_hash"):
            actual_hash = chapter_content_hash(ch)
            if cur_snap["content_hash"] != actual_hash:
                issues.append({
                    "code": "N-STATE-STALE", "kind": "snapshot_stale", "chapter": seq, "paragraph": first_pi,
                    "quote": opening[0][1][:80], "severity": "info",
                    "message": f"第 {seq} 章正文已變更（雜湊 {actual_hash} 與快照記錄 {cur_snap['content_hash']} 不符），章末快照尚未同步更新，本次狀態檢查不算完整。",
                    "evidence": {"expected_hash": cur_snap["content_hash"], "actual_hash": actual_hash},
                })

    # dedupe
    seen = set()
    uniq = []
    for i in issues:
        k = (i["code"], i["chapter"], i["paragraph"], i["message"])
        if k not in seen:
            seen.add(k)
            uniq.append(i)
    return uniq


def snapshot_lines_for_packet(snaps: Sequence[Dict[str, Any]], seq: int, chunk_text: str, max_chars: int = 420) -> str:
    """Compact previous-ending snapshot (and notable earlier item states) relevant to this chunk."""
    earlier = [s for s in snaps if int(s["chapter"]) < seq]
    if not earlier:
        return ""
    prev = earlier[-1]
    end = prev.get("ending", {})
    lines = []
    env = end.get("environment") or {}
    env_bits = [f"{env.get('date', '')}".strip(), env.get("time_of_day", ""), env.get("weather", ""), env.get("place", "")]
    if prev.get("source") != "writer" and env.get("place") and _location_confidence(env["place"]) == "low":
        env_bits = env_bits[:3] + ["地點待確認（自動抽取信心低，不作依據）"]
    lines.append(f"第 {prev['chapter']} 章章末環境：" + "、".join(b for b in env_bits if b))
    for n, c in (end.get("characters") or {}).items():
        if not c.get("on_scene", False):
            continue
        if n not in chunk_text:
            continue
        bits = []
        fc = dict(c.get("field_confidence") or {})
        if c.get("location") and "location" not in fc:
            fc["location"] = _location_confidence(c["location"])
        if c.get("clothing") and "clothing" not in fc:
            fc["clothing"] = _clothing_confidence(c["clothing"])
        extracted = prev.get("source") != "writer"
        if c.get("location"):
            if extracted and fc.get("location") == "low":
                bits.append("位置待確認（自動抽取信心低，不作依據）")
            else:
                bits.append("位置" + c["location"])
        if c.get("injuries"):
            bits.append("傷勢" + "、".join(c["injuries"]))
        elif c.get("condition"):
            bits.append(c["condition"])
        if c.get("clothing"):
            if extracted and fc.get("clothing") == "low":
                bits.append("衣著待確認（自動抽取信心低，不作依據）")
            else:
                bits.append("衣著" + c["clothing"])
        if c.get("carrying"):
            bits.append("攜帶" + "、".join(c["carrying"][:4]))
        if c.get("level"):
            if extracted and fc.get("level") == "low":
                bits.append("等級待確認（自動抽取信心低，不作依據）")
            else:
                bits.append("等級" + c["level"])
        if c.get("mood"):
            bits.append("心情" + c["mood"])
        lines.append(f"{n}：" + ("；".join(bits) if bits else "無特別紀錄"))
    for inm, irec in (end.get("items") or {}).items():
        if inm in chunk_text or irec.get("condition") in ITEM_GONE_STATE:
            lines.append(f"道具{inm}：持有人{irec.get('holder', '') or '未記'}，狀態{irec.get('condition', '')}")
    out = []
    used = 0
    for ln in lines:
        if used + len(ln) + 1 > max_chars:
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


def _vocab_hits(text: str, vocab: Sequence[str]) -> List[str]:
    """Places from the work's own vocabulary (bible), falling back to conservative extraction."""
    if not vocab:
        return find_places(text)
    pat = "|".join(re.escape(v) for v in sorted(vocab, key=len, reverse=True))
    out = []
    for m in re.finditer(pat, text or ""):
        start = m.start()
        # include a directly preceding character if the vocabulary term was cut mid-word (e.g. 廢棄新手村)
        if start > 0 and text[start - 1] in "廢棄老舊新大小東西南北" and text[start - 1] not in m.group(0):
            start -= 1
        out.append(text[start:m.end()])
    return out
