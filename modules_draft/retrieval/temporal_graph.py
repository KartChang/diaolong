"""Entity-Item-Location-Stat-Rule Temporal Knowledge Graph for cross-chapter consistency.

Inspired by Graphiti / Zep bi-temporal validity intervals (valid_from_ch, valid_to_ch)
and event-centric narrative graphs, adapted for zero-LLM-cost local Chinese web-novel linting.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np

from .hybrid import DocChunk, OnnxDenseEmbedder

# Chinese numeral helper
_ZH_NUM = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def parse_zh_int(s: str) -> Optional[int]:
    s = s.strip()
    if s.isdigit():
        return int(s)
    if s in _ZH_NUM:
        return _ZH_NUM[s]
    if "十" in s:
        parts = s.split("十", 1)
        tens = _ZH_NUM.get(parts[0], 1) if parts[0] else 1
        ones = _ZH_NUM.get(parts[1], 0) if parts[1] else 0
        return tens * 10 + ones
    return None


@dataclass
class TemporalNode:
    node_id: str
    kind: str  # character | item | location | rule
    canonical: str
    aliases: Set[str] = field(default_factory=set)
    first_seen_ch: int = 0
    first_seen_para: int = 0


@dataclass
class TemporalEdge:
    src: str
    rel: str  # acquired | consumed | used | at_location | stay_at | has_level | rule_cap
    dst: str
    valid_from_ch: int
    para_idx: int
    valid_to_ch: Optional[int] = None
    evidence: str = ""
    meta: Dict[str, object] = field(default_factory=dict)


@dataclass
class GraphAlert:
    alert_type: str  # use-after-consumed | item-without-acquisition | person-in-two-places | stat-drift | rule-violation | era-physics-violation
    chapter_seq: int
    para_idx: int
    anchor_chapter_seq: Optional[int]
    anchor_para_idx: Optional[int]
    entity: str
    summary: str
    evidence: str
    anchor_evidence: str = ""
    confidence: float = 0.85


# General Chinese artifact / item suffixes (domain-general for web novels)
_ITEM_SUFFIXES = (
    "海圖", "地圖", "羅盤", "短匕", "匕首", "長劍", "寶劍", "鏽刀", "老刀", "佩刀",
    "玉佩", "戒指", "項鍊", "手鐲", "法杖", "魔杖", "木杖", "釣竿", "魚竿",
    "藥瓶", "晶瓶", "水瓶", "瓷瓶", "丹藥", "秘笈", "卷軸", "鑰匙", "令牌",
    "符籙", "護符", "牧師袍", "法袍", "斗篷", "披風", "頭盔", "浮標", "懷錶",
)
_ITEM_SFX_RE = "|".join(re.escape(s) for s in sorted(_ITEM_SUFFIXES, key=len, reverse=True))
_NAMED_ITEM_RE = re.compile(rf"([\u4e00-\u9fff]{{0,4}}(?:{_ITEM_SFX_RE}))")

_ACQUIRE_PATTERNS = [
    re.compile(rf"【獲得[：:]\s*([^】]{{2,14}})】"),
    re.compile(rf"(?:拿到|得到|拾獲|撿到|買了|換來|收到|贈與|交給[他她]|遞給[他她]|留了[^，。]{{0,4}}給[他她])[^，。]{{0,6}}?([\u4e00-\u9fff]{{1,4}}(?:{_ITEM_SFX_RE}))"),
    re.compile(rf"把(?:那[張把只件顆根枚枚])?([\u4e00-\u9fff]{{0,4}}(?:{_ITEM_SFX_RE}))[^，。]{{0,10}}?(?:收進|放進|揣進|收入)(?:背包|懷裡|口袋|行囊)"),
]

_CONSUME_PATTERNS = [
    re.compile(rf"(?:那[張把只件顆根枚])?([\u4e00-\u9fff]{{0,4}}(?:{_ITEM_SFX_RE}))[^。；]{{0,24}}?(?:摔碎|砸碎|碎成|碎裂|燒成灰|燒毀|燒焦|焚毀|徹底毀掉|化為齏粉|融化|耗盡|喝光|用光|遺失|掉進深淵|沉入海底|不見了|交還|送人)"),
    re.compile(rf"(?:摔碎|砸碎|燒毀|焚毀|毀掉|丟棄|耗盡|喝光|用光)了(?:那[張把只件顆根枚])?([\u4e00-\u9fff]{{0,4}}(?:{_ITEM_SFX_RE}))"),
]

_USE_PATTERNS = [
    re.compile(rf"(?:從(?:背包|懷裡|口袋|行囊|腰間)(?:裡|中)?)?(?:拿出|掏出|取出|抽出|拔出|展開|攤開|打開|舉起|揮動|催動|啟動|喝下|飲下|服下|戴上|穿上)(?:了)?(?:那[張把只件顆根枚]|一把|一只|一張|一件|一枚)?([\u4e00-\u9fff]{{0,4}}(?:{_ITEM_SFX_RE}))"),
]

_EXPLICIT_PULL_RE = re.compile(
    rf"(?:從(?:背包|懷裡|口袋|行囊|腰間)(?:裡|中)?)(?:拿出|掏出|取出|抽出|拔出)(?:了)?(?:一把|一只|一張|一件|一枚|那[張把只件顆根枚])?([\u4e00-\u9fff]{{2,4}}(?:{_ITEM_SFX_RE}))"
)

_LEVEL_RE = re.compile(r"([\u4e00-\u9fff]{2,4})[，,、\s]{0,3}(?:頭上的|的等級|現在是|已經是|還是|僅為|只有)?\s*Lv\.?\s*(\d{1,3})")
_LEVEL_UP_RE = re.compile(r"(?:提升至|升到|突破到|掉級|降級|降回|懲罰)")
_CAP_HOURS_RE = re.compile(r"(?:每日|每天|一天|今天能用的)?(?:最多|上限|限制|倒數)?[^，。]{0,6}?([一二兩三四五六七八九十\d]{1,2})\s*(?:個)?小時(?:的限制|連線時間|倒數)")
_USED_HOURS_RE = re.compile(r"(?:連續|一口氣|整整)(?:在線|連線|待在遊戲裡|掛網|遊玩)(?:了)?\s*([一二兩三四五六七八九十\d]{1,3})\s*(?:個)?小時")
_CAP_TEAM_RE = re.compile(r"(?:隊伍|小隊|團隊)[^，。]{0,6}?(?:只能|最多|上限)(?:容納|進入)?\s*([一二兩三四五六七八九十\d]{1,2})\s*(?:個)?人")
_USED_TEAM_RE = re.compile(r"([一二兩三四五六七八九十\d]{1,2})\s*(?:人小隊|個人一起|人同時|人小隊一起)(?:踏入|進入|出發|深入|闖入)")

_REALITY_LOCS = ("便利商店", "釣蝦場", "辦公室", "醫院", "超商", "家裡", "臥室", "現實世界")
_GAME_LOCS = ("冰封村", "海溝入口", "鯨歌海溝", "霧泊港", "冰崖", "洞窟", "北海", "長屋")
_GAME_ONLY_MECHANICS = ("全息介面", "系統背包", "施放", "水箭術", "火球術", "技能欄", "屬性面板", "魔力值", "血條")
_LOGIN_BRIDGES = ("戴上頭盔", "登錄", "登入", "上線", "進入遊戲", "連線")


class TemporalStoryGraph:
    """Builds a chapter-indexed temporal knowledge graph and detects cross-chapter violations."""

    def __init__(self, embedder: Optional[OnnxDenseEmbedder] = None) -> None:
        self.embedder = embedder
        self.nodes: Dict[str, TemporalNode] = {}
        self.edges: List[TemporalEdge] = []
        self.alerts: List[GraphAlert] = []
        self._item_alias_map: Dict[str, str] = {}  # surface -> canonical node_id
        self._item_vecs: Dict[str, np.ndarray] = {}

    def _clean_item_name(self, raw: str) -> str:
        s = raw.strip()
        # Strip leading modifiers/pronouns/demonstratives
        for prefix in ("他的", "她的", "我的", "那張", "那把", "那只", "那件", "那根", "那枚", "這張", "這把", "這只", "這件", "一張", "一把", "一只", "一件", "一個", "剛才的", "原本的"):
            if s.startswith(prefix) and len(s) > len(prefix) + 1:
                s = s[len(prefix):]
        # Keep modifier + suffix up to 6 chars
        m = _NAMED_ITEM_RE.search(s)
        if m:
            cand = m.group(1)
            # Trim non-noun verbs accidentally captured in prefix
            for v in ("把", "將", "的", "裡", "中", "了", "著", "過", "被", "從", "拿", "掏", "取", "抽", "拔", "開", "喝", "看", "是", "有", "給", "送", "留", "用"):
                if v in cand[:-2]:
                    cand = cand.split(v)[-1]
            return cand
        return s

    def _get_item_suffix(self, name: str) -> Optional[str]:
        for sfx in sorted(_ITEM_SUFFIXES, key=len, reverse=True):
            if name.endswith(sfx):
                return sfx
        return None

    def _resolve_item_node(self, surface: str, ch: int, para: int, create: bool = True) -> Optional[str]:
        name = self._clean_item_name(surface)
        if len(name) < 2:
            return None
        if name in self._item_alias_map:
            return self._item_alias_map[name]

        # 1. Exact suffix / substring alias match against existing items (e.g. 鯨歌海溝海圖 <-> 海圖, 銀紋冰晶瓶 <-> 小晶瓶)
        sfx = self._get_item_suffix(name)
        for nid, node in self.nodes.items():
            if node.kind != "item":
                continue
            if name in node.canonical or node.canonical in name:
                node.aliases.add(name)
                self._item_alias_map[name] = nid
                return nid
            if sfx and node.canonical.endswith(sfx) and len(sfx) >= 2 and len(name) <= len(node.canonical):
                # Shortened coreference to an earlier specific artifact (e.g. 小晶瓶 -> 銀紋冰晶瓶, 海圖 -> 鯨歌海溝海圖)
                node.aliases.add(name)
                self._item_alias_map[name] = nid
                return nid

        # 2. Optional dense semantic alias match (e.g. 那柄鏽刀 <-> 老刀)
        if self.embedder is not None and self._item_vecs:
            vec = self.embedder.encode([name])[0]
            best_nid, best_sim = None, 0.0
            for nid, nvec in self._item_vecs.items():
                sim = float(np.dot(vec, nvec))
                # Require same final char OR high cosine similarity (>= 0.72)
                if sim > best_sim and (name[-1] == self.nodes[nid].canonical[-1] and sim >= 0.58 or sim >= 0.76):
                    best_nid, best_sim = nid, sim
            if best_nid is not None:
                self.nodes[best_nid].aliases.add(name)
                self._item_alias_map[name] = best_nid
                return best_nid

        if not create:
            return None
        nid = f"item:{name}"
        self.nodes[nid] = TemporalNode(nid, "item", name, {name}, ch, para)
        self._item_alias_map[name] = nid
        if self.embedder is not None:
            self._item_vecs[nid] = self.embedder.encode([name])[0]
        return nid

    def build_and_check(self, docs: Sequence[DocChunk]) -> List[GraphAlert]:
        self.nodes.clear()
        self.edges.clear()
        self.alerts.clear()
        self._item_alias_map.clear()
        self._item_vecs.clear()

        if not docs:
            return []
        min_ch = min(d.chapter_seq for d in docs)

        # Track state
        item_state: Dict[str, Tuple[str, int, int, str]] = {}  # nid -> (active|consumed, ch, para, evidence)
        item_ever_seen_before: Dict[str, int] = {}  # nid -> first ch seen
        char_levels: Dict[str, Tuple[int, int, int, str]] = {}  # char -> (lv, ch, para, evidence)
        rule_max_hours: Optional[Tuple[int, int, int, str]] = None
        rule_max_team: Optional[Tuple[int, int, int, str]] = None

        # Pre-scan chapter texts for per-chapter stay-behind / split-location tracking
        by_ch: Dict[int, List[DocChunk]] = {}
        for d in docs:
            by_ch.setdefault(d.chapter_seq, []).append(d)

        for ch in sorted(by_ch.keys()):
            ch_docs = sorted(by_ch[ch], key=lambda x: x.para_idx)
            # Track character stay-behind / reality anchor within this chapter
            ch_stay_loc: Dict[str, Tuple[str, int, str]] = {}  # char -> (loc, para, text)

            for d in ch_docs:
                text = d.text

                # --- 1. Rule extraction & violation checks ---
                m_ch = _CAP_HOURS_RE.search(text)
                if m_ch:
                    val = parse_zh_int(m_ch.group(1))
                    if val and 1 <= val <= 24 and rule_max_hours is None:
                        rule_max_hours = (val, ch, d.para_idx, text[:120])
                        self.edges.append(TemporalEdge("rule:daily_hours", "rule_cap", str(val), ch, d.para_idx, evidence=text[:120]))

                m_uh = _USED_HOURS_RE.search(text)
                if m_uh and rule_max_hours is not None:
                    used = parse_zh_int(m_uh.group(1))
                    cap, r_ch, r_p, r_ev = rule_max_hours
                    if used and used > cap:
                        self.alerts.append(GraphAlert(
                            alert_type="rule-violation",
                            chapter_seq=ch,
                            para_idx=d.para_idx,
                            anchor_chapter_seq=r_ch,
                            anchor_para_idx=r_p,
                            entity="每日連線時間上限",
                            summary=f"Ch.{ch} P{d.para_idx} 連續在線 {used} 小時，違反 Ch.{r_ch} P{r_p} 設定的 {cap} 小時上限",
                            evidence=text[:160],
                            anchor_evidence=r_ev,
                            confidence=0.95,
                        ))

                m_ct = _CAP_TEAM_RE.search(text)
                if m_ct:
                    val = parse_zh_int(m_ct.group(1))
                    if val and 2 <= val <= 20 and rule_max_team is None:
                        rule_max_team = (val, ch, d.para_idx, text[:120])
                        self.edges.append(TemporalEdge("rule:team_size", "rule_cap", str(val), ch, d.para_idx, evidence=text[:120]))

                m_ut = _USED_TEAM_RE.search(text)
                if m_ut and rule_max_team is not None:
                    used = parse_zh_int(m_ut.group(1))
                    cap, r_ch, r_p, r_ev = rule_max_team
                    if used and used > cap:
                        self.alerts.append(GraphAlert(
                            alert_type="rule-violation",
                            chapter_seq=ch,
                            para_idx=d.para_idx,
                            anchor_chapter_seq=r_ch,
                            anchor_para_idx=r_p,
                            entity="隊伍人數上限",
                            summary=f"Ch.{ch} P{d.para_idx} 出現 {used} 人同行進入，違反 Ch.{r_ch} P{r_p} 設定的隊伍最多 {cap} 人限制",
                            evidence=text[:160],
                            anchor_evidence=r_ev,
                            confidence=0.93,
                        ))

                # --- 2. Character level / stat tracking ---
                for m_lv in _LEVEL_RE.finditer(text):
                    cname = m_lv.group(1)
                    for lead in ("看了一眼", "看了看", "了一眼", "看著", "看到", "盯著", "望著", "只有", "則是", "問道", "眼", "看", "了", "「", "『"):
                        if cname.startswith(lead) and len(cname) > len(lead) + 1:
                            cname = cname[len(lead):]
                    # If still 3-4 chars ending in a known tracked character name, resolve to it
                    for known in char_levels:
                        if cname.endswith(known) and len(known) >= 2:
                            cname = known
                            break
                    # Filter obvious non-names
                    if len(cname) < 2 or any(bad in cname for bad in ("等級", "建議", "首領", "提升", "頭上", "已經", "現在", "只有", "還是", "這個", "那個", "他們")):
                        continue
                    lv = int(m_lv.group(2))
                    prev = char_levels.get(cname)
                    if prev is None:
                        char_levels[cname] = (lv, ch, d.para_idx, text[:140])
                        self.edges.append(TemporalEdge(f"char:{cname}", "has_level", str(lv), ch, d.para_idx, evidence=text[:120]))
                    else:
                        prev_lv, p_ch, p_p, p_ev = prev
                        if lv < prev_lv and not _LEVEL_UP_RE.search(text):
                            self.alerts.append(GraphAlert(
                                alert_type="stat-drift",
                                chapter_seq=ch,
                                para_idx=d.para_idx,
                                anchor_chapter_seq=p_ch,
                                anchor_para_idx=p_p,
                                entity=cname,
                                summary=f"Ch.{ch} P{d.para_idx}「{cname}」等級降為 Lv.{lv}，與 Ch.{p_ch} P{p_p} 既定 Lv.{prev_lv} 矛盾（無掉級交代）",
                                evidence=text[:160],
                                anchor_evidence=p_ev,
                                confidence=0.92,
                            ))
                        elif lv > prev_lv:
                            char_levels[cname] = (lv, ch, d.para_idx, text[:140])
                            self.edges.append(TemporalEdge(f"char:{cname}", "has_level", str(lv), ch, d.para_idx, evidence=text[:120]))

                # --- 3. Item lifecycle: acquired / consumed / used ---
                # 3a. Acquired
                for pat in _ACQUIRE_PATTERNS:
                    for m in pat.finditer(text):
                        nid = self._resolve_item_node(m.group(1), ch, d.para_idx, create=True)
                        if nid:
                            item_state[nid] = ("active", ch, d.para_idx, text[:140])
                            item_ever_seen_before.setdefault(nid, ch)
                            self.edges.append(TemporalEdge("protagonist", "acquired", nid, ch, d.para_idx, evidence=text[:120]))

                # 3b. Consumed / destroyed / lost
                for pat in _CONSUME_PATTERNS:
                    for m in pat.finditer(text):
                        nid = self._resolve_item_node(m.group(1), ch, d.para_idx, create=True)
                        if nid:
                            item_state[nid] = ("consumed", ch, d.para_idx, text[:140])
                            item_ever_seen_before.setdefault(nid, ch)
                            self.edges.append(TemporalEdge("protagonist", "consumed", nid, ch, d.para_idx, valid_to_ch=ch, evidence=text[:120]))

                # 3c. Used -> check use-after-consumed & item-without-acquisition
                for pat in _USE_PATTERNS:
                    for m in pat.finditer(text):
                        surf = m.group(1)
                        nid = self._resolve_item_node(surf, ch, d.para_idx, create=False)
                        if nid and nid in item_state:
                            st, st_ch, st_p, st_ev = item_state[nid]
                            if st == "consumed" and ch > st_ch:
                                self.alerts.append(GraphAlert(
                                    alert_type="use-after-consumed",
                                    chapter_seq=ch,
                                    para_idx=d.para_idx,
                                    anchor_chapter_seq=st_ch,
                                    anchor_para_idx=st_p,
                                    entity=self.nodes[nid].canonical,
                                    summary=f"Ch.{ch} P{d.para_idx} 使用「{self._clean_item_name(surf)}」（對應 {self.nodes[nid].canonical}），但該物品已於 Ch.{st_ch} P{st_p} 毀損／消耗且未重新獲得",
                                    evidence=text[:160],
                                    anchor_evidence=st_ev,
                                    confidence=0.92,
                                ))
                                self.edges.append(TemporalEdge("protagonist", "used", nid, ch, d.para_idx, evidence=text[:120]))

                # Explicit pull of a named artifact from backpack/pocket with zero prior mention
                for m in _EXPLICIT_PULL_RE.finditer(text):
                    surf = m.group(1)
                    clean = self._clean_item_name(surf)
                    nid = self._resolve_item_node(clean, ch, d.para_idx, create=False)
                    if nid is None and ch >= min_ch + 3 and len(clean) >= 3:
                        self.alerts.append(GraphAlert(
                            alert_type="item-without-acquisition",
                            chapter_seq=ch,
                            para_idx=d.para_idx,
                            anchor_chapter_seq=None,
                            anchor_para_idx=None,
                            entity=clean,
                            summary=f"Ch.{ch} P{d.para_idx} 突然從隨身物品中取出具名道具「{clean}」，前文（Ch.{min_ch}–{ch - 1}）無任何獲得或提及紀錄",
                            evidence=text[:160],
                            anchor_evidence="(前文無紀錄)",
                            confidence=0.86,
                        ))
                        # Register so we don't duplicate alert in same chapter
                        self._resolve_item_node(clean, ch, d.para_idx, create=True)
                        item_ever_seen_before[f"item:{clean}"] = ch

                # Passive registration of mentioned items so ordinary early items are known
                for m in _NAMED_ITEM_RE.finditer(text):
                    clean = self._clean_item_name(m.group(1))
                    if len(clean) >= 2:
                        nid = self._resolve_item_node(clean, ch, d.para_idx, create=True)
                        if nid:
                            item_ever_seen_before.setdefault(nid, ch)

                # --- 4. Person-in-two-places (simultaneous split-location) ---
                # Pattern A: character explicitly stays behind at location A
                m_stay = re.search(r"([\u4e00-\u9fff]{2,3})(?:明確|決定|選擇|則|仍|還在|一直)?(?:留在|守在|待在|人在)([^，。]{2,8})", text)
                if m_stay:
                    cname, loc = m_stay.group(1), m_stay.group(2)
                    if not any(b in cname for b in ("他們", "我們", "大家", "自己", "有人", "沒有", "只能", "還是", "已經")):
                        ch_stay_loc[cname] = (loc, d.para_idx, text[:140])
                        self.edges.append(TemporalEdge(f"char:{cname}", "stay_at", loc, ch, d.para_idx, evidence=text[:120]))

                # Check if a stayed-behind character simultaneously acts at another explicit location in the same chapter
                for cname, (stay_loc, s_para, s_ev) in list(ch_stay_loc.items()):
                    if d.para_idx <= s_para:
                        continue
                    if cname in text and any(cue in text for cue in ("同一時間", "與此同時", "此時在", "卻在", "正站在", "正在")):
                        for gloc in _GAME_LOCS + _REALITY_LOCS:
                            if gloc in text and gloc not in stay_loc and stay_loc not in gloc:
                                self.alerts.append(GraphAlert(
                                    alert_type="person-in-two-places",
                                    chapter_seq=ch,
                                    para_idx=d.para_idx,
                                    anchor_chapter_seq=ch,
                                    anchor_para_idx=s_para,
                                    entity=cname,
                                    summary=f"Ch.{ch} P{d.para_idx}「{cname}」同時出現在「{gloc}」，但同章 P{s_para} 才明確留在「{stay_loc}」",
                                    evidence=text[:160],
                                    anchor_evidence=s_ev,
                                    confidence=0.90,
                                ))
                                break

                # --- 5. Era / Reality-vs-Game physics violation ---
                has_reality = any(loc in text for loc in _REALITY_LOCS)
                has_game_mech = any(mech in text for mech in _GAME_ONLY_MECHANICS)
                has_login = any(b in text for b in _LOGIN_BRIDGES)
                if has_reality and has_game_mech and not has_login:
                    self.alerts.append(GraphAlert(
                        alert_type="era-physics-violation",
                        chapter_seq=ch,
                        para_idx=d.para_idx,
                        anchor_chapter_seq=min_ch,
                        anchor_para_idx=0,
                        entity="現實/遊戲物理邊界",
                        summary=f"Ch.{ch} P{d.para_idx} 在現實場景中未登入即出現遊戲專屬機制（{[m for m in _GAME_ONLY_MECHANICS if m in text]}）",
                        evidence=text[:160],
                        anchor_evidence="世界觀規則：須戴上頭盔登入才進入遊戲系統",
                        confidence=0.91,
                    ))

        # Deduplicate alerts on (alert_type, chapter_seq, para_idx, entity)
        seen = set()
        deduped: List[GraphAlert] = []
        for a in self.alerts:
            key = (a.alert_type, a.chapter_seq, a.para_idx, a.entity)
            if key not in seen:
                seen.add(key)
                deduped.append(a)
        self.alerts = deduped
        return deduped
