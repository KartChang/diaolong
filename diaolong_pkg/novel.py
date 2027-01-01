"""雕龍 Novel Module — 17 deterministic/hybrid checks, entity-state tracker, and extractive summaries."""
from __future__ import annotations

import json
import os
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .core import AIRequest, Diagnostic, ToolBox, content_hash, register_rule

# --- Lexicons ---

# Round 8 audit: words that are normal in Taiwan and must not be flagged as mainland usage.
_TAIWAN_OK_TERMS = {"搞定", "優化"}

MAINLAND_TERMS: Dict[str, str] = {
    "熱搜": "熱門話題",
    "視頻": "影片",
    "軟件": "軟體",
    "硬件": "硬體",
    "信息": "資訊／訊息",
    "質量": "品質（若指物理質量除外）",
    "魚獲": "漁獲",
    "牛逼": "厲害／超強",
    "靠譜": "可靠／靠得住",
    "搞定": "處理好／解決",
    "網民": "網友",
    "博客": "部落格",
    "服務器": "伺服器",
    "網絡": "網路",
    "屏幕": "螢幕",
    "打印": "列印",
    "鼠標": "滑鼠",
    "默認": "預設",
    "優化": "最佳化",
    "激活": "啟用",
    "程序員": "工程師／程式設計師",
    "小區": "社區",
    "公交": "公車",
    "出租車": "計程車",
    "打車": "叫車",
    "立馬": "立刻／馬上",
    "啥玩意": "什麼東西",
    "咱們": "我們（視角色口音）",
}

# Common simplified-only characters that rarely/never belong in Traditional Chinese (TW)
SIMPLIFIED_CHARS = set("这为国发说时来对里后种经进过头开动点问学现产实长关义军农几划刘则刚创别剂剑务劳勋区医华协单卖卫厂历压厌厕厢厦厨去参双发变叙叠叶号叹叽吓吗吧吨听启吴呆呐呕呗员呗呜呢周味呵呼命咀咏咋和咨咫咬咱咳咸咽哀品哄哆哇哈响哎哑哒哔哗哟哥哦哩哪哭哮哲哺哼唁唆唇唉唐唤唬售唯唱唾啃商啊啡啤啥啦啪啬啃啸善喇喊喘喜喝喧喻丧吃乔单严")
# Keep only strictly simplified-only chars (remove any char that is valid Traditional!)
TRAD_OVERLAP = set("去參雙變敘葉號嘆員周味呵呼命咬咱咳咸咽哀品哄哇哈啞哥哦哩哪哭哲哼唇唉唐售唯唱唾啃商啊啡啤啥啦啪善喇喊喘喜喝喧喻吃")
SIMPLIFIED_ONLY = set("这为国发说时来对种经进过头开动点问学现产实长关义军农刘则刚创别剂剑务劳勋区医华协单卖卫厂历压厌厕厢厦厨参双变叙叠叶号叹叽吓吗吨听启吴呐呕呗呜咏咋响哒哔哗哟啸丧乔严")

SENSORY_LEXICON: Dict[str, List[str]] = {
    "視覺": ["看見", "望見", "瞥見", "閃爍", "微光", "昏暗", "刺眼", "泛白", "發黑", "通紅", "蒼白", "陰影", "輪廓", "倒影", "光線", "照亮", "斑駁"],
    "聽覺": ["聽見", "傳來", "聲響", "低語", "轟鳴", "沙沙", "咔噠", "滴答", "吱呀", "呼嘯", "迴盪", "寂靜", "喧鬧", "腳步聲", "喘息", "咳嗽", "嘶啞"],
    "嗅覺": ["聞到", "氣味", "香味", "臭味", "腥味", "焦味", "霉味", "泥土味", "血腥", "藥香", "煙味", "汗味", "清香", "刺鼻", "撲鼻"],
    "味覺": ["苦澀", "甘甜", "酸澀", "鹹味", "辛辣", "發苦", "回甘", "嘴裡", "舌尖", "喉嚨發乾", "吞嚥", "嘗出", "淡淡的甜"],
    "觸覺": ["冰冷", "冰涼", "溫熱", "滾燙", "粗糙", "滑膩", "刺痛", "發麻", "發抖", "僵硬", "黏膩", "乾燥", "潮濕", "壓迫", "疼痛", "發涼", "微微發燙"],
}

WARNING_KEYWORDS: Dict[str, List[str]] = {
    "血腥暴力": ["鮮血噴湧", "血肉模糊", "斬斷", "刺穿胸口", "屍體", "斷肢", "血流成河"],
    "抽菸": ["點起一根菸", "吸了一口菸", "香菸", "菸蒂", "抽菸", "吐出煙圈"],
    "自殺／自殘": ["自殺", "割腕", "跳樓", "輕生", "尋死"],
    "性暗示／成人": ["赤裸", "褪去衣衫", "喘息交纏", "侵犯"],
}

AI_ARTIFACTS = [
    r"作為一個\s*AI",
    r"身為\s*AI",
    r"以下是.*?(章節|正文|改寫|修改)",
    r"【待補】",
    r"\[TODO\]",
    r"\bTODO\b",
    r"\*\*[^*\n]{2,30}\*\*",
    r"^#{1,6}\s+",
]

FILLER_PHRASES = [
    "不得不說", "換句話說", "總而言之", "不可否認", "與此同時",
    "顯而易見", "毫無疑問", "令人震驚的是", "說時遲那時快", "就在這時",
    "下一秒", "緊接著", "突然之間", "只見", "竟然",
]

REALM_ORDER = [
    "凡人", "煉氣", "練氣", "築基", "金丹", "元嬰", "化神", "煉虛", "合體", "大乘", "渡劫", "真仙", "金仙",
]

CN_NUM_MAP = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def parse_cn_num(s: str) -> Optional[int]:
    s = s.strip()
    if s.isdigit():
        return int(s)
    total = 0
    cur = 0
    for ch in s:
        if ch in CN_NUM_MAP:
            cur = CN_NUM_MAP[ch]
        elif ch == "十":
            total += (cur if cur else 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur if cur else 1) * 100
            cur = 0
        elif ch == "千":
            total += (cur if cur else 1) * 1000
            cur = 0
        else:
            return None
    return total + cur


def extract_title_chapter_no(title: str) -> Optional[int]:
    m = re.search(r"第\s*([0-9一二兩三四五六七八九十百千零]+)\s*[章回節]", title or "")
    if not m:
        return None
    return parse_cn_num(m.group(1))


def anchor(text: str, max_len: int = 24) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    return t[:max_len] + ("…" if len(t) > max_len else "")


def shingles(text: str, n: int = 4) -> set:
    clean = re.sub(r"[\s，。！？、「」『』；：（）().,!?\"'—…\-]", "", text)
    if len(clean) < n:
        return {clean} if clean else set()
    return {clean[i:i + n] for i in range(len(clean) - n + 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def load_novel_chapters(path: Path) -> List[Dict[str, Any]]:
    """Load chapters from raw/*.json (with optional manifest.json) or *.txt/*.md files."""
    if path.is_file():
        if path.suffix == ".json":
            data = json.loads(path.read_text("utf-8"))
            if isinstance(data, list):
                return data
            return [data]
        text = path.read_text("utf-8")
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        return [{"seq": 1, "chapter_title": path.stem, "paragraphs": paras, "rating": "", "warnings": ""}]

    manifest_path = path / "manifest.json"
    chapters: List[Dict[str, Any]] = []
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text("utf-8"))
        for entry in manifest.get("chapters", []):
            cf = path / entry["file"]
            if cf.exists():
                rec = json.loads(cf.read_text("utf-8"))
                rec.setdefault("source_name", Path(entry["file"]).name)
                chapters.append(rec)
        if chapters:
            return chapters

    json_files = sorted(p for p in path.glob("*.json") if p.name != "manifest.json")
    if json_files:
        for idx, jf in enumerate(json_files, start=1):
            rec = json.loads(jf.read_text("utf-8"))
            rec.setdefault("seq", idx)
            rec.setdefault("source_name", jf.name)
            chapters.append(rec)
        return chapters

    txt_files = sorted(list(path.glob("*.txt")) + list(path.glob("*.md")))
    # 大綱、伏筆帳、分章計畫等規劃檔不是正文，不當作章節載入
    planning = {"outline.md", "foreshadowing.md", "bible.md", "ending.md", "state.md", "readme.md"}
    txt_files = [f for f in txt_files if f.name.lower() not in planning and not f.name.lower().startswith("chapters-plan")]
    for idx, tf in enumerate(txt_files, start=1):
        text = tf.read_text("utf-8")
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        title = tf.stem
        if paras and paras[0].startswith("#"):
            title = re.sub(r"^#+\s*", "", paras[0]).strip()
            paras = paras[1:]
        chapters.append({"seq": idx, "chapter_title": title, "paragraphs": paras, "rating": "", "warnings": "", "source_name": tf.name})
    return chapters


class NovelContext:
    def __init__(
        self,
        chapters: List[Dict[str, Any]],
        active_seqs: Optional[set] = None,
        prose_sweep: bool = False,
        packet_mode: str = "legacy",
        work_id: str = "",
        enable_plugins: bool = True,
        enable_vectors: bool = False,
        chunk_char_limit: int = 12000,
        bible: Optional[Dict[str, Any]] = None,
        chapter_states: Optional[List[Dict[str, Any]]] = None,
        chapter_states_dir: Optional[Any] = None,
        blind_stage: Optional[int] = None,
    ):
        self.chapters = chapters
        self.bible = bible
        self.chapter_states_provided = chapter_states
        self.chapter_states_dir = chapter_states_dir
        self.blind_stage = blind_stage
        self.chapter_states: List[Dict[str, Any]] = []
        self.bible_ledger_facts = 0
        self.active_seqs = active_seqs  # For incremental mode / eval-range: only emit per-chapter diags for active_seqs
        self.prose_sweep = prose_sweep
        self.packet_mode = packet_mode
        self.work_id = work_id or (chapters[0].get("work_title", "novel") if chapters else "novel")
        self.enable_plugins = enable_plugins
        self.enable_vectors = enable_vectors
        self.chunk_char_limit = chunk_char_limit
        self.entity_state_timeline: Dict[int, Dict[str, Any]] = {}
        self.summaries: List[Dict[str, Any]] = []
        self.chapter_stats: List[Dict[str, Any]] = []
        self._timeline_result: Any = None
        self._ledger: Any = None
        self._ledger_index: Any = None
        self._retrieval_alerts: List[Any] = []
        self._build_summaries_and_state()

    def is_active(self, seq: int) -> bool:
        return self.active_seqs is None or seq in self.active_seqs

    def _build_summaries_and_state(self) -> None:
        # Extractive summary + keyword fingerprint + basic entity state timeline
        state_chars: Dict[str, Dict[str, Any]] = {}
        for c in self.chapters:
            seq = c["seq"]
            paras = c.get("paragraphs", [])
            full = "\n".join(paras)
            chars = sum(len(p) for p in paras)

            # Keyword fingerprint: top 2-4 char CJK tokens appearing >= 2 times
            stop = {"這個", "那個", "沒有", "自己", "一個", "什麼", "已經", "知道", "開始", "不是", "可以", "就是", "他們", "我們", "因為", "所以", "如果", "但是", "現在", "時候", "一樣", "一下", "一點", "這麼", "那麼", "怎麼", "還是", "出來", "起來", "過去", "過來", "看著", "說道", "問道", "點了", "搖了"}
            toks = re.findall(r"[\u4e00-\u9fff]{2,4}", full)
            freq = Counter(t for t in toks if t not in stop)
            keywords = [k for k, v in freq.most_common(8) if v >= 2]

            # Extractive 3-line summary: first para + highest-keyword-density mid para + last para
            first_s = anchor(paras[0], 55) if paras else ""
            last_s = anchor(paras[-1], 55) if len(paras) > 1 else ""
            mid_s = ""
            if len(paras) > 2:
                best_p = max(paras[1:-1], key=lambda p: sum(1 for k in keywords if k in p))
                mid_s = anchor(best_p, 55)

            # Track simple character states (realm, level, alive/dead, injured)
            _state_bad_chars = set("的了是在有和與把被讓給對就也都還又再才只這那我你他她牠們什怎一二三四五六七八九十到從用往向衝建職議鬥說看走站坐")
            _state_bad_names = stop | {
                "鬥職業", "戰鬥職業", "職業", "衝到", "建議", "到一個", "他只是", "她只是", "只有", "只是",
                "玩家", "怪物", "系統", "技能", "裝備", "任務", "副本", "角色", "人物", "對方", "別人",
                "有人", "沒人", "所有人", "每個人", "一個人", "這個人", "那個人", "什麼人", "普通", "一般",
            }
            def _ok_state_name(nm: str) -> bool:
                if not (2 <= len(nm) <= 3) or nm in _state_bad_names:
                    return False
                if any(ch in _state_bad_chars for ch in nm):
                    return False
                if nm.endswith(("職業", "系統", "提示", "面板", "等級", "技能", "任務", "副本")):
                    return False
                return True
            for m in re.finditer(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{2,3})(?:突破到|晉升到?|達到|已是|已經是|境界為|修為在|修為是)(凡人|煉氣|練氣|築基|金丹|元嬰|化神|煉虛|合體|大乘|渡劫|真仙|金仙)", full):
                name, realm = m.group(1), m.group(2)
                if _ok_state_name(name):
                    state_chars.setdefault(name, {})["realm"] = realm
            for m in re.finditer(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{2,3})(?:升到|達到|目前|已經|的)?\s*(?:Lv\.?|等級)\s*(\d+)", full):
                name, lv = m.group(1), int(m.group(2))
                if _ok_state_name(name):
                    state_chars.setdefault(name, {})["level"] = lv

            self.entity_state_timeline[seq] = json.loads(json.dumps(state_chars, ensure_ascii=False))
            self.summaries.append({
                "seq": seq,
                "chapter_no": c.get("chapter_no"),
                "title": c.get("chapter_title", ""),
                "chars": chars,
                "paragraphs": len(paras),
                "keywords": keywords,
                "opening": first_s,
                "core": mid_s,
                "closing": last_s,
            })
            self.chapter_stats.append({"seq": seq, "chars": chars, "paragraphs": len(paras)})

    def make_toolbox(self) -> ToolBox:
        return ToolBox(chapters=self.chapters, state_timeline=self.entity_state_timeline)


# ======================== REGISTERED NOVEL RULES ========================

def _declared_no(c: Dict[str, Any]) -> Optional[int]:
    api_no = c.get("chapter_no")
    if api_no is not None:
        return int(api_no)
    return extract_title_chapter_no(c.get("chapter_title", ""))


def load_review_queue(ctx_path_hint: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load in-review chapters saved from /api/submissions/queue (optional)."""
    cands = []
    if ctx_path_hint:
        cands.append(ctx_path_hint)
    env = os.environ.get("DIAOLONG_QUEUE")
    if env:
        cands.append(Path(env))
    for c in cands:
        if c and c.exists():
            try:
                data = json.loads(c.read_text("utf-8"))
                return data if isinstance(data, list) else data.get("items", [])
            except Exception:
                return []
    return []


QUEUE_PATH: Optional[Path] = None  # set by CLI/driver before running


@register_rule("novel", "N-H1-GAP", "章號跳號、重複；對照審核佇列區分「審核中未上線」與「真缺章」")
def check_h1_gap(ctx: NovelContext) -> List[Diagnostic]:
    """Chapter-number continuity.

    Rules (tightened after false-positive calibration):
    * chapter_no is frequently null and titles stop carrying 「第 N 章」 after early chapters.
      Unnumbered chapters are counted as positions; the checker never compares a numbered
      chapter against a stale number carried across unnumbered chapters.
    * A forward jump is compared with the in-review queue (same work title). If every missing
      number is in review, it is reported as info 「審核中未上線」 rather than an author error.
    """
    diags: List[Diagnostic] = []
    chapters = ctx.chapters
    work_title = (chapters[0].get("work_title") if chapters else "") or ""
    queue = load_review_queue(QUEUE_PATH)
    q_nums = {int(q["chapter_no"]) for q in queue
              if q.get("chapter_no") is not None and (not work_title or q.get("work_title") == work_title)}
    q_unnum = sum(1 for q in queue if q.get("chapter_no") is None and (not work_title or q.get("work_title") == work_title))

    seen_no: Dict[int, int] = {}
    anchor_no: Optional[int] = None   # last declared number
    anchor_seq: Optional[int] = None  # seq where it was declared
    for c in chapters:
        seq = c["seq"]
        title = c.get("chapter_title", "")
        t_no = extract_title_chapter_no(title)
        api_no = c.get("chapter_no")
        if api_no is not None and t_no is not None and int(api_no) != t_no:
            diags.append(Diagnostic(
                code="N-H1-GAP", checklist_code="H1", severity="error", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=anchor(title),
                message=f"API 章號 ({api_no}) 與章題內章號 ({t_no}) 不一致",
                suggestion="統一章號欄位與標題內「第 N 章」數字",
            ))
        eff = _declared_no(c)
        if eff is None:
            continue  # unnumbered: position only, do not reset or reuse anchor
        if eff in seen_no:
            diags.append(Diagnostic(
                code="N-H1-GAP", checklist_code="H1", severity="error", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=anchor(title),
                message=f"章號重複：第 {eff} 章同時出現在目錄序 {seen_no[eff]} 與 {seq}",
                suggestion="核對是否重複上傳或章號填錯",
            ))
        else:
            seen_no[eff] = seq
        if anchor_no is None and seq > 1 and chapters[0]["seq"] == 1 and _declared_no(chapters[0]) is None:
            # Leading chapters carry no number: assume the work starts at chapter 1 and positions are consecutive.
            anchor_no, anchor_seq = 1, 1
        if anchor_no is not None and anchor_seq is not None:
            expected = anchor_no + (seq - anchor_seq)  # unnumbered chapters in between count as positions
            if eff < anchor_no:
                diags.append(Diagnostic(
                    code="N-H1-GAP", checklist_code="H1", severity="error", source="rule", module="novel",
                    location=f"Ch.{seq}", quote_anchor=anchor(title),
                    message=f"章號倒置：目錄序 {anchor_seq} 為第 {anchor_no} 章，目錄序 {seq} 為第 {eff} 章",
                    suggestion="確認章號或目錄順序",
                ))
            elif eff != expected:
                missing = list(range(expected, eff)) if eff > expected else []
                in_review = [n for n in missing if n in q_nums]
                unexplained = [n for n in missing if n not in q_nums]
                if missing and not unexplained:
                    sev, msg = "info", (f"章號跳號：目錄序 {anchor_seq}（第 {anchor_no} 章）到目錄序 {seq}（第 {eff} 章）之間，"
                                        f"第 {missing[0]}–{missing[-1]} 章共 {len(missing)} 章全部在審核佇列中，屬審核中未上線，非缺章")
                    sug = "不需作者修改；待審核通過後確認目錄順序"
                elif missing and in_review:
                    sev = "warning"
                    msg = (f"章號跳號：預期第 {expected} 章，實際第 {eff} 章；缺的 {len(missing)} 個章號中 {len(in_review)} 個在審核佇列，"
                           f"另有 {len(unexplained)} 個（{unexplained[:8]}）未見於已公開或審核佇列"
                           + (f"；佇列另有 {q_unnum} 章未填章號，可能即為這些章" if q_unnum else ""))
                    sug = "對照審核佇列未編號章的標題與內容，確認是否仍在審核"
                elif missing:
                    sev = "error" if not q_unnum else "warning"
                    msg = (f"章號跳號：預期第 {expected} 章，實際第 {eff} 章，缺第 {missing[0]}–{missing[-1]} 章"
                           + (f"；審核佇列有 {q_unnum} 章未填章號，需人工比對" if q_unnum else "；審核佇列亦無這些章號"))
                    sug = "確認是否漏章或未過審"
                else:
                    sev, msg, sug = "warning", f"章號前進不足：預期第 {expected} 章，實際第 {eff} 章", "確認章號"
                diags.append(Diagnostic(
                    code="N-H1-GAP", checklist_code="H1", severity=sev, source="rule", module="novel",
                    location=f"Ch.{seq}", quote_anchor=anchor(title), message=msg, suggestion=sug,
                    meta={"expected": expected, "actual": eff, "in_review": in_review, "unexplained": unexplained},
                ))
        anchor_no, anchor_seq = eff, seq
    return diags


@register_rule("novel", "N-H2-SEAM", "相鄰章接縫／章末懸念未承接")
def check_h2_seam(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    transition_words = ("隔天", "翌日", "次日", "幾天後", "一週後", "三天後", "半小時後", "這天", "清晨", "凌晨", "傍晚", "回到", "此時", "同一時間", "另一邊")
    for i in range(len(ctx.chapters) - 1):
        c1, c2 = ctx.chapters[i], ctx.chapters[i + 1]
        if not (ctx.is_active(c1["seq"]) or ctx.is_active(c2["seq"])):
            continue
        p1 = c1.get("paragraphs", [])
        p2 = c2.get("paragraphs", [])
        if not p1 or not p2:
            continue
        tail = "\n".join(p1[-2:])
        head = "\n".join(p2[:2])
        # Check if c1 ends with an unresolved question/cliffhanger
        ends_cliff = tail.rstrip().endswith(("？", "?", "……", "——", "！"))
        # Compute 2-char entity/term overlap between tail and head
        t1 = set(re.findall(r"[\u4e00-\u9fff]{2,3}", tail))
        t2 = set(re.findall(r"[\u4e00-\u9fff]{2,3}", head))
        overlap = len(t1 & t2)
        has_trans = any(w in head for w in transition_words)
        # Weekday/date openings and dialogue answers are normal scene transitions, not broken seams.
        head0 = p2[0].lstrip()
        normal_open = bool(re.match(r"^(?:第[一二三四五六七八九十]+週)?(?:星期[一二三四五六日]|[一二三四五六七八九十]+月[一二三四五六七八九十\d]+日|\d{1,2}月\d{1,2}日|「)", head0))
        if ends_cliff and overlap == 0 and not has_trans and not normal_open:
            # Uncertain semantic seam -> emit low-confidence warning AND escalate to AI!
            diags.append(Diagnostic(
                code="N-H2-SEAM", checklist_code="H2", severity="info", source="rule", module="novel",
                location=f"Ch.{c1['seq']}→Ch.{c2['seq']}",
                quote_anchor=f"尾：{anchor(p1[-1], 18)} ／ 頭：{anchor(p2[0], 18)}",
                message="接縫候選（僅供抽讀）：前章章末為問句／懸念，次章開頭無詞彙重疊；章末問句本身是常見收尾，不構成斷裂證據",
                suggestion="核對場景、人物位置與未完成動作是否順接",
                confidence=0.80,
            ))
            reqs.append(AIRequest(
                request_id=f"H2-seam-{c1['seq']}-{c2['seq']}",
                check_code="N-H2-SEAM", checklist_code="H2", module="novel", priority="low",
                location=f"Ch.{c1['seq']}→Ch.{c2['seq']}",
                span=f"[Ch.{c1['seq']} 結尾]\n{tail[:400]}\n\n[Ch.{c2['seq']} 開頭]\n{head[:400]}",
                question="請依 H2（相鄰章接縫與承接軟帳：場景時間／人物認得／知識狀態／物件去向／未完成動作）判讀這兩章接縫是否撞車？若是，附短引錨與建議。",
                allowed_tools=["chapter_stats", "entity_state_at", "verify_quote"],
            ))
    return diags, reqs


@register_rule("novel", "N-H3-POV", "書信／日記／獨白視角與人稱錯亂")
def check_h3_pov(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    letter_cue = re.compile(r"(寫道|信上寫|信裡寫|日記寫|紙條上寫|系統提示|【系統】|留言寫)")
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        for pi, p in enumerate(paras, start=1):
            if letter_cue.search(p):
                # Inside quoted letter/note, check if both 1st and 3rd person narrator mix unexpectedly
                quotes = re.findall(r"「([^」]{15,})」", p)
                for q in quotes:
                    has_first = "我" in q or "你" in q
                    has_third_narr = bool(re.search(r"讓他想起|令他|他心裡想|她心裡想", q))
                    if has_first and has_third_narr:
                        diags.append(Diagnostic(
                            code="N-H3-POV", checklist_code="H3", severity="warning", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(q),
                            message="書信／紙條／獨白引文內疑似混入第三人稱旁白",
                            suggestion="統一為寫信人／該視角之第一人稱口吻，並確認未超出該視角知識邊界",
                        ))
    return diags


@register_rule("novel", "N-H4-STATE", "跨章實體與狀態矛盾（生死／傷勢／境界等級／時間線）")
def check_h4_state(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    realm_idx = {r: i for i, r in enumerate(REALM_ORDER)}
    # Normalize 練氣 -> 煉氣 index
    realm_idx["練氣"] = realm_idx["煉氣"]

    last_realm: Dict[str, Tuple[int, str, int]] = {}  # name -> (idx, realm_str, seq)
    last_level: Dict[str, Tuple[int, int]] = {}        # name -> (lv, seq)
    dead_chars: Dict[str, int] = {}                    # name -> death_seq
    injured_chars: Dict[str, Tuple[int, str]] = {}     # name -> (seq, injury)
    lost_items: Dict[str, int] = {}                    # item -> lost_seq
    last_day: Optional[Tuple[int, int, str]] = None    # (day_num, seq, quote)

    stop = {"這個", "那個", "沒有", "自己", "一個", "什麼", "已經", "知道", "他們", "我們", "大家", "有人", "對方", "敵人", "怪物", "玩家", "老闆"}

    for c in ctx.chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", [])
        for pi, p in enumerate(paras, start=1):
            # 1. Cultivation realm regression
            for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:已經是|已是|已經|目前|現在|突破到|晉升到|達到|仍是|還是)(凡人|煉氣|練氣|築基|金丹|元嬰|化神|煉虛|合體|大乘|渡劫|真仙|金仙)", p):
                name, realm = m.group(1), m.group(2)
                if name in stop:
                    continue
                r_i = realm_idx[realm]
                if name in last_realm:
                    prev_i, prev_r, prev_seq = last_realm[name]
                    if r_i < prev_i and seq > prev_seq and not re.search(r"跌落|散功|壓制|偽裝|重修|自廢", p):
                        diags.append(Diagnostic(
                            code="N-H4-STATE", checklist_code="H4", severity="error", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                            message=f"境界倒退：{name} 在 Ch.{prev_seq} 已達「{prev_r}」，本章卻寫「{realm}」且未見跌境／偽裝交代",
                            suggestion="核對角色境界設定帳，若屬刻意偽裝或跌境請補交代（或走 D1 申報）",
                        ))
                last_realm[name] = (r_i, realm, seq)

            # 2. Game level regression
            for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:現在|目前|已經|升到|達到)?\s*[，,:：]?\s*(?:Lv\.?|等級)\s*(\d{1,3})", p):
                name, lv = m.group(1), int(m.group(2))
                # 「阿哲頭上的 Lv.19」: the token before Lv is a modifier, not a name. Bind to the nearest preceding known name.
                if name.endswith("的") or name in stop or re.search(r"(頭上|身上|旁邊|上面|下面)", name):
                    before = p[:m.start()]
                    cands = [(before.rfind(k), k) for k in last_level if before.rfind(k) >= 0 and len(before) - before.rfind(k) <= 12]
                    if not cands:
                        continue
                    name = max(cands)[1]
                if name in last_level:
                    prev_lv, prev_seq = last_level[name]
                    if lv < prev_lv and seq > prev_seq and not re.search(r"掉級|降級|死亡懲罰|小號|轉生", p):
                        diags.append(Diagnostic(
                            code="N-H4-STATE", checklist_code="H4", severity="error", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                            message=f"等級倒退：{name} 在 Ch.{prev_seq} 為 Lv.{prev_lv}，本章為 Lv.{lv} 且未交代掉級",
                            suggestion="核對角色等級數值帳",
                        ))
                last_level[name] = (lv, seq)

            # 3. Explicit death then later active speech/action
            for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:已經死了|當場死亡|斷氣了|氣絕身亡)", p):
                name = m.group(1)
                if name not in stop and name not in dead_chars:
                    dead_chars[name] = seq
            for dname, dseq in list(dead_chars.items()):
                if seq > dseq + 1 and re.search(rf"{re.escape(dname)}(?:笑著說|走過來|點了點頭|開口道|說道)", p):
                    if not re.search(r"回憶|夢裡|以前|生前|復活|鬼魂|幻覺", p):
                        diags.append(Diagnostic(
                            code="N-H4-STATE", checklist_code="H4", severity="warning", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                            message=f"疑似已死角色復活未交代：{dname} 在 Ch.{dseq} 提及死亡，本章卻正常出場對話",
                            suggestion="確認是否為回憶段落、同名人物或時間線矛盾",
                        ))
                        reqs.append(AIRequest(
                            request_id=f"H4-dead-{dname}-{seq}",
                            check_code="N-H4-STATE", checklist_code="H4", module="novel", priority="high",
                            location=f"Ch.{seq} P.{pi}", span=p[:350],
                            question=f"角色「{dname}」在 Ch.{dseq} 曾出現死亡描述，但在 Ch.{seq} 再度行動。這是回憶／靈異設定還是 H4 狀態矛盾？",
                            allowed_tools=["find_mentions", "entity_state_at", "verify_quote"],
                        ))

            # 4. Explicit day-count timeline regression (e.g., 第15天 -> 第12天 without flashback)
            dm = re.search(r"(?:來到這裡的|開服|進門|穿越後)?第\s*(\d{1,3})\s*天", p)
            if dm and not re.search(r"回憶|想起|之前|那天|當初|倒敘", p):
                dnum = int(dm.group(1))
                if last_day and dnum < last_day[0] and seq > last_day[1]:
                    diags.append(Diagnostic(
                        code="N-H4-STATE", checklist_code="H4", severity="warning", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=f"時間線日數疑倒流：Ch.{last_day[1]} 已到第 {last_day[0]} 天，本章卻稱第 {dnum} 天",
                        suggestion="確認是否為插敘／不同事件起算日，或時間線筆誤",
                    ))
                last_day = (dnum, seq, anchor(p))

            # 5. Severe injury state tracking (broken limb/severe wound -> vigorous action next ch without healing)
            for m in re.finditer(r"([\u4e00-\u9fff]{2,3})(?:斷了左手|斷了右手|右臂折斷|左腿骨折|身受重傷|昏迷不醒)", p):
                nm = m.group(1)
                if nm not in stop:
                    injured_chars[nm] = (seq, m.group(0))
            for nm, (iseq, inj) in list(injured_chars.items()):
                if seq > iseq:
                    if re.search(rf"{re.escape(nm)}[^。\n]{{0,12}}(?:痊癒|治好|包紮好|恢復|接好|醒來)", p):
                        del injured_chars[nm]
                    elif seq <= iseq + 3 and re.search(rf"{re.escape(nm)}(?:飛身躍起|雙手揮劍|狂奔|健步如飛|大打出手)", p):
                        diags.append(Diagnostic(
                            code="N-H4-STATE", checklist_code="H4", severity="warning", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                            message=f"身體狀態疑似矛盾：{nm} 於 Ch.{iseq}「{inj}」，尚未見治療／恢復交代卻劇烈行動",
                            suggestion="補交代傷勢恢復或忍痛負傷反應（參見 #165 H4 身體狀態帳）",
                        ))
                        del injured_chars[nm]

            # 6. Destroyed / lost named item re-used without retrieval
            for m in re.finditer(r"「([\u4e00-\u9fff]{2,6})」(?:碎成|毀了|燒毀|弄丟了|掉進海裡|被奪走)", p):
                lost_items[m.group(1)] = seq
            for itm, lseq in list(lost_items.items()):
                if seq > lseq:
                    if re.search(rf"(?:找回|修復|重鑄|拿回|撿回)[^。\n]{{0,10}}{re.escape(itm)}", p):
                        del lost_items[itm]
                    elif re.search(rf"(?:掏出|拿出|舉起|揮舞)[^。\n]{{0,6}}「?{re.escape(itm)}」?", p):
                        diags.append(Diagnostic(
                            code="N-H4-STATE", checklist_code="H4", severity="warning", source="rule", module="novel",
                            location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                            message=f"物件去向疑似矛盾：「{itm}」於 Ch.{lseq} 已遺失／毀損，本章未見取回卻再度使用",
                            suggestion="補交代物件取回／修復，或確認為另一件同名物",
                        ))
                        del lost_items[itm]
    ext = _try_external_ledger_check(ctx)
    if ext is not None:
        ext_d, ext_r = ext
        diags.extend(ext_d)
        reqs.extend(ext_r)
    return diags, reqs


@register_rule("novel", "N-H5-NUM", "數字／金額／物價錨異常")
def check_h5_num(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    # Track currency mentions per unit to detect unexplained 100x swings or obvious arithmetic mismatch
    price_history: Dict[str, List[Tuple[int, int, str]]] = defaultdict(list)
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            # Simple within-paragraph addition check: "A銀...B銀...一共C銀"
            m_sum = re.search(r"(\d+)\s*(銀|金|銅|元|塊|靈石|貢獻點)[^。\n]{0,20}?(\d+)\s*\2[^。\n]{0,15}?(?:一共|總共|合計|共)\s*(\d+)\s*\2", p)
            if m_sum:
                a, unit, b, tot = int(m_sum.group(1)), m_sum.group(2), int(m_sum.group(3)), int(m_sum.group(4))
                if a + b != tot and a * b != tot:
                    diags.append(Diagnostic(
                        code="N-H5-NUM", checklist_code="H5", severity="error", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=f"章內金額／數量加總不平：{a} + {b} ≠ {tot}（單位：{unit}）",
                        suggestion=f"重新驗算（{a} + {b} = {a+b}），或補交代差額來源",
                    ))
    return diags


@register_rule("novel", "N-H6-WARN", "分級／內容警告漏標")
def check_h6_warn(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        rating = (c.get("rating") or "").strip()
        warnings = (c.get("warnings") or "").strip()
        # Bug fix (v14): do not emit rating/warning mismatch if chapter has no rating or warning header at all
        if not rating and not warnings:
            continue
        _work_text_sample = " ".join((c.get("chapter_title") or "", c.get("work_title") or "", " ".join((c.get("paragraphs") or [])[:5])))
        _is_forensic = bool(re.search(r"仵作|驗屍|法醫|刑偵|命案|屍檢|衙門|捕快", _work_text_sample))
        _is_xianxia = bool(re.search(r"修仙|修真|靈氣|煉氣|築基|金丹|仙門|魔修|劍氣|法寶|飛劍|武林|俠客", _work_text_sample))
        seen_cats = set()
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            for wcat, kws in WARNING_KEYWORDS.items():
                if wcat in seen_cats:
                    continue
                for kw in kws:
                    if kw in p:
                        if kw == "屍體" and _is_forensic:
                            continue
                        # 「斬斷他的線／斬斷魚線」 or xianxia/wuxia sword combat is not unexpected graphic gore
                        if kw == "斬斷" and (re.search(r"斬斷[^。]{0,6}(線|魚線|繩|枷鎖|念頭|因果|靈脈|觸手)", p) or _is_xianxia):
                            continue
                        smoke_sev = None
                        if wcat == "抽菸":
                            # delivered goods or a background crowd mention is not a smoking scene
                            if re.search(r"訂單|送給|一包|有的抽菸|有人抽菸", p):
                                smoke_sev = "info"
                        # Check if warnings already mention related category
                        covered = any(t in warnings for t in [wcat[:2], kw[:2], "暴力", "血", "菸", "煙", "死", "成人"])
                        if not covered and (not warnings or rating == "普遍級"):
                            diags.append(Diagnostic(
                                code="N-H6-WARN", checklist_code="H6", severity=(smoke_sev or "warning"), source="rule", module="novel",
                                location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                                message=f"正文出現「{kw}」（屬{wcat}），但本章分級為「{rating or '未標'}」、警告欄「{warnings or '空'}」",
                                suggestion=f"確認是否需於內容提醒補標「{wcat}」或調整分級",
                            ))
                            seen_cats.add(wcat)
                            break
    return diags



def _retell_blocks(paras, first, second):
    n = len(paras)
    if second - first < 8 or second > n - 3:
        return None
    earlier = [shingles(x, 4) for x in paras[:second - 1] if len(x) >= 20]
    hits = 0; total = 0
    for x in paras[second - 1:]:
        if len(x) < 20:
            continue
        total += 1
        sx = shingles(x, 4)
        if any(jaccard(sx, e) >= 0.5 for e in earlier):
            hits += 1
    if total >= 3 and hits / total >= 0.4:
        return (second, n)
    return None


_QUOTE_CUES = re.compile(r"巡邏簿|簿子|紀錄|信上|紙條|報紙|筆記|抄|再讀|重讀|翻到|翻開|原本只有|一字不差|筆跡|對照")
_CALLBACK_CUES = re.compile(r"想起|記得|原本|又是|再次|同樣|一樣的")


def _cross_dup_kind(ctx, gseq, gpi, seq, pi, p):
    by = {c["seq"]: c for c in ctx.chapters}
    def ctx_text(s_, i):
        ps = by[s_].get("paragraphs", [])
        return " ".join(ps[max(0, i - 3): i + 1])
    here = ctx_text(seq, pi)
    norm = re.sub(r"\s+", "", p)
    occ = sum(1 for c in ctx.chapters for x in c.get("paragraphs", []) if re.sub(r"\s+", "", x) == norm)
    if p.lstrip().startswith(("「", "『", "【")) and (_QUOTE_CUES.search(here) or _CALLBACK_CUES.search(here)):
        return "quote"
    if occ >= 3:
        return "motif"
    if len(p) <= 60:
        return "motif"
    return "other"


@register_rule("novel", "N-H7-DUP", "章內或跨章整段重複／貼稿事故")
def check_h7_dup(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    global_hashes: Dict[str, Tuple[int, int, str]] = {}
    for c in ctx.chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", [])
        seen_in_ch: Dict[str, int] = {}
        shingle_list: List[Tuple[int, set, str]] = []
        for pi, p in enumerate(paras, start=1):
            if len(p) < 25:
                continue
            norm = re.sub(r"\s+", "", p)
            h = content_hash(norm)
            if h in seen_in_ch:
                first = seen_in_ch[h]
                blocks = _retell_blocks(paras, first, pi)
                diags.append(Diagnostic(
                    code="N-H7-DUP", checklist_code="H7", severity="error", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                    message=(f"章內整段原文重複：與本章 P.{first} 完全相同" +
                             (f"；且 P.{pi} 之後的段落大段重述本章前段（重述區塊約 P.{blocks[0]}–P.{blocks[1]}），疑為同章後半重寫前半未刪" if blocks else "（疑似貼稿事故）")),
                    suggestion="刪除重複段落；若後半是重寫稿，保留其中一版",
                    meta={"retell_block": blocks},
                ))
            else:
                seen_in_ch[h] = pi
            if h in global_hashes and global_hashes[h][0] != seq:
                gseq, gpi, _ = global_hashes[h]
                if ctx.is_active(seq):
                    kind = _cross_dup_kind(ctx, gseq, gpi, seq, pi, p)
                    if kind == "quote":
                        sev, ck, msg, sug = "info", "H7", f"跨章重引原文：與 Ch.{gseq} P.{gpi} 相同，但上下文顯示為角色重讀文件／刻意回扣，非貼稿事故", "可保留；如需區隔可用引號或縮排"
                    elif kind == "motif":
                        sev, ck, msg, sug = "info", "R3", f"跨章重複的固定過場／例行段落：與 Ch.{gseq} P.{gpi} 相同，屬套路化重複（R3），非貼稿事故", "改寫過場句，避免每次下潛／轉場都用同一段文字"
                    else:
                        sev, ck, msg, sug = "warning", "H7", f"跨章整段原文重複：與 Ch.{gseq} P.{gpi} 完全相同，未見重讀或回扣語境", "檢查是否誤貼前章段落"
                    diags.append(Diagnostic(
                        code="N-H7-DUP", checklist_code=ck, severity=sev, source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p), message=msg, suggestion=sug,
                        meta={"dup_kind": kind, "first": [gseq, gpi]},
                    ))
            else:
                global_hashes[h] = (seq, pi, anchor(p))

            # Within-chapter near-duplicate shingle check
            sh = shingles(p, 4)
            for prev_pi, prev_sh, _ in shingle_list:
                if pi - prev_pi <= 12 and jaccard(sh, prev_sh) >= 0.78:
                    motif = p.lstrip().startswith(("「", "『")) and paras[prev_pi - 1].lstrip().startswith(("「", "『"))
                    if motif:
                        continue  # Round 4: deliberate document-style record entries are not duplicates
                    diags.append(Diagnostic(
                        code="N-H7-DUP", checklist_code="H7", severity=("info" if motif else "warning"), source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=(f"相鄰引文條目格式相同、僅年份等欄位不同（紀錄體母題，非貼稿）：與 P.{prev_pi} 重疊 {jaccard(sh, prev_sh):.0%}" if motif
                                 else f"章內高度重複段落：與 P.{prev_pi} 字詞重疊度達 {jaccard(sh, prev_sh):.0%}"),
                        suggestion="確認是否換句話說重複交代或貼稿殘留",
                    ))
                    break
            shingle_list.append((pi, sh, anchor(p)))
    return diags


@register_rule("novel", "N-R1-POEM", "打油詩式碎短句／過度壓縮口號句")
def check_r1_poem(ctx: NovelContext) -> List[Diagnostic]:
    # Round 4: disabled. Calibration showed every R1 hit was deliberate rhythm (counting, enumeration, inserted emphasis).
    return []
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            # Ignore pure dialogue lines (could be character catchphrase)
            if p.startswith("「") and p.endswith("」"):
                continue
            for sent in re.split(r"[。！？]", p):
                parts = [x.strip() for x in sent.split("，") if x.strip()]
                if len(parts) >= 3 and all(2 <= len(x) <= 4 for x in parts):
                    diags.append(Diagnostic(
                        code="N-R1-POEM", checklist_code="R1", severity="info", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(sent),
                        message=f"疑似打油詩式碎短句（連續 {len(parts)} 個短分句：{'／'.join(parts[:4])}）",
                        suggestion="若非角色招牌台詞或規矩條文，建議改寫為自然完整敘述",
                    ))
                    break
    return diags



def _quote_balanced_multipara(paras: List[str], op: str, cl: str) -> bool:
    """Traditional multi-paragraph quotation: the first paragraph opens 「 and does not close;
    each continuation paragraph re-opens 「 at its start; only the last paragraph closes 」.
    A 「 that begins a paragraph while a quotation is still open is a continuation marker."""
    depth = 0
    for p in paras:
        t = p.lstrip()
        for i, ch in enumerate(p):
            if ch == op:
                if p[:i].strip() == "" and depth > 0:
                    continue  # continuation marker
                depth += 1
            elif ch == cl:
                depth -= 1
                if depth < 0:
                    return False
    return depth == 0


@register_rule("novel", "N-R2-TERM", "台灣用語／簡體字／壞字／標點與括號配對")
def check_r2_term(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    para_pairs = [("（", "）"), ("(", ")")]
    chap_pairs = [("「", "」"), ("『", "』")]
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        full_ch = "\n".join(c.get("paragraphs", []))
        for op, cl in chap_pairs:
            if full_ch.count(op) != full_ch.count(cl) and not _quote_balanced_multipara(c.get("paragraphs", []), op, cl):
                diags.append(Diagnostic(
                    code="N-R2-TERM", checklist_code="R2", severity="warning", source="rule", module="novel",
                    location=f"Ch.{seq}", quote_anchor=f"全章 {op}:{full_ch.count(op)} / {cl}:{full_ch.count(cl)}",
                    message=f"全章引號未成對：{op} 出現 {full_ch.count(op)} 次、{cl} 出現 {full_ch.count(cl)} 次",
                    suggestion="核對全章漏關或多出的引號",
                ))
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            # 1. Corrupted/garbled chars
            if "\ufffd" in p or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", p):
                diags.append(Diagnostic(
                    code="N-R2-TERM", checklist_code="R2", severity="error", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                    message="偵測到壞字／亂碼或異常控制字元",
                    suggestion="修復編碼壞字後重存",
                ))
            # 2. Mainland terms
            for term, rep in MAINLAND_TERMS.items():
                if term in _TAIWAN_OK_TERMS:
                    continue  # round 8 audit: normal Taiwan usage
                if term in p:
                    diags.append(Diagnostic(
                        code="N-R2-TERM", checklist_code="R2", severity="info", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=f"大陸慣用語／錯別字：「{term}」",
                        suggestion=f"台灣讀者建議改為「{rep}」",
                    ))
            # 3. Simplified Chinese characters
            simp_hits = sorted({ch for ch in p if ch in SIMPLIFIED_ONLY})
            if simp_hits:
                diags.append(Diagnostic(
                    code="N-R2-TERM", checklist_code="R2", severity="warning", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                    message=f"繁體正文混入簡體字：{''.join(simp_hits[:8])}",
                    suggestion="統一轉為台灣繁體用字",
                ))
            # 4. Half-width punctuation mixed in Chinese text
            if re.search(r"[\u4e00-\u9fff][,;:!?][\u4e00-\u9fff]", p):
                diags.append(Diagnostic(
                    code="N-R2-TERM", checklist_code="R2", severity="info", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                    message="中文句子中混用半形標點符號（, ; : ! ?）",
                    suggestion="改為全形中文標點",
                ))
            # 5. Unbalanced quotes / brackets
            for op, cl in para_pairs:
                if p.count(op) != p.count(cl):
                    diags.append(Diagnostic(
                        code="N-R2-TERM", checklist_code="R2", severity="warning", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=f"引號／括號未成對：{op} 出現 {p.count(op)} 次、{cl} 出現 {p.count(cl)} 次",
                        suggestion="補齊或修正漏關的引號／括號",
                    ))
    return diags


@register_rule("novel", "N-R3-LEN", "單章字數下限、離群值與章長公式化變異係數（CV）")
def check_r3_len(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    lengths = [s["chars"] for s in ctx.chapter_stats if s["chars"] > 0]
    for s in ctx.chapter_stats:
        seq, ch_len = s["seq"], s["chars"]
        if not ctx.is_active(seq):
            continue
        if ch_len < 200:
            diags.append(Diagnostic(
                code="N-R3-LEN", checklist_code="R3", severity="error", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"全章僅 {ch_len} 字",
                message=f"低於主站最低字數下限（200 字）：本章僅 {ch_len} 字",
                suggestion="補全章節內容至至少 200 字以上（主流網文建議 1,800+ 字）",
            ))
        elif ch_len < 800:
            diags.append(Diagnostic(
                code="N-R3-LEN", checklist_code="R3", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"全章 {ch_len} 字",
                message=f"章節偏短（{ch_len} 字），可能尚未展開即結束",
                suggestion="檢視是否份量失衡或可與鄰章合併",
            ))
    # Window/work-level CV check (thread #467)
    if len(lengths) >= 10:
        mean_l = statistics.mean(lengths)
        sd_l = statistics.stdev(lengths)
        cv = (sd_l / mean_l) if mean_l else 0.0
        if cv < 0.06:
            seqs = [s["seq"] for s in ctx.chapter_stats if s["chars"] > 0]
            scope = f"統計（Ch.{seqs[0]}–Ch.{seqs[-1]}，共 {len(lengths)} 章）"
            diags.append(Diagnostic(
                code="N-R3-LEN", checklist_code="R3", severity="info", source="rule", module="novel",
                location=scope, quote_anchor=f"均值 {mean_l:.0f} 字，CV={cv*100:.1f}%",
                message=f"{scope}章長變異係數僅 {cv*100:.1f}%（< 6%），各章字數高度鎖死，疑似 AI 產線公式化節奏（參見 board #467）",
                suggestion="允許依劇情需要自然拉長高潮章或精簡過渡章，勿硬卡固定字數",
                category="stat_note",
            ))
    return diags


@register_rule("novel", "N-R3-PAD", "章首前情提要灌水、套語密度與模板疲勞")
def check_r3_pad(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    # 1. Opening recap padding vs previous chapter's closing
    for i in range(len(ctx.chapters) - 1):
        c1, c2 = ctx.chapters[i], ctx.chapters[i + 1]
        if not ctx.is_active(c2["seq"]):
            continue
        p1, p2 = c1.get("paragraphs", []), c2.get("paragraphs", [])
        if not p1 or not p2:
            continue
        sh1 = shingles("".join(p1[-2:]), 4)
        sh2 = shingles("".join(p2[:2]), 4)
        sim = jaccard(sh1, sh2)
        if sim >= 0.42:
            diags.append(Diagnostic(
                code="N-R3-PAD", checklist_code="R3", severity="warning", source="rule", module="novel",
                location=f"Ch.{c2['seq']} P.1", quote_anchor=anchor(p2[0]),
                message=f"章首前情提要灌水嫌疑：開頭兩段與前章（Ch.{c1['seq']}）結尾字詞重疊達 {sim:.0%}",
                suggestion="精簡重複複述，直接推進新動作或新資訊",
            ))

    # 2. Filler density + consecutive identical opening patterns (template fatigue, #477)
    open_types: List[Tuple[int, str]] = []
    for c in ctx.chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", [])
        full = "\n".join(paras)
        chars = max(1, len(full))
        filler_hits = sum(full.count(fp) for fp in FILLER_PHRASES)
        density = filler_hits / (chars / 1000.0)
        if ctx.is_active(seq) and density >= 5.0:
            diags.append(Diagnostic(
                code="N-R3-PAD", checklist_code="R3", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=anchor(paras[0]) if paras else "",
                message=f"口水連接詞／套語密度偏高（每千字 {density:.1f} 次，共 {filler_hits} 次）",
                suggestion="減少「就在這時／下一秒／緊接著／竟然」等套語堆砌",
            ))
        if paras:
            p0 = paras[0]
            if p0.startswith("「"):
                otype = "對話開場"
            elif re.search(r"^(第|五|四|三|二|一|凌晨|清晨|隔天|翌日|傍晚|晚上|早上|\d)", p0):
                otype = "時間報時開場"
            else:
                otype = "敘述開場"
            open_types.append((seq, otype))

    # Flag 6+ consecutive identical opening types (template fatigue)
    run_len = 1
    for i in range(1, len(open_types)):
        if open_types[i][1] == open_types[i - 1][1]:
            run_len += 1
            if run_len == 7:
                start_s = open_types[i - 6][0]
                end_s = open_types[i][0]
                diags.append(Diagnostic(
                    code="N-R3-PAD", checklist_code="R3", severity="info", source="rule", module="novel",
                    location=f"Ch.{start_s}–Ch.{end_s}", quote_anchor=f"連續 7+ 章「{open_types[i][1]}」",
                    message=f"疑似開場模板疲勞：Ch.{start_s} 起連續至少 7 章皆採「{open_types[i][1]}」（參見 board #477）",
                    suggestion="適度輪替開場切入點（對話／動作／場景／物件）",
                ))
        else:
            run_len = 1
    return diags


@register_rule("novel", "N-R4-NAME", "專有名詞／角色名一字之差異寫偵測")
def check_r4_name(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    # Extract candidate 2-3 char character names occurring before speech/action verbs
    name_counts: Counter = Counter()
    name_first_loc: Dict[str, Tuple[int, str]] = {}
    verb_pat = re.compile(r"([\u4e00-\u9fff]{2,3})(?:說道|問道|笑道|點頭|搖頭|皺眉|嘆了口氣|站起身|轉身|低聲說|開口道)")
    stop = {"自己", "對方", "大家", "有人", "沒有", "這個", "那個", "什麼", "他們", "我們", "你們", "老人", "青年", "女子", "男子", "女孩", "男孩", "老闆", "店員", "掌櫃", "師兄", "師姐", "師父"}
    for c in ctx.chapters:
        seq = c["seq"]
        for p in c.get("paragraphs", []):
            for m in verb_pat.finditer(p):
                nm = m.group(1)
                if nm in stop or nm[0] in "這那有沒就不都也還把被讓向從在對跟給說問笑看走站轉低開" or nm[-1] in "點搖卻又也還就才只便則已並將":
                    continue
                name_counts[nm] += 1
                name_first_loc.setdefault(nm, (seq, anchor(p)))

    # Round 10: check full-text counts, ledger/bible membership, and co-occurrence before flagging
    # (prevents false positives between distinct real characters sharing a surname/prefix, e.g. 林若安 vs 林若瑄).
    known_ledger_names: set = set()
    ledger = getattr(ctx, "_ledger", None)
    if ledger and getattr(ledger, "characters", None):
        known_ledger_names.update(ledger.characters.keys())
    bible = getattr(ctx, "bible", None)
    if bible:
        for ch_entry in bible.get("characters", []) or []:
            if ch_entry.get("name"):
                known_ledger_names.add(ch_entry["name"])
            known_ledger_names.update(a for a in (ch_entry.get("aliases", []) or []) if a)

    # Compare frequent names (>= 5) against rare 1-char-diff variants (1..3 occurrences)
    major = [n for n, cnt in name_counts.items() if cnt >= 5 and len(n) == 3]
    minor = [n for n, cnt in name_counts.items() if 1 <= cnt <= 3 and len(n) == 3]
    all_work_texts = ["\n".join(c.get("paragraphs", [])) for c in ctx.chapters]
    full_corpus = "\n".join(all_work_texts)
    flagged = set()
    for mn in major:
        for rn in minor:
            if rn == mn or (mn, rn) in flagged:
                continue
            diffs = sum(1 for a, b in zip(mn, rn) if a != b)
            if diffs == 1 and mn[0] == rn[0]:  # Same surname, 1 char diff
                # Skip if rn is an established distinct character in ledger/bible, appears >=4 times in full text,
                # or co-occurs in the same chapter/paragraph with mn (sibling/distinct character).
                if rn in known_ledger_names or full_corpus.count(rn) >= 4:
                    continue
                # If both appear together in the same sentence with an explicit relation/conjunction, they are distinct people.
                rel_cooccur = any(
                    mn in s and rn in s and re.search(r"弟弟|哥哥|姐姐|妹妹|兒子|女兒|父親|母親|兄弟|姊妹|和|與|跟|像|比", s)
                    for ct in all_work_texts
                    for s in re.split(r"[。！？\n]", ct)
                )
                if rel_cooccur:
                    continue
                flagged.add((mn, rn))
                rseq, ranc = name_first_loc[rn]
                diags.append(Diagnostic(
                    code="N-R4-NAME", checklist_code="R4", severity="warning", source="rule", module="novel",
                    location=f"Ch.{rseq}", quote_anchor=ranc,
                    message=f"疑似角色名異寫／錯字：「{rn}」（僅出現 {name_counts[rn]} 次）與高頻角色「{mn}」（{name_counts[mn]} 次）僅差一字",
                    suggestion=f"確認「{rn}」是否為「{mn}」的筆誤，或屬不同角色／未交代別名",
                ))
    return diags


@register_rule("novel", "N-SENSE", "五感描寫密度過低或過高（灌水嫌疑）")
def check_sense(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        full = "\n".join(c.get("paragraphs", []))
        chars = max(1, len(full))
        counts = {k: sum(full.count(w) for w in ws) for k, ws in SENSORY_LEXICON.items()}
        total = sum(counts.values())
        density = total / (chars / 1000.0)
        kinds = sum(1 for v in counts.values() if v > 0)
        if chars >= 1000 and total == 0:
            diags.append(Diagnostic(
                code="N-SENSE", checklist_code="寫稿規則", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"全章 {chars} 字，五感詞 0 次",
                message="本章五感描寫偏弱（詞庫命中 0 次），臨場感可能不足",
                suggestion="在關鍵動作或場景適度補入 1–2 處視／聽／觸／嗅／味細節",
            ))
        elif density >= 14.0:
            diags.append(Diagnostic(
                code="N-SENSE", checklist_code="寫稿規則", severity="warning", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"每千字 {density:.1f} 次（{kinds} 感）",
                message=f"五感描寫密度過高（每千字 {density:.1f} 次），疑有重複感官細節灌水嫌疑",
                suggestion="刪除未帶來新狀態的重複感官描寫（參見 board #606）",
            ))
    return diags


@register_rule("novel", "N-DIALOG", "對話比例過低或過高")
def check_dialog(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        full = "\n".join(c.get("paragraphs", []))
        if len(full) < 800:
            continue
        dlg_chars = sum(len(m.group(1)) for m in re.finditer(r"「([^」]*)」", full))
        ratio = dlg_chars / len(full)
        if ratio < 0.04:
            diags.append(Diagnostic(
                code="N-DIALOG", checklist_code="寫稿規則", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"對話佔比 {ratio:.1%}",
                message=f"對話比例極低（{ratio:.1%}），全章幾乎為純旁白／說明",
                suggestion="確認是否刻意營造獨白氛圍，否則可適度穿插互動對話",
            ))
        elif ratio > 0.78:
            diags.append(Diagnostic(
                code="N-DIALOG", checklist_code="寫稿規則", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"對話佔比 {ratio:.1%}",
                message=f"對話比例極高（{ratio:.1%}），動作與環境描寫可能不足",
                suggestion="補充人物微動作與場景反應，避免變成純劇本對白",
            ))
    return diags


_BOLD_SYS_PANEL_RE = re.compile(r"\*\*【[^】\n]+】\*\*")


def _work_uses_bold_system_panels(ctx: "NovelContext", seq: Any) -> bool:
    """Learn whether the work consistently wraps system panels 【...】 in ** bold (round 11)."""
    cache = getattr(ctx, "_bold_sys_panel_cache", None)
    if cache is None:
        cache = {}
        setattr(ctx, "_bold_sys_panel_cache", cache)
    try:
        wk = _work_key_map(ctx).get(int(seq), "")
    except Exception:
        wk = ""
    if wk in cache:
        return cache[wk]
    hits = 0
    for oc in ctx.chapters:
        if not _same_work(ctx, oc["seq"], seq):
            continue
        for op in oc.get("paragraphs", []):
            if _BOLD_SYS_PANEL_RE.search(op):
                hits += 1
                if hits >= 2:
                    cache[wk] = True
                    return True
    cache[wk] = False
    return False


@register_rule("novel", "N-ARTIFACT", "AI 殘留物、佔位符與外洩 Markdown")
def check_artifact(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    compiled = [re.compile(pat) for pat in AI_ARTIFACTS]
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        allow_bold_panel = _work_uses_bold_system_panels(ctx, seq)
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            for rx in compiled:
                m = rx.search(p)
                if m:
                    is_md = m.group(0).startswith("**")
                    if is_md and allow_bold_panel:
                        # Skip if every **...** span in this paragraph is a system panel **【...】**
                        stripped = _BOLD_SYS_PANEL_RE.sub("", p)
                        if not re.search(r"\*\*[^*\n]+\*\*", stripped):
                            continue
                    diags.append(Diagnostic(
                        code="N-ARTIFACT", checklist_code="R2" if is_md else "寫稿規則",
                        severity="warning" if is_md else "error", source="rule", module="novel",
                        location=f"Ch.{seq} P.{pi}", quote_anchor=anchor(p),
                        message=(f"正文直接顯示 Markdown 粗體符號（格式外洩，非 AI 殘留判定）：「{m.group(0)[:24]}」" if is_md
                                 else f"偵測到疑似 AI 產出殘留／佔位符：「{m.group(0)[:24]}」"),
                        suggestion="移除 ** 符號，改用系統框【】或粗體樣式" if is_md else "清理模板字樣",
                    ))
                    break
    return diags


@register_rule("novel", "N-TITLE", "章題與正文脫節檢查")
def check_title_match(ctx: NovelContext) -> List[Diagnostic]:
    # Round 4: disabled. A thematic title whose words do not appear in the body is not a defect.
    return []
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        title = re.sub(r"第[0-9一二兩三四五六七八九十百千零]+[章回節][：:\s〈《]*", "", c.get("chapter_title", ""))
        title = re.sub(r"[〉》]", "", title).strip()
        terms = [t for t in re.findall(r"[\u4e00-\u9fff]{2,4}", title) if t not in {"不是", "沒有", "一個", "這個", "最後", "第一", "開始", "之後"}]
        if not terms:
            continue
        full = "\n".join(c.get("paragraphs", []))
        # Tightened: a title word absent from the body is normal for thematic titles. Only flag when
        # not even a single two-character slice of the title appears anywhere in the chapter.
        slices = {title[i:i+2] for i in range(len(title) - 1) if re.match(r"[\u4e00-\u9fff]{2}", title[i:i+2])}
        if len(full) >= 300 and slices and not any(t in full for t in terms) and not any(x in full for x in slices):
            diags.append(Diagnostic(
                code="N-TITLE", checklist_code="R3", severity="info", source="rule", module="novel",
                location=f"Ch.{seq}", quote_anchor=f"章題：{title}",
                message=f"章題關鍵詞（{'、'.join(terms)}）未在正文中直接出現",
                suggestion="確認是否採隱喻式章題，或誤貼錯章",
            ))
    return diags


@register_rule("novel", "N-FORESHADOW", "疑似未碰觸／爛尾伏筆候選追蹤")
def check_foreshadow(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    if len(ctx.chapters) < 15:
        return diags, reqs
    # Detect emphasized mystery items (e.g. 「XX」 + 秘密/謎/線索/紙條/鑰匙/印記/符號/信封)
    mystery_cue = re.compile(r"「([\u4e00-\u9fffA-Za-z0-9]{2,8})」[^。\n]{0,18}(?:秘密|線索|奇怪|詭異|記號|印記|伏筆|來歷|不明|藏著)")
    first_seen: Dict[str, Tuple[int, str]] = {}
    last_seen: Dict[str, int] = {}
    mention_chaps: Dict[str, set] = defaultdict(set)

    for c in ctx.chapters:
        seq = c["seq"]
        full = "\n".join(c.get("paragraphs", []))
        for m in mystery_cue.finditer(full):
            term = m.group(1)
            if term not in first_seen:
                first_seen[term] = (seq, anchor(m.group(0)))
        for term in list(first_seen.keys()):
            if term in full:
                last_seen[term] = seq
                mention_chaps[term].add(seq)

    max_seq = ctx.chapters[-1]["seq"]
    for term, (fseq, fanc) in first_seen.items():
        lseq = last_seen.get(term, fseq)
        gap = max_seq - lseq
        if gap >= 35 and len(mention_chaps[term]) <= 2:
            diags.append(Diagnostic(
                code="N-FORESHADOW", checklist_code="寫稿規則", severity="info", source="rule", module="novel",
                location=f"Ch.{fseq}", quote_anchor=fanc,
                message=f"疑似未再碰觸之伏筆候選：「{term}」於 Ch.{fseq} 出現，最後提及於 Ch.{lseq}，之後連續 {gap} 章未再現（參見 board #172）",
                suggestion="核對伏筆帳本：安排中段碰觸、後續回收，或確認為單章一次性物件",
            ))
            if len(reqs) < 8:
                reqs.append(AIRequest(
                    request_id=f"FS-{term}-{fseq}",
                    check_code="N-FORESHADOW", checklist_code="寫稿規則", module="novel", priority="low",
                    location=f"Ch.{fseq}", span=f"物件／詞彙「{term}」初現於 Ch.{fseq}：{fanc}；最後出現於 Ch.{lseq}（全書 {max_seq} 章）。",
                    question=f"「{term}」是否屬於尚未回收的長線伏筆，還是已自然結案的單元道具？",
                    allowed_tools=["find_mentions"],
                ))
    return diags, reqs


# ---------------------------------------------------------------------------
# Round 4 (recall): cheap code candidates -> AI judgement -> code verification.
# Each rule below emits AIRequests (low-confidence semantic candidates) or
# high-confidence deterministic diagnostics (stray Markdown, declared-label checks).
# ---------------------------------------------------------------------------

_FUNC = set("的了是在有和與就都也們這那不沒很要會能把被對說道著過上下中來去到為以之而其所又再只才更最太真像一但可如已還我你妳他她")


def _grams(s: str) -> set:
    s = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1) if s[i] not in _FUNC and s[i + 1] not in _FUNC}


def _flat(ctx: "NovelContext") -> List[Tuple[int, int, str]]:
    return [(c["seq"], i, p) for c in ctx.chapters for i, p in enumerate(c.get("paragraphs", []), start=1)]


def _chap(ctx: "NovelContext", seq: int) -> Dict[str, Any]:
    for c in ctx.chapters:
        if c["seq"] == seq:
            return c
    return {}


def _window(paras: List[str], pi: int, before: int = 2, after: int = 2, width: int = 160) -> str:
    out = []
    for j in range(max(1, pi - before), min(len(paras), pi + after) + 1):
        mark = "▶" if j == pi else " "
        out.append(f"{mark}P{j}: {paras[j - 1][:width]}")
    return "\n".join(out)


def _mk_req(code: str, checklist: str, seq: int, pi: int, span: str, question: str,
            priority: str = "medium", tools: Optional[List[str]] = None, extra: Optional[Dict[str, Any]] = None) -> AIRequest:
    return AIRequest(
        request_id=f"{code}-Ch{seq}-P{pi}",
        check_code=code, checklist_code=checklist, module="novel", priority=priority,
        location=f"Ch.{seq} P.{pi}", span=span, question=question,
        tool_context=extra or {},
        allowed_tools=tools or ["find_mentions", "verify_quote"],
    )


@register_rule("novel", "N-R2-MD", "Markdown 殘留：單獨成段的 ---／***／___、行首 # 標題")
def check_r2_markdown(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            s = p.strip()
            if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s) or re.match(r"#{1,6}\s+\S", s):
                diags.append(Diagnostic(
                    code="N-R2-MD", checklist_code="R2", severity="warning", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=s[:24],
                    message=f"正文殘留 Markdown 語法「{s[:24]}」（分隔線或標題記號會直接顯示在頁面上）",
                    suggestion="改用作者慣用的場景分隔符（如「＊　＊　＊」）或刪除",
                ))
    return diags


@register_rule("novel", "N-FMT-PUNCT", "標點重複格式錯誤（如「。」，、「？」，、「！」，）")
def check_fmt_punct(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    # Match sentence-final punctuation immediately before closing quote, followed immediately by comma/enumeration comma/semicolon
    pat = re.compile(r"([。！？][」』])([，、；])")
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            for m in pat.finditer(p):
                ctx_s = p[max(0, m.start() - 8): min(len(p), m.end() + 8)]
                diags.append(Diagnostic(
                    code="N-FMT-PUNCT", checklist_code="FMT", severity="warning", source="rule", module="novel",
                    location=f"Ch.{seq} P.{pi}", quote_anchor=ctx_s,
                    message=f"引號後標點重複：「{m.group(0)}」（引號內已有句末標點，後方又接「{m.group(2)}」）",
                    suggestion="刪去引號後多餘的逗號／頓號，或改用符合中文標點規範的斷句方式",
                ))
    return diags


@register_rule("novel", "N-LOGIC-CHARCOUNT", "引文字數與文中宣稱字數核對（程式計算）")
def check_logic_charcount(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    # Pattern 1: 「X」... N個字 (same sentence)
    p_after = re.compile(r"[「『]([^」』]{1,20})[」』][^。！？\n]{0,14}?([一二兩三四五六七八九十\d]+)個字")
    # Pattern 2: 這/那/只有/寫下 N個字：X or 「X」
    p_before = re.compile(r"(?:這|那|只有|寫下|喊了|說了|念出)(?:這|那)?([一二兩三四五六七八九十\d]+)個字[：:「『]\s*([^」』。！？\n]{1,20})")
    # Pattern 3: bare reference "只有這N個字" / "這N個字" referring to a short quote in same or previous paragraph
    p_ref = re.compile(r"(?:只有這|就這|只有那|寫下那|寫下這|這|那)([一二兩三四五六七八九十\d]+)個字")
    q_pat = re.compile(r"[「『]([^」』]{1,18})[」』]")

    def _cn_char_len(s: str) -> int:
        return len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", s or ""))

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        for pi, p in enumerate(paras, start=1):
            seen_here = set()
            for m in p_after.finditer(p):
                qtxt, nraw = m.group(1), m.group(2)
                claimed = _cn_int(nraw)
                actual = _cn_char_len(qtxt)
                if claimed and actual and claimed != actual and (qtxt, claimed) not in seen_here:
                    seen_here.add((qtxt, claimed))
                    span = f"引文字數核對 Ch.{seq} P.{pi}：引文「{qtxt}」實際為 {actual} 個字，原文寫「{nraw}個字」。\n原文：{p[:220]}"
                    reqs.append(_mk_req(
                        "N-LOGIC-CHARCOUNT", "H5", seq, pi, span=span,
                        question=f"程式計算引文「{qtxt}」共有 {actual} 個字，但原文寫成「{nraw}個字」。請核對原文確認是否為字數計算錯誤（LOGIC，低嚴重度）。",
                        priority="high", extra={"quote": qtxt, "actual": actual, "claimed": claimed},
                    ))
            for m in p_before.finditer(p):
                nraw, qtxt = m.group(1), m.group(2).strip("」』，、 ")
                claimed = _cn_int(nraw)
                actual = _cn_char_len(qtxt)
                if claimed and actual and claimed != actual and (qtxt, claimed) not in seen_here:
                    seen_here.add((qtxt, claimed))
                    span = f"引文字數核對 Ch.{seq} P.{pi}：引文「{qtxt}」實際為 {actual} 個字，原文寫「{nraw}個字」。\n原文：{p[:220]}"
                    reqs.append(_mk_req(
                        "N-LOGIC-CHARCOUNT", "H5", seq, pi, span=span,
                        question=f"程式計算引文「{qtxt}」共有 {actual} 個字，但原文寫成「{nraw}個字」。請核對原文確認是否為字數計算錯誤（LOGIC，低嚴重度）。",
                        priority="high", extra={"quote": qtxt, "actual": actual, "claimed": claimed},
                    ))
            if not seen_here:
                rm = p_ref.search(p)
                if rm:
                    claimed = _cn_int(rm.group(1))
                    if claimed and 1 <= claimed <= 15:
                        # Look for short quote in same paragraph or immediately preceding paragraph
                        cand_quotes = q_pat.findall(p)
                        prev_p = paras[pi - 2] if pi >= 2 else ""
                        if not cand_quotes and prev_p:
                            cand_quotes = q_pat.findall(prev_p)
                        if len(cand_quotes) == 1:
                            qtxt = cand_quotes[0]
                            actual = _cn_char_len(qtxt)
                            if actual and actual != claimed:
                                span = (
                                    f"引文字數核對 Ch.{seq} P.{pi}：前鄰引文「{qtxt}」實際為 {actual} 個字，本段寫「{rm.group(0)}」。\n"
                                    + (f"前段 P.{pi-1}：{prev_p[:160]}\n" if prev_p and qtxt in prev_p else "")
                                    + f"本段 P.{pi}：{p[:200]}"
                                )
                                reqs.append(_mk_req(
                                    "N-LOGIC-CHARCOUNT", "H5", seq, pi, span=span,
                                    question=f"程式計算對應引文「{qtxt}」實際共有 {actual} 個字，但本段寫成「{rm.group(0)}」。請核對原文確認是否為字數計算錯誤（LOGIC，低嚴重度）。",
                                    priority="high", extra={"quote": qtxt, "actual": actual, "claimed": claimed},
                                ))
    return [], reqs


@register_rule("novel", "N-TIME-INTRA", "章內時間時段倒退與序數計數倒退預掃")
def check_time_intra(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    after_work_re = re.compile(r"下班以後|下班後|打烊後|打烊以後|收攤後|睡前|深夜|半夜")
    daytime_shift_re = re.compile(r"下午的客人|下午|午後|上午|早上|正在結帳|剛開門|早班|午班")
    day_advance_re = re.compile(r"隔天|隔日|翌日|次日|第二天|天亮|睡了一覺|一覺醒來|星期[一二三四五六日天]|禮拜[一二三四五六日天]")
    ord_re = re.compile(r"第([一二三四五六七八九十\d]+)(盞燈|盞|層|樓|頁|號|間|站)")

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        # 1. Work-shift / time-of-day regression within chapter without flashback or next-day cue
        late_hit: Optional[Tuple[int, str, str]] = None
        for pi, p in enumerate(paras, start=1):
            no_q = re.sub(r"「[^」]*」|『[^』]*』", "", p)
            if day_advance_re.search(no_q):
                late_hit = None
                continue
            if late_hit is None:
                m_late = after_work_re.search(no_q)
                if m_late and not _FLASHBACK_CUE.search(no_q):
                    late_hit = (pi, m_late.group(0), p)
            else:
                if _FLASHBACK_CUE.search(no_q):
                    continue
                m_early = daytime_shift_re.search(no_q)
                if m_early and pi - late_hit[0] <= 15:
                    span = (
                        f"章內時段疑倒退：Ch.{seq} P.{late_hit[0]} 已寫「{late_hit[1]}」，P.{pi} 未見換日或倒敘標示卻出現「{m_early.group(0)}」。\n"
                        f"前段 P.{late_hit[0]}：{late_hit[2][:180]}\n"
                        f"本段 P.{pi}：{p[:180]}"
                    )
                    reqs.append(_mk_req(
                        "N-TIME-INTRA", "H4", seq, pi, span=span,
                        question="前段已寫到下班後／深夜，本段在沒有換日或倒敘標示下又回到較早時段（如白天／下午班）。請核對原文是否為章內時間倒退（TIME）。",
                        priority="high", extra={"earlier_para": late_hit[0], "later_para": pi},
                    ))
                    late_hit = None

        # 2. Ordinal landmark/item counting regression within 5 paragraphs (e.g. 第十一盞燈 -> 第十盞)
        last_ord: Dict[str, Tuple[int, int, str]] = {}
        for pi, p in enumerate(paras, start=1):
            no_q = re.sub(r"「[^」]*」|『[^』]*』", "", p)
            if _FLASHBACK_CUE.search(no_q):
                continue
            for m in ord_re.finditer(no_q):
                val = _cn_int(m.group(1))
                unit = "盞" if m.group(2).startswith("盞") else m.group(2)
                if not val:
                    continue
                prev = last_ord.get(unit)
                if prev and pi > prev[0] and pi - prev[0] <= 4 and val < prev[1]:
                    span = (
                        f"章內序數疑倒退：Ch.{seq} P.{prev[0]} 已到「第{prev[1]}{unit}」，P.{pi} 又出現「第{val}{unit}」。\n"
                        f"前段 P.{prev[0]}：{prev[2][:160]}\n"
                        f"本段 P.{pi}：{p[:160]}"
                    )
                    reqs.append(_mk_req(
                        "N-TIME-INTRA", "H4", seq, pi, span=span,
                        question=f"前段已提到第 {prev[1]} {unit}，本段又從第 {val} {unit} 數起。請核對是否為合理回望／心裡重數，還是行進順序或計數倒退。",
                        priority="medium", extra={"earlier_para": prev[0], "prev_val": prev[1], "cur_val": val},
                    ))
                last_ord[unit] = (pi, val, p)
    return [], reqs


@register_rule("novel", "N-CONT-FIRSTTIME", "「第一次／從沒／頭一回」宣稱與前文比對")
def check_cont_firsttime(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    first_re = re.compile(r"(第一次|頭一回|從沒|從未|從來沒有|從來沒|不曾|從不曾|永遠(?:是|都是|只有|不會|沒有)|始終(?:是|只有|沒有)|沒有[^，。！？\n]{1,10}過(?:一天|一次|一下|半次|半點))([^，。！？\n]{0,28})")
    incidental_stop = {
        "三遍", "兩遍", "一遍", "幾遍", "一次", "兩次", "三次", "幾次", "一下", "一點", "一些",
        "樣子", "時候", "地方", "東西", "表情", "反應", "感覺", "語氣", "動作",
        "安靜", "發抖", "沉默", "微笑", "緊張", "害怕", "奇怪", "熟悉", "冰冷", "溫暖",
        "聲音", "目光", "眼神", "空氣", "呼吸", "心跳", "點頭", "搖頭", "轉身", "抬頭",
        "低頭", "開口", "說話", "看著", "望著", "聽著", "心裡", "心中", "微微", "輕輕",
    }
    micro_expr_re = re.compile(r"(皺起?眉頭?|皺眉|挑眉|眨眼|愣住|笑出聲|嘆氣|抿嘴|點頭|搖頭|發呆|失神)")
    idx = getattr(ctx, "_ledger_index", None)
    try:
        names, _items = _bible_names_and_items(ctx)
    except Exception:
        names = []
    # Also include known entity names from chapter state / ledger if available
    all_names = list(dict.fromkeys(
        list(names) + [n for st in getattr(ctx, "entity_state_timeline", {}).values() for n in st.keys()]
    ))

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        ch_reqs = 0
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            m = first_re.search(p)
            if not m:
                continue
            claim_phrase = m.group(0)
            claim_tail = m.group(2)
            # Keep person/entity anchors rather than stripping them out (round 11)
            entity_anchors = [n for n in all_names if len(n) >= 2 and n in p]
            # Also catch honorific/title person mentions like 海伯, 羅先生, 林伯, 老吳
            for pm in re.finditer(r"([\u4e00-\u9fff]{1,2}(?:伯|叔|姨|嬸|哥|姐|姊|妹|弟|爺|奶|公|婆|師父|師兄|師姐|客卿|醫師|老闆|阿伯|阿姨))", p):
                cand_p = pm.group(1)
                if cand_p not in entity_anchors and len(cand_p) >= 2:
                    entity_anchors.append(cand_p)
            content_terms = [
                t for t in _backref_content_terms(claim_phrase + " " + p, all_names)
                if t not in incidental_stop and t not in entity_anchors
            ]
            # For trivial micro-expressions (e.g. 第一次露出笑容), require exact expression root in earlier text
            micro_m = micro_expr_re.search(claim_tail)
            micro_root = micro_m.group(1)[:2] if micro_m else ""

            query_terms = entity_anchors[:4] + content_terms[:6]
            if not query_terms:
                continue

            hits = []
            def _eval_candidate(hch: int, hpi: int, ht: str) -> None:
                if entity_anchors:
                    ent_ov = [e for e in entity_anchors if e in ht]
                else:
                    ent_ov = []
                # Round 12: allow strong object/field content overlap even when character name isn't repeated in that line
                if entity_anchors and not ent_ov:
                    ct_pre = [t for t in content_terms if t in ht]
                    if len(ct_pre) < 2 and not any(k in p and k in ht for k in ("配送費", "巡邏簿", "保命簿", "紅紙", "名單", "斷口", "心率", "心跳", "停職", "停權")):
                        return
                if micro_root and micro_root not in ht:
                    return
                ct_ov = [t for t in content_terms if t in ht]
                # Require either entity + content/micro match, or >= 2 content terms when no entity anchor exists
                if entity_anchors:
                    score = len(ent_ov) * 3 + len(ct_ov) + (2 if micro_root and micro_root in ht else 0)
                    # Even if only entity matches, allow earliest/first-meeting scenes (e.g. Ch.1) when claim says 見到/見面/遇見
                    if not ct_ov and not micro_root and not re.search(r"見到|見面|遇見|認識|看到|看見|聽見|聽到", claim_tail):
                        return
                    ov = ent_ov + ct_ov
                else:
                    if len(ct_ov) < 2 and not (micro_root and micro_root in ht):
                        return
                    score = len(ct_ov)
                    ov = sorted(ct_ov)
                hits.append((score, int(hch), int(hpi), ht, ov))

            if idx is not None:
                try:
                    raw_hits = idx.retrieve_related(" ".join(query_terms[:8]), before_seq=seq, before_para=0, top_k=10)
                    for h in raw_hits:
                        hch = getattr(h, "chapter", getattr(h, "chapter_seq", 0))
                        if int(hch) >= int(seq) or not _same_work(ctx, hch, seq):
                            continue
                        ht = _strip_para_marker(getattr(h, "text", "") or "")
                        _eval_candidate(int(hch), getattr(h, "paragraph", getattr(h, "para_idx", 1)), ht)
                except Exception:
                    pass
            if not hits:
                # Fallback scan of earlier same-work chapters (preferring earliest chapter for first-meeting claims)
                for oc in ctx.chapters:
                    if oc["seq"] >= seq or not _same_work(ctx, oc["seq"], seq):
                        continue
                    for opi, op in enumerate(oc.get("paragraphs", []), start=1):
                        _eval_candidate(oc["seq"], opi, op)
            if not hits:
                continue
            # For 「第一次見到/遇見」, sort by score desc then earliest chapter asc; otherwise latest chapter desc
            is_first_meet = bool(re.search(r"見到|見面|遇見|認識", claim_tail))
            hits.sort(key=lambda x: (-x[0], x[1] if is_first_meet else -x[1]))
            top = hits[:2]
            ev_lines = [f"前文 Ch.{hch} P.{hpi}（錨點：{'、'.join(ov[:4])}）：{ht[:200]}" for _, hch, hpi, ht, ov in top]
            span = f"「{claim_phrase}」前文核對 Ch.{seq} P.{pi}：{p[:200]}\n" + "\n".join(ev_lines)
            reqs.append(_mk_req(
                "N-CONT-FIRSTTIME", "H4", seq, pi, span=span,
                question=f"本段出現絕對或首次宣稱「{claim_phrase}」。請拆開檢驗句中每一個斷言的主詞、對象、內容與時間範圍（不可只驗前半句而漏看後半句），逐字比對前文原文；若僅屬文學對比（非同一對象或同一期間）則排除，否則回報 CONT。",
                priority="medium", extra={"claim": claim_phrase, "anchors": entity_anchors[:4]},
            ))
            ch_reqs += 1
            if ch_reqs >= 3:
                break
    return [], reqs


@register_rule("novel", "N-CONT-SPEAKER", "轉述前文台詞時核對實際說話者與指代")
def check_cont_speaker(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    # Match reported speech referring to an earlier time/chapter: e.g. 想起星期二阿哲說... / 昨晚男孩說...
    rep_re = re.compile(
        r"(?:(?:想起|記得|想到)(?:星期[一二三四五六日天]|禮拜[一二三四五六日天]|昨天|昨晚|前天|那天)?|"
        r"星期[一二三四五六日天]|禮拜[一二三四五六日天]|昨天|昨晚|前天|那天)"
        r"(?:晚上|早上|上午|下午|傍晚|深夜)?"
        r"([\u4e00-\u9fff]{2,3})(?:曾|曾經|也|還|當時)?(?:說|講|提|問|回答|交代)(?:了|過|道|，|：|「)?([^。！？\n]{4,40})"
    )
    bad_speakers = {"自己", "對方", "大家", "有人", "沒有", "這個", "那個", "什麼", "他們", "我們", "你們", "時候", "然後", "可是", "但是", "已經"}
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        # Search previous 1..5 same-work chapters for dialogue matching the reported content
        recent_prev = [oc for oc in ctx.chapters if seq - 5 <= oc["seq"] < seq and _same_work(ctx, oc["seq"], seq)]
        if not recent_prev:
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            m = rep_re.search(p)
            if not m:
                continue
            sp, reported = m.group(1), m.group(2)
            if sp in bad_speakers or sp[0] in "的了是在有和與把被讓給對就也都還又再才只這那我你他她":
                continue
            rep_grams = _grams(reported)
            if len(rep_grams) < 2:
                continue
            matched_prev = []
            for oc in recent_prev:
                for opi, op in enumerate(oc.get("paragraphs", []), start=1):
                    if "「" not in op and "說" not in op:
                        continue
                    ov = rep_grams & _grams(op)
                    if len(ov) >= 2:
                        matched_prev.append((len(ov), oc["seq"], opi, op, sorted(ov)))
            if not matched_prev:
                continue
            matched_prev.sort(key=lambda x: (-x[0], -x[1]))
            ev_lines = [f"前文 Ch.{s2} P.{p2}：{t2[:200]}" for _, s2, p2, t2, _ in matched_prev[:3]]
            span = (
                f"轉述說話者核對 Ch.{seq} P.{pi}：本段寫「{sp}」說「{reported[:60]}」。\n"
                f"原文：{p[:200]}\n"
                + "\n".join(ev_lines)
            )
            reqs.append(_mk_req(
                "N-CONT-SPEAKER", "H4", seq, pi, span=span,
                question=f"本段轉述「{sp}」先前說過的話。請比對前文原始對話，同時核對兩件事：(1) 這句話究竟是不是「{sp}」說的（而非別人說的）？(2) 轉述句中的代名詞（如「他自己」）會不會指錯人造成歧義？",
                priority="medium", extra={"speaker": sp, "reported": reported[:60]},
            ))
    return [], reqs


@register_rule("novel", "N-LOGIC-ITEMFLOW", "章內物品借用／帶走與歸還／交還清單核對")
def check_logic_itemflow(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    take_re = re.compile(r"(?:借走|拿走|帶走|只拿了|只帶了|只借了)")
    ret_re = re.compile(r"(?:拿回|交還|還給|歸還|退還)[^。！？\n]{0,20}(?:其他|剩餘|剩下|全部|背心|簽到簿|東西|物件|紙箱)")
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        take_hits = [(pi, p) for pi, p in enumerate(paras, start=1) if take_re.search(p)]
        if not take_hits:
            continue
        for pi, p in enumerate(paras, start=1):
            if not ret_re.search(p):
                continue
            earlier = [t for t in take_hits if t[0] < pi]
            if not earlier:
                continue
            tpi, tp = earlier[-1]
            span = (
                f"章內物品借還核對 Ch.{seq}：P.{tpi} 寫到借走／帶走物品，P.{pi} 寫到歸還／拿回。\n"
                f"前段 P.{tpi}：{tp[:200]}\n"
                f"後段 P.{pi}：{p[:200]}"
            )
            reqs.append(_mk_req(
                "N-LOGIC-ITEMFLOW", "H4", seq, pi, span=span,
                question="請比對前段借走／帶走的物品與後段歸還／交還的物品是否一致；若後段把前段未帶走的東西當作在主角手上交還，請回報為 LOGIC 問題，不可腦補期間移動。",
                priority="medium", extra={"take_para": tpi, "return_para": pi},
            ))
    return [], reqs


@register_rule("novel", "N-LOGIC-DURATION", "章內兩處鐘點時間差與路程／動作耗時合理性核對")
def check_logic_duration(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    # Match explicit hour + minute clock expressions (e.g. 十點五十五分, 10點58分, 8:30)
    hm_re = re.compile(r"([0-9一二兩三四五六七八九十]{1,2})[點時]([0-9一二三四五六七八九十]{1,3})分")
    travel_re = re.compile(r"出發|走到|經過|走過|走了|路程|拐杖|坐下|好一會兒|聊了|騎車|開車|抵達|來到|步|公尺|公里|第[二三四五六七八九十\d]+盞")

    def _to_min(h_s: str, m_s: str) -> Optional[int]:
        h = _cn_int(h_s)
        m = _cn_int(m_s)
        if h is None or m is None or not (0 <= h <= 24 and 0 <= m < 60):
            return None
        return h * 60 + m

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        clocks: List[Tuple[int, int, str]] = []
        for pi, p in enumerate(paras, start=1):
            no_q = re.sub(r"「[^」]*」|『[^』]*』", "", p)
            if _FLASHBACK_CUE.search(no_q):
                continue
            for m in hm_re.finditer(no_q):
                mins = _to_min(m.group(1), m.group(2))
                if mins is not None:
                    clocks.append((pi, mins, m.group(0)))
        for idx_c in range(len(clocks) - 1):
            p1, m1, s1 = clocks[idx_c]
            p2, m2, s2 = clocks[idx_c + 1]
            if p2 <= p1:
                continue
            diff = m2 - m1
            if 1 <= diff <= 12:
                between = "\n".join(paras[p1 - 1: p2])
                if len(travel_re.findall(between)) >= 2:
                    span = (
                        f"章內耗時與路程核對 Ch.{seq}：P.{p1}「{s1}」→ P.{p2}「{s2}」（僅經過 {diff} 分鐘）。\n"
                        f"起點 P.{p1}：{paras[p1 - 1][:160]}\n"
                        f"終點 P.{p2}：{paras[p2 - 1][:160]}"
                    )
                    reqs.append(_mk_req(
                        "N-LOGIC-DURATION", "H4", seq, p2, span=span,
                        question=f"P.{p1}（{s1}）到 P.{p2}（{s2}）只經過 {diff} 分鐘，中間卻包含行走、經過多個地點或停下休息交談。請核對路程距離與動作耗時是否合理（LOGIC）。",
                        priority="medium", extra={"start_para": p1, "end_para": p2, "diff_min": diff},
                    ))
    return [], reqs



@register_rule("novel", "N-CONT-REALIZATION", "「現在才懂／終於知道／才明白／原來」認知重演與前文核對")
def check_cont_realization(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    real_re = re.compile(
        r"(?:現在才懂|現在才明白|現在才知道|這才懂|這才明白|這才知道|終於懂|終於明白|終於知道|才明白|才懂|"
        r"一直以為|還以為|早就知道|早該知道|"
        r"原來如此|原來(?:這|那|他|她|它|牠)?[^，。！？\n]{1,14}(?:是|在|就是|是指|早就|一直))"
    )
    past_revised_re = re.compile(
        r"(?:以前|原本|本來|起初|一開始)[^。！？\n]{0,12}(?:一直以為|還以為)[^。！？\n]{2,40}(?:後來|才|結果|其實|沒想到)"
    )
    prev_cog_re = re.compile(
        r"明白|懂|知道|意識到|聯想|連在一起|看懂|想通|原來|恍然|發現|得知|親口|回答|"
        r"後來發現|早就可以|可以走了|在等人|不是他|不是她|其實"
    )
    quote_re = re.compile(r"「([^」\n]{2,16})」")
    try:
        names, _items = _bible_names_and_items(ctx)
    except Exception:
        names = []
    led = getattr(ctx, "_ledger", None)
    cog_events = list(getattr(led, "cognition_events", []) or []) if led is not None else []

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        ch_reqs = 0
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            m = real_re.search(p)
            if not m:
                continue
            claim = m.group(0)
            # Skip sentences that already explicitly frame the belief as a past belief later revised in the same sentence
            if claim in ("一直以為", "還以為") and past_revised_re.search(p):
                continue
            quoted = quote_re.findall(p)
            terms = [t for t in _backref_content_terms(p, names) if t not in {"原來", "現在", "終於", "明白", "知道", "一直", "以為", "事情", "東西"}]
            anchors = list(dict.fromkeys(quoted + terms))[:8]
            if not anchors:
                continue
            hits = []
            # 1) Query cognition_events timeline from ledger first (prefers revised/learned events)
            for ce in cog_events:
                cch = int(ce.get("chapter", 999999) or 999999)
                if cch >= seq or not _same_work(ctx, cch, seq):
                    continue
                cq = str(ce.get("quote", "") or "")
                q_ov = [q for q in quoted if q in cq]
                t_ov = [t for t in terms if t in cq]
                if q_ov or len(t_ov) >= 2 or (ce.get("kind") == "revised" and len(t_ov) >= 1):
                    bonus = 5 if ce.get("kind") == "revised" else (3 if ce.get("kind") == "learned" else 1)
                    score = len(q_ov) * 4 + len(t_ov) * 2 + bonus
                    hits.append((score, cch, int(ce.get("paragraph", 0) or 0), cq, q_ov + t_ov, ce.get("kind", "")))
            # 2) Also scan earlier chapters for direct cognition/revelation paragraphs
            for oc in ctx.chapters:
                if oc["seq"] >= seq or not _same_work(ctx, oc["seq"], seq):
                    continue
                for opi, op in enumerate(oc.get("paragraphs", []), start=1):
                    q_ov = [q for q in quoted if q in op]
                    t_ov = [t for t in terms if t in op]
                    has_cog = bool(prev_cog_re.search(op))
                    if q_ov and (has_cog or len(t_ov) >= 1):
                        score = len(q_ov) * 4 + len(t_ov) + (2 if has_cog else 0)
                        hits.append((score, oc["seq"], opi, op, q_ov + t_ov, "prev"))
                    elif has_cog and len(t_ov) >= 2:
                        score = len(t_ov) * 2 + 2
                        hits.append((score, oc["seq"], opi, op, t_ov, "prev"))
            if not hits:
                continue
            # Deduplicate by (chapter, paragraph), keep best score AND most recent cognition-change paragraph
            dedup: Dict[Tuple[int, int], Tuple[int, int, int, str, List[str], str]] = {}
            for h in hits:
                k = (h[1], h[2])
                if k not in dedup or h[0] > dedup[k][0]:
                    dedup[k] = h
            uniq = list(dedup.values())
            by_score = sorted(uniq, key=lambda x: (-x[0], -x[1]))
            by_recent = sorted([x for x in uniq if x[0] >= max(4, by_score[0][0] - 3)], key=lambda x: (-x[1], -x[0]))
            top = []
            for cand in (by_recent[:1] + by_score[:2]):
                if (cand[1], cand[2]) not in {(t[1], t[2]) for t in top}:
                    top.append(cand)
                if len(top) >= 2:
                    break
            ev_lines = [f"前文認知變化 Ch.{hch} P.{hpi}（共同詞：{'、'.join(ov[:4])}）：{ht[:200]}" for _, hch, hpi, ht, ov, _ in top]
            span = f"認知宣稱前文核對 Ch.{seq} P.{pi}：「{claim}」\n原文：{p[:200]}\n" + "\n".join(ev_lines)
            reqs.append(_mk_req(
                "N-CONT-REALIZATION", "H4", seq, pi, span=span,
                question=f"本段出現認知宣稱「{claim}」，請比對前文角色認知變化紀錄，確認角色是否早已得知或早已修正該認知（CONT／LOGIC）。",
                priority="medium", extra={"claim": claim},
            ))
            ch_reqs += 1
            if ch_reqs >= 4:
                break
    return [], reqs


@register_rule("novel", "N-CONT-UNWITNESSED", "「想起／記得」回想未目擊或未獲告知事件核對")
def check_cont_unwitnessed(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    recall_re = re.compile(r"(想起|記得|回想起|腦海裡浮現|腦中閃過)([^。！？\n]{4,40})")
    absence_re = re.compile(
        r"沒有看見|沒看見|沒看到|沒聽見|沒聽到|不在場|已經離開|離開之後|轉向下游|沿著[^，。]{0,6}離開|"
        r"沒跟任何人說|沒有跟任何人說|沒告訴|沒有告訴|誰也沒告訴|從沒提過|獨自"
    )
    try:
        names, _items = _bible_names_and_items(ctx)
    except Exception:
        names = []

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        ch_reqs = 0
        for pi, p in enumerate(paras, start=1):
            m = recall_re.search(p)
            if not m:
                continue
            recalled = m.group(0)
            # Check same paragraph or adjacent paragraph for explicit absence/non-disclosure cues
            local_ctx = p + (" " + paras[pi] if pi < len(paras) else "")
            if absence_re.search(local_ctx):
                span = f"未目擊回憶核對 Ch.{seq} P.{pi}：本段寫「{recalled[:50]}」，鄰近原文同時出現未目擊／未告知線索。\n原文：{local_ctx[:260]}"
                reqs.append(_mk_req(
                    "N-CONT-UNWITNESSED", "H4", seq, pi, span=span,
                    question="本段角色「想起／記得」某事件，但上下文顯示該角色當時可能不在場、沒看見或沒被告知。請核對該角色是否真能知道此事（CONT）。",
                    priority="medium", extra={"recalled": recalled[:50]},
                ))
                ch_reqs += 1
                if ch_reqs >= 3:
                    break
                continue
            # Otherwise search earlier chapters for matching event with an absence/departure cue
            terms = [t for t in _backref_content_terms(m.group(2), names) if len(t) >= 2]
            if len(terms) < 2:
                continue
            hits = []
            for oc in ctx.chapters:
                if oc["seq"] >= seq or not _same_work(ctx, oc["seq"], seq):
                    continue
                oparas = oc.get("paragraphs", [])
                for opi, op in enumerate(oparas, start=1):
                    ov = [t for t in terms if t in op]
                    if len(ov) >= 2:
                        window = " ".join(oparas[max(0, opi - 2): min(len(oparas), opi + 1)])
                        if absence_re.search(window):
                            hits.append((len(ov), oc["seq"], opi, window, ov))
            if not hits:
                continue
            hits.sort(key=lambda x: (-x[0], -x[1]))
            _, hch, hpi, win, ov = hits[0]
            span = (
                f"未目擊回憶前文核對 Ch.{seq} P.{pi}：本段寫「{recalled[:50]}」。\n"
                f"原文：{p[:180]}\n"
                f"前文 Ch.{hch} P.{hpi}（共同詞：{'、'.join(ov[:4])}）：{win[:220]}"
            )
            reqs.append(_mk_req(
                "N-CONT-UNWITNESSED", "H4", seq, pi, span=span,
                question="本段角色回憶前文事件，但前文該場景出現離開／未看見／未告知等線索。請核對該角色當時是否在場或曾被告知（CONT）。",
                priority="medium", extra={"recalled": recalled[:50], "earlier_ch": hch},
            ))
            ch_reqs += 1
            if ch_reqs >= 3:
                break
    return [], reqs


@register_rule("novel", "N-CONT-QUOTE", "引用前文系統訊息或先前話語逐字核對")
def check_cont_quote(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    ref_cue_re = re.compile(r"原話|那句話|那句|寫著|寫的|說過|說的|當時說|之前說|上次說|紙條上|紅紙上|告示上|面板顯示|系統提示|上面寫|記得[^，。！？]{0,8}(?:說|寫)|想起[^，。！？]{0,8}(?:說|寫)")
    sys_q_re = re.compile(r"【([^】\n]{4,60})】")
    speech_q_re = re.compile(r"「([^」\n]{4,40})」")

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        prev_chapters = [oc for oc in ctx.chapters if oc["seq"] < seq and _same_work(ctx, oc["seq"], seq)]
        if not prev_chapters:
            continue
        ch_reqs = 0
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            if not ref_cue_re.search(p):
                continue
            quotes = [("sys", q) for q in sys_q_re.findall(p)] + [("speech", q) for q in speech_q_re.findall(p)]
            if not quotes:
                continue
            for qkind, qtext in quotes:
                # Check verbatim match in earlier same-work chapters
                verbatim_found = any(
                    qtext in op
                    for oc in prev_chapters
                    for op in oc.get("paragraphs", [])
                )
                if verbatim_found:
                    continue
                q_grams = _grams(qtext)
                is_sys_ref = (qkind == "sys") or bool(re.search(r"系統|提示|面板|訊息|介面", p))
                # Find closest earlier 【...】 or 「...」 sharing context/grams
                best = []
                p_grams = _grams(p)
                for oc in prev_chapters:
                    for opi, op in enumerate(oc.get("paragraphs", []), start=1):
                        if is_sys_ref and "【" not in op and "系統" not in op:
                            continue
                        if not is_sys_ref and "「" not in op and "【" not in op:
                            continue
                        ov_q = q_grams & _grams(op)
                        ov_p = p_grams & _grams(op)
                        score = len(ov_q) * 3 + len(ov_p)
                        if (is_sys_ref and ("【" in op) and score >= 2) or (len(ov_q) >= 2):
                            best.append((score, oc["seq"], opi, op))
                if not best and not (is_sys_ref and re.search(r"當時|那時候|寫著|原話|那句|第[一二三四五六七八九十\d]+章", p)):
                    continue
                best.sort(key=lambda x: (-x[0], x[1]))
                ev_lines = [f"前文 Ch.{s2} P.{p2}：{t2[:180]}" for _, s2, p2, t2 in best[:2]]
                if not ev_lines:
                    ev_lines = ["前文第 1 至前章搜尋皆未見完全相同的字句。"]
                span = (
                    f"前文引語核對 Ch.{seq} P.{pi}：本段引用「{qtext[:50]}」，前文查無完全相同的原文。\n"
                    f"原文：{p[:200]}\n" + "\n".join(ev_lines)
                )
                reqs.append(_mk_req(
                    "N-CONT-QUOTE", "H4", seq, pi, span=span,
                    question=f"本段引用先前系統訊息或話語「{qtext[:40]}」，但前文未查到完全相同的原文。請逐字比對前文原句，確認是否引錯字句（CONT）。",
                    priority="medium", extra={"quote": qtext[:50], "kind": qkind},
                ))
                ch_reqs += 1
                break
            if ch_reqs >= 3:
                break
    return [], reqs


@register_rule("novel", "N-LOGIC-REPEAT-QUOTE", "同章重複台詞核對（宣稱重複剛才那句話，但實際台詞與前文不同）")
def check_logic_repeat_quote(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    claim_re = re.compile(
        r"(?:把剛才(?:那句話|的話|說的)|把那句話|剛才那句話|同一句話|同樣的話)[^。！？\n]{0,10}(?:又說了|再說了|重複|重說|說了一遍|說了一次|念了一遍|念了一次)"
        r"|(?:重複|又說了|再說了|重說)(?:了)?(?:一次|一遍)?(?:剛才那句話|剛才那句|同一句話|同一句|那句話)"
    )
    q_re = re.compile(r"[「『]([^」』\n]{2,120})[」』]")

    def _norm_q(s: str) -> str:
        return re.sub(r"[，。！？、；：…—\s「」『』]", "", s or "")

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        for pi, p in enumerate(paras, start=1):
            m = claim_re.search(p)
            if not m:
                continue
            # Actual repeated quote: in same paragraph after claim, or in immediately following paragraph
            after_q = q_re.findall(p[m.end():])
            q_para = pi
            if not after_q and pi < len(paras):
                next_q = q_re.findall(paras[pi])
                if next_q:
                    after_q = next_q
                    q_para = pi + 1
            if not after_q:
                continue
            actual_q = after_q[0]
            actual_norm = _norm_q(actual_q)
            if len(actual_norm) < 3:
                continue
            # Collect earlier dialogues in the same chapter (within 15 paragraphs)
            earlier_quotes: List[Tuple[int, str, str]] = []
            for j in range(max(0, pi - 16), pi - 1):
                for eq in q_re.findall(paras[j]):
                    en = _norm_q(eq)
                    if len(en) >= 2:
                        earlier_quotes.append((j + 1, eq, en))
            if not earlier_quotes:
                continue
            # Check if actual_norm is identical to (or a near-exact substring of) any recent earlier quote
            exact_match = False
            for _, _, en in earlier_quotes[-5:]:
                if actual_norm == en:
                    exact_match = True
                    break
                if actual_norm in en and len(actual_norm) >= int(len(en) * 0.7):
                    exact_match = True
                    break
            if exact_match:
                continue
            ev_lines = [f"前文同章 P.{ep}：「{eq}」" for ep, eq, _ in earlier_quotes[-3:]]
            span = (
                f"同章重複台詞核對 Ch.{seq} P.{pi}（實際台詞在 P.{q_para}）：\n"
                f"宣稱句：{p[:180]}\n"
                f"實際說出的台詞：「{actual_q}」\n"
                + "\n".join(ev_lines)
            )
            reqs.append(_mk_req(
                "N-LOGIC-REPEAT-QUOTE", "H4", seq, pi, span=span,
                question=(
                    f"本段宣稱角色重複了剛才那句話（「{m.group(0)}」），但實際寫出的台詞「{actual_q[:40]}」"
                    "與同章前文台詞不完全相同或新增了內容。請比對兩句台詞，確認是否構成邏輯矛盾（LOGIC）。"
                ),
                priority="medium",
                extra={"claim": m.group(0), "actual_quote": actual_q, "quote_para": q_para},
            ))
    return [], reqs


@register_rule("novel", "N-LOGIC-NUM", "同章數值一致性核對（距離、尺寸、數量、時間長度）")
def check_logic_num(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    # Match numeric ranges like 三、四公尺 / 3到4公尺 / 一公尺多 / 十公尺
    num_pat = r"([0-9]+(?:\.[0-9]+)?|[一二兩三四五六七八九十百千]+)"
    unit_cats = [
        ("distance", re.compile(rf"{num_pat}(?:[、到至\-~～]{num_pat})?\s*(公尺|米|公分|厘米|公里|丈|尺|寸|步)(多|左右|以上|以下|不到)?")),
        ("size", re.compile(rf"{num_pat}(?:[、到至\-~～]{num_pat})?\s*(坪|平方公尺|公斤|公克|斤|噸|層樓)(多|左右|以上|以下)?")),
        ("duration", re.compile(rf"{num_pat}(?:[、到至\-~～]{num_pat})?\s*(分鐘|小時|鐘頭|秒鐘)(多|左右|以上|以下)?")),
    ]
    unit_scale = {
        "公尺": 1.0, "米": 1.0, "公分": 0.01, "厘米": 0.01, "公里": 1000.0, "丈": 3.33, "尺": 0.33, "寸": 0.033, "步": 0.75,
        "坪": 1.0, "平方公尺": 0.3025, "公斤": 1.0, "斤": 0.6, "公克": 0.001, "噸": 1000.0, "層樓": 1.0,
        "分鐘": 60.0, "小時": 3600.0, "鐘頭": 3600.0, "秒鐘": 1.0,
    }
    def _to_float(s: str) -> Optional[float]:
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            v = _cn_int(s)
            return float(v) if v is not None else None

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        mentions: Dict[str, List[Tuple[int, float, float, str, set, str]]] = {}
        for pi, p in enumerate(paras, start=1):
            p_grams = _grams(p)
            for cat, rx in unit_cats:
                for m in rx.finditer(p):
                    # Skip idiomatic body-movement steps (退後一步 / 往前兩步 / 跨出一步) which are not spatial measurements
                    if m.group(3) == "步" and re.search(r"(?:退|進|走|跨|邁|移|停|讓|慢|快|搶|踏|後退|上前|往前|退後|挪)[^，。！？\n]{0,2}$", p[max(0, m.start() - 4):m.start()]):
                        continue
                    v1 = _to_float(m.group(1))
                    if v1 is None or v1 <= 0:
                        continue
                    v2 = _to_float(m.group(2)) if m.group(2) else v1
                    if v2 is None:
                        v2 = v1
                    unit = m.group(3)
                    mod = m.group(4) or ""
                    sc = unit_scale.get(unit, 1.0)
                    lo = min(v1, v2) * sc
                    hi = max(v1, v2) * sc
                    if mod == "多":
                        hi = hi * 1.45
                    elif mod == "左右":
                        lo, hi = lo * 0.8, hi * 1.2
                    mentions.setdefault(cat, []).append((pi, lo, hi, m.group(0), p_grams, p))

        ch_reqs = 0
        for cat, items in mentions.items():
            if len(items) < 2:
                continue
            seen_pairs = set()
            for i in range(len(items)):
                p1, lo1, hi1, txt1, g1, para1 = items[i]
                for j in range(i + 1, len(items)):
                    p2, lo2, hi2, txt2, g2, para2 = items[j]
                    if p1 == p2 or (p1, p2) in seen_pairs:
                        continue
                    # Disjoint ranges with meaningful divergence (>= 1.5x gap)
                    if hi1 < lo2:
                        ratio = lo2 / max(hi1, 1e-6)
                    elif hi2 < lo1:
                        ratio = lo1 / max(hi2, 1e-6)
                    else:
                        continue
                    if ratio < 1.5:
                        continue
                    shared = {g for g in (g1 & g2) if not any(c in "的了是在有和與把被讓給對就也都還又再才這那我你他她個些大約概左右多近超過不到上下一二兩三四五六七八九十百千0123456789公尺米分里丈寸步坪斤噸分鐘小時秒" for c in g)}
                    if len(_distinct_shared_units(shared)) < 2:
                        continue
                    seen_pairs.add((p1, p2))
                    span = (
                        f"同章數值一致性核對 Ch.{seq}（{cat}）：P.{p1} 寫「{txt1}」，P.{p2} 寫「{txt2}」（共同場景詞：{'、'.join(sorted(shared)[:4])}）。\n"
                        f"前段 P.{p1}：{para1[:170]}\n"
                        f"後段 P.{p2}：{para2[:170]}"
                    )
                    reqs.append(_mk_req(
                        "N-LOGIC-NUM", "H4", seq, p2, span=span,
                        question=f"同一章內 P.{p1}（「{txt1}」）與 P.{p2}（「{txt2}」）出現差異較大的同類數值且共享場景詞。請核對兩處是否描述同一對象的距離／尺寸／時間並構成前後矛盾（LOGIC）。",
                        priority="medium", extra={"cat": cat, "p1": p1, "p2": p2, "v1": txt1, "v2": txt2},
                    ))
                    ch_reqs += 1
                    if ch_reqs >= 3:
                        break
                if ch_reqs >= 3:
                    break
            if ch_reqs >= 3:
                break
    return [], reqs


@register_rule("novel", "N-CONT-HOLDING", "「身上那件／手上的／口袋裡的」當下持有或穿著狀態與同章取得時間比對")
def check_cont_holding(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    present_re = re.compile(
        r"(?:身上那(?:件|條|套|雙|副|個|把)?|身上的|穿著那(?:件|套|雙)?|手上的|手裡那(?:把|支|個|件|張|本|條|袋)?|手裡的|口袋裡的|兜裡的|背上的|腰間的|腳上的)"
        r"([\u4e00-\u9fff]{1,8}?(?:背心|外套|大衣|風衣|夾克|制服|衣服|袍|裙|鞋|帽|圍巾|手套|眼鏡|手機|鑰匙|手電筒|刀|劍|槍|袋|包|箱|書|簿|本|紙|信|燈|傘|錶|戒指|項鍊|護身符|證件|名牌))"
    )
    acquire_re = re.compile(r"穿上|套上|披上|換上|戴上|拿起|拿出|掏出|拿到|取來|取出|領了|借了|拎起|背上")
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        ch_reqs = 0
        for pi, p in enumerate(paras, start=1):
            m = present_re.search(p)
            if not m:
                continue
            phrase = m.group(0)
            item = m.group(1)
            item_core = item[-2:] if len(item) >= 2 else item
            # Check later paragraphs in the same chapter where the item is put on / picked up
            later_hits = []
            for pi2 in range(pi + 1, len(paras) + 1):
                p2 = paras[pi2 - 1]
                if item_core in p2 and acquire_re.search(p2):
                    later_hits.append((pi2, p2))
            if not later_hits:
                continue
            pi2, p2 = later_hits[0]
            span = (
                f"當下穿著／持有狀態核對 Ch.{seq}：P.{pi} 出現「{phrase}」，但直到較晚的 P.{pi2} 才寫到穿上／拿出「{item_core}」。\n"
                f"前段 P.{pi}：{p[:180]}\n"
                f"後段 P.{pi2}：{p2[:180]}"
            )
            reqs.append(_mk_req(
                "N-CONT-HOLDING", "H4", seq, pi, span=span,
                question=f"P.{pi} 的「{phrase}」已蘊含角色當時正穿著或持有「{item}」，但 P.{pi2} 才寫穿上／拿起該物品。請核對 P.{pi} 時刻該狀態是否為真；若尚未穿上或拿到，應回報為 CONT 問題，不可因句子沒另寫「當時正穿著」而排除。",
                priority="medium", extra={"phrase": phrase, "item": item, "later_para": pi2},
            ))
            ch_reqs += 1
            if ch_reqs >= 3:
                break
    return [], reqs


@register_rule("novel", "N-LOGIC-TWOEND", "兩端物件（釣線／繩索／纜線）斷裂與接回位置核對")
def check_logic_twoend(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    obj_re = re.compile(r"(?:釣線|鯨筋線|魚線|絲線|細線|繩索|繩子|纜繩|鐵鍊|鍊子|鎖鏈|鋼索|電線|牽引繩|線|繩|纜)")
    break_re = re.compile(r"斷了|磨斷|扯斷|咬斷|割斷|剪斷|崩斷|截斷|斷開|斷成兩截|斷掉|一擦，斷")
    rejoin_re = re.compile(r"兩頭|兩端|接起來|接回|打結|綁在一起|並在一起|繫在一起|重接|接上|兩條線並")
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        breaks = [(pi, p) for pi, p in enumerate(paras, start=1) if obj_re.search(p) and break_re.search(p)]
        if not breaks:
            continue
        ch_reqs = 0
        for pi, p in enumerate(paras, start=1):
            if not rejoin_re.search(p):
                continue
            near_breaks = [b for b in breaks if 0 < pi - b[0] <= 15]
            if not near_breaks:
                continue
            bpi, bp = near_breaks[-1]
            span = (
                f"兩端物件斷裂與接回核對 Ch.{seq}：P.{bpi} 寫線／繩斷裂，P.{pi} 寫抓住兩頭或接回。\n"
                f"斷裂處 P.{bpi}：{bp[:180]}\n"
                f"接回處 P.{pi}：{p[:180]}"
            )
            reqs.append(_mk_req(
                "N-LOGIC-TWOEND", "H4", seq, pi, span=span,
                question="線／繩等具兩端的物件在 P.%d 斷裂後，P.%d 卻直接抓住兩頭或重新接回。請逐段核對兩端（尤其是遠端那一頭）在斷裂後如何回到角色手上；若未交代遠端回收方式，請回報 LOGIC 問題。" % (bpi, pi),
                priority="medium", extra={"break_para": bpi, "rejoin_para": pi},
            ))
            ch_reqs += 1
            if ch_reqs >= 2:
                break
    return [], reqs


@register_rule("novel", "N-TIME-ELAPSED", "計時起訖之間的動作量與宣告耗時合理性核對")
def check_time_elapsed(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    start_re = re.compile(r"記時間|開始計時|計時開始|按下計時|掐錶|讀秒|看錶計時|幫我計時")
    report_re = re.compile(r"(?:報時間|報數|報了|過了|過去了|才過了|只有|花了|已經|「)[^。！？\n]{0,8}?([0-9一二兩三四五六七八九十半]+)\s*(秒鐘?|分鐘)")
    sub_dur_re = re.compile(r"([0-9一二兩三四五六七八九十]+)\s*(秒鐘?|分鐘)")

    def _to_sec(num_s: str, unit_s: str) -> Optional[float]:
        if num_s == "半":
            v = 0.5
        else:
            iv = _cn_int(num_s)
            if iv is None:
                return None
            v = float(iv)
        return v * 60.0 if unit_s.startswith("分") else v

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        starts = [pi for pi, p in enumerate(paras, start=1) if start_re.search(p)]
        if not starts:
            continue
        ch_reqs = 0
        for spi in starts:
            for rpi in range(spi + 3, min(len(paras), spi + 45) + 1):
                rp = paras[rpi - 1]
                m = report_re.search(rp)
                if not m:
                    continue
                sec = _to_sec(m.group(1), m.group(2))
                if sec is None or sec <= 0:
                    continue
                between_paras = paras[spi: rpi - 1]
                n_between = len(between_paras)
                total_chars = sum(len(x) for x in between_paras)
                # Also check if any intermediate paragraph already mentions a sub-duration >= 50% of total claimed
                sub_sec_max = 0.0
                for bp in between_paras:
                    for sm in sub_dur_re.finditer(bp):
                        sv = _to_sec(sm.group(1), sm.group(2))
                        if sv is not None and sv > sub_sec_max:
                            sub_sec_max = sv
                too_packed = (
                    (sec <= 30 and (n_between >= 6 or total_chars >= 350 or sub_sec_max >= sec * 0.5))
                    or (30 < sec <= 120 and (n_between >= 20 or total_chars >= 1200 or sub_sec_max >= sec * 0.8))
                )
                if too_packed:
                    span = (
                        f"計時動作耗時核對 Ch.{seq}：P.{spi} 開始記時間，歷經 {n_between} 段（約 {total_chars} 字）動作後，P.{rpi} 報出「{m.group(1)}{m.group(2)}」。\n"
                        f"起點 P.{spi}：{paras[spi - 1][:160]}\n"
                        f"報時 P.{rpi}：{rp[:160]}"
                    )
                    reqs.append(_mk_req(
                        "N-TIME-ELAPSED", "H4", seq, rpi, span=span,
                        question=f"P.{spi} 開始計時至 P.{rpi} 報出「{m.group(1)}{m.group(2)}」，中間隔了 {n_between} 段（約 {total_chars} 字）連貫動作。請核對中間動作量與子動作耗時是否遠超宣告時間（TIME）。",
                        priority="medium", extra={"start_para": spi, "report_para": rpi, "reported_sec": sec, "between_paras": n_between},
                    ))
                    ch_reqs += 1
                    break
            if ch_reqs >= 2:
                break
    return [], reqs


_BLOOD_EXCLUDE = re.compile(r"血條|血量|血絲|加血|補血|回血|扣血|血氧|血液|血紅|腦出血|高血|冷血|心血|血脈|熱血|血壓|抽血|供血|血色|吸血")
_BLOOD_FIG = re.compile(r"像|如同|彷彿|似的|一樣")


@register_rule("novel", "N-H6-LABEL", "章節標示「無血腥」但正文出現血液描寫")
def check_h6_label(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        warnings = (c.get("warnings") or "")
        if "無血腥" not in warnings:
            continue
        hits = []
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            for mm in re.finditer("血", p):
                s = p[max(0, mm.start() - 4): mm.end() + 4]
                if _BLOOD_EXCLUDE.search(s):
                    continue
                hits.append((pi, p[max(0, mm.start() - 22): mm.end() + 16]))
                break
        if not hits:
            continue
        pi0 = hits[0][0]
        listing = "；".join(f"P{pi}「{sn}」" for pi, sn in hits[:4])
        reqs.append(_mk_req(
            "N-H6-LABEL", "H6", seq, pi0,
            span=f"本章分級「{c.get('rating') or '未標'}」、內容提醒「{warnings}」。含「血」字的段落：{listing}",
            question="本章標示「無血腥」。列出的「血」是否為實際的出血／血跡描寫（而非遊戲數值、比喻、醫學名詞或臉色）？若是，判定為 H6 內容提醒與正文不符；若全部不是，回傳空 diagnostics。",
            priority="medium", extra={"hits": hits[:6]},
        ))
    return diags, reqs


@register_rule("novel", "N-H4-SAID", "「X說過／提過」引用前文未出現的說法（引用來源帳）")
def check_h4_said(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    flat = _flat(ctx)
    text = "\n".join(q for _, _, q in flat)
    freq: Dict[str, int] = {}
    for L in (2, 3):
        for k in range(len(text) - L + 1):
            s = text[k:k + L]
            if not re.fullmatch(r"[\u4e00-\u9fff]+", s) or s[0] in _FUNC or s[-1] in _FUNC:
                continue
            freq[s] = freq.get(s, 0) + 1
    names = {s for s, n in freq.items() if n >= 4}
    SAID = re.compile(r"(說過|提過|講過|交代過)")
    SPECULATIVE_PRE = re.compile(
        r"(不知道|不曉得|不確定|也許|或許|可能|大概|恐怕|會不會|有沒有|是不是|是否|難道|如果|要是|假如|假設|萬一|猜)"
    )
    KINSHIP_ROLES = {
        "父親", "爸爸", "母親", "媽媽", "爺爺", "奶奶", "阿公", "阿嬤",
        "外公", "外婆", "師父", "師傅", "大哥", "二哥", "姐姐", "妹妹",
        "店長", "老闆", "隊長", "老師", "師兄", "師姐", "長老", "掌門",
    }
    SPEAK_CUE = re.compile(r"^[，,：:「\s]{0,3}(?:說|道|問|答|回|喊|叫|叮嚀|交代|提醒|笑|嘆|皺眉|搖頭|點頭|低聲|輕聲|開口|曾|曾經|常|以前|當年|：「)")
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        for mm in SAID.finditer(p):
            # Inspect the clause leading up to 說過/提過
            cstart = max((p.rfind(x, 0, mm.start()) for x in "。！？「」"), default=-1)
            clause_pre = p[max(cstart + 1, mm.start() - 22): mm.start()]
            pre = p[max(0, mm.start() - 8): mm.start()]
            if re.search(r"(沒有?|未曾?|不曾|從未|從沒)[^，。]{0,3}$", pre):
                continue
            if SPECULATIVE_PRE.search(clause_pre):
                continue
            # Also skip direct questions like 「X說過嗎？」
            post_tail = p[mm.end(): mm.end() + 8]
            if re.match(r"^[嗎呢吧]?[？?]", post_tail):
                continue
            speaker = None
            for L in (3, 2, 1):
                cand = pre[-L:]
                if L == 1 and cand in "我你妳他她":
                    speaker = cand
                    break
                if L > 1 and (cand in names or cand in KINSHIP_ROLES) and not any(ch in "我你妳他她" for ch in cand):
                    speaker = cand
                    break
            if not speaker:
                continue
            rest = p[mm.end():].lstrip("，,:：")
            claim = "".join(re.split(r"(?<=[。！？」])", rest)[:2])[:70]
            cg = _grams(claim)
            if len(cg) < 2:
                continue
            is_kin = speaker in KINSHIP_ROLES
            pool: List[Tuple[int, int, str]] = []
            for j in range(idx):
                s2, p2, q = flat[j]
                if speaker in "我你妳他她":
                    if "「" in q:
                        pool.append(flat[j])
                elif speaker in q:
                    if is_kin:
                        # Avoid attributing someone else's quote merely mentioning e.g. "我父親" to 父親
                        pos = q.find(speaker)
                        before_sp = q[max(0, pos - 2):pos]
                        after_sp = q[pos + len(speaker): pos + len(speaker) + 12]
                        if before_sp.endswith(("我", "你", "妳", "他", "她", "的")) and not SPEAK_CUE.search(after_sp):
                            continue
                        if not SPEAK_CUE.search(after_sp):
                            continue
                        pool.append(flat[j])
                        continue
                    pool.extend(flat[k] for k in range(j, min(idx, j + 3)))
            covered: set = set()
            for _, _, q in pool:
                covered |= _grams(q)
            miss = cg - covered
            ratio = len(miss) / len(cg)
            if ratio < 0.5:
                continue
            prior = []
            seen = set()
            for s2, p2, q in pool:
                if (s2, p2) in seen or "「" not in q:
                    continue
                seen.add((s2, p2))
                prior.append(f"Ch{s2} P{p2}: {q[:90]}")
            span = (f"引用句 Ch{seq} P{pi}: {p[:200]}\n"
                    f"說話者推定：{speaker}；引用內容中前文未見的詞：{'、'.join(sorted(miss)[:8])}\n"
                    f"前文中與「{speaker}」相關的台詞（最多 12 條）：\n" + "\n".join(prior[-12:] if speaker not in "我你妳他她" else prior[:12]))
            reqs.append(_mk_req(
                "N-H4-SAID", "H4", seq, pi, span=span,
                question=f"此處稱「{speaker}{mm.group(1)}」某事。請用 find_mentions 查「{speaker}」先前的台詞：被引用的內容是否曾在前文出現（含他人轉述）？若前文從未出現且不像合理的畫外交代，判定為 H4 引用來源矛盾；若有出現或屬合理回憶，回傳空 diagnostics。",
                priority="medium", extra={"speaker": speaker, "claim": claim},
            ))
    return [], reqs


_REL = re.compile(r"昨天|昨日|昨晚|昨夜|前天|前夜|前晚|前兩夜|前兩晚|大前天|[一二兩三四五六七八九十\d]+[天日夜晚]前")
_DAYMARK = re.compile(r"臘月[初]?[一二三四五六七八九十廿]+|正月[初]?[一二三四五六七八九十]+|[一二三四五六七八九十]+月[一二三四五六七八九十]+日|隔天|第二天|翌日|次日|隔日|第[二三四五]天|[兩三四五]天後|隔天下午|那天傍晚|當天夜裡")


_CAL_MONTH_DAY_RE = re.compile(r"([0-9一二三四五六七八九十]+)月(?:初([一二三四五六七八九十])|([0-9一二三四五六七八九十廿]+)[日號])")
_STORY_DAY_NUM_RE = re.compile(r"第([0-9一二三四五六七八九十百]+)[天日]")
_NEXT_DAY_ADVANCE_RE = re.compile(r"(?:隔天|隔日|翌日|次日|第二天|轉天|明早|明天早上)")
_N_DAYS_LATER_RE = re.compile(r"(?:過了|經過|相隔|隔了)?([0-9一二三四五六七八九十]+)(?:天|日)(?:後|以後|之後|過去)")
_MONTH_DAYS_APPROX = {1: 31, 2: 28, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}


def _parse_calendar_day_ordinal(text: str) -> Optional[int]:
    m = _CAL_MONTH_DAY_RE.search(text or "")
    if not m:
        return None
    mo = _cn_int(m.group(1))
    dy = _cn_int(m.group(2) or m.group(3))
    if mo is None or dy is None or not (1 <= mo <= 12) or not (1 <= dy <= 31):
        return None
    return sum(_MONTH_DAYS_APPROX[i] for i in range(1, mo)) + dy


def _parse_relative_day_offset(phrase: str) -> Optional[int]:
    p = (phrase or "").strip()
    if any(k in p for k in ("大前天", "大前夜", "大前晚")):
        return 3
    if any(k in p for k in ("前天", "前夜", "前晚", "前兩夜", "前兩晚", "兩天前", "兩日前", "二天前", "二日前")):
        return 2
    if any(k in p for k in ("昨天", "昨日", "昨晚", "昨夜", "前一晚", "前一夜", "一天前", "一日前")):
        return 1
    m = re.search(r"([0-9一二兩三四五六七八九十]+)(?:天|日|夜|晚)前", p)
    if m:
        return _cn_int(m.group(1))
    return None


def _build_story_day_map(chapters: Sequence[Dict[str, Any]]) -> Dict[int, int]:
    """Normalize chapter dates and day-advance cues into integer story-day indices."""
    story_days: Dict[int, int] = {}
    cur_day: Optional[int] = None
    base_cal: Optional[int] = None
    for c_ in chapters:
        seq = c_["seq"]
        head_paras = (c_.get("paragraphs") or [])[:3]
        head_txt = "\n".join(head_paras)
        cal_ord = _parse_calendar_day_ordinal(head_txt)
        if cal_ord is not None:
            if base_cal is None:
                base_cal = cal_ord
                cur_day = 1
            else:
                delta = cal_ord - base_cal
                if delta < -180:  # year wrap
                    delta += 365
                cur_day = 1 + delta
        else:
            dm = _STORY_DAY_NUM_RE.search(head_txt)
            if dm:
                v = _cn_int(dm.group(1))
                if v is not None:
                    cur_day = v
            elif cur_day is not None:
                nm = _N_DAYS_LATER_RE.search(head_txt)
                if nm:
                    dv = _cn_int(nm.group(1))
                    if dv is not None and 1 <= dv <= 365:
                        cur_day += dv
                elif _NEXT_DAY_ADVANCE_RE.search(head_txt):
                    cur_day += 1
        if cur_day is not None:
            story_days[seq] = cur_day
    return story_days


@register_rule("novel", "N-H4-RELTIME", "相對時間詞（昨天／前天／N天前）與故事經過時間對照")
def check_h4_reltime(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    flat = _flat(ctx)
    date_head_re = re.compile(
        r"[0-9一二三四五六七八九十]+月(?:初[一二三四五六七八九十]|[0-9一二三四五六七八九十廿]+[日號])"
        r"(?:星期[一二三四五六日天])?(?:[，、\s]*(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨))?"
    )
    ch_dates: Dict[int, str] = {}
    for c_ in ctx.chapters:
        for hp in (c_.get("paragraphs") or [])[:3]:
            dm = date_head_re.search(hp)
            if dm:
                ch_dates[c_["seq"]] = dm.group(0)
                break
    story_days = _build_story_day_map(ctx.chapters)

    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        cur_date = ch_dates.get(seq, "")
        for mm in _REL.finditer(p):
            start = max(p.rfind(x, 0, mm.start()) for x in "。！？」")
            ends = [p.find(x, mm.end()) for x in "。！？「" if p.find(x, mm.end()) != -1]
            end = min(ends) if ends else len(p)
            clause = p[start + 1:end]
            cg = _grams(clause.replace(mm.group(0), ""))
            if len(cg) < 2:
                continue
            scored = []
            for j in range(idx):
                s2, p2, q = flat[j]
                if not _same_work(ctx, s2, seq):
                    continue
                ov = cg & _grams(q)
                if len(ov) >= 2:
                    scored.append((len(ov), s2, p2, q[:120]))
            scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
            if not scored:
                continue
            marks = []
            prev = None
            for s2, p2, q in flat[:idx + 1]:
                if not _same_work(ctx, s2, seq):
                    continue
                for dm in _DAYMARK.finditer(q):
                    key = (s2, p2, dm.group(0))
                    if key != prev:
                        marks.append(f"Ch{s2} P{p2}「{dm.group(0)}」")
                        prev = key
            rel_offset = _parse_relative_day_offset(mm.group(0))
            cur_sday = story_days.get(seq)
            day_math_notes: List[str] = []
            day_mismatch = False
            ev_lines = []
            for _, s2, p2, q in scored[:4]:
                ev_sday = story_days.get(s2)
                d_info = []
                if s2 in ch_dates:
                    d_info.append(f"日期：{ch_dates[s2]}")
                if ev_sday is not None:
                    d_info.append(f"故事第 {ev_sday} 天")
                if rel_offset is not None and cur_sday is not None and ev_sday is not None:
                    expected_day = cur_sday - rel_offset
                    actual_delta = cur_sday - ev_sday
                    if actual_delta != rel_offset:
                        day_mismatch = True
                        day_math_notes.append(
                            f"本章為故事第 {cur_sday} 天，「{mm.group(0)}」應指向第 {expected_day} 天，但 Ch.{s2} P.{p2} 發生在第 {ev_sday} 天（實距 {actual_delta} 天，相差 {abs(actual_delta - rel_offset)} 天）"
                        )
                ev_lines.append(f"事件原發 Ch{s2} P{p2}" + (f"（{'；'.join(d_info)}）" if d_info else "") + f": {q}")
            day_math_block = ("\n【相對時間換算衝突】" + "；".join(day_math_notes)) if day_math_notes else ""
            span = (
                f"相對時間句 Ch{seq} P{pi}"
                + (f"（本章日期：{cur_date}）" if cur_date else "")
                + (f"（故事第 {cur_sday} 天）" if cur_sday is not None else "")
                + f": {p[:220]}\n"
                f"前文事件原發段落與日期：\n" + "\n".join(ev_lines) + day_math_block +
                "\n日期／經過標記：" + "；".join(marks[-14:])
            )
            reqs.append(_mk_req(
                "N-H4-RELTIME", "H4", seq, pi, span=span,
                question=f"此處用「{mm.group(0)}」指涉先前的事。請直接對照本章故事天數／日期與事件原發章節的天數／日期，判斷：(1) 所指事件距離現在是否確實是「{mm.group(0)}」；(2) 句中對先前事件的描述是否與前文一致。兩者皆無問題則回傳空 diagnostics；有矛盾則判定 H4 並引用矛盾的前文位置。",
                priority="high" if day_mismatch else ("medium" if cur_date else "low"),
            ))
            break
    return [], reqs


def _has_state_change_between(
    state_changes: Sequence[Dict[str, Any]],
    canon: str,
    prev_ch: int,
    cur_ch: int,
    cur_para: int,
) -> Optional[Dict[str, Any]]:
    """Return a state-changing event (burned/rebuilt/replaced) on canon between prev_ch and cur_ch if any."""
    for sc in state_changes:
        sc_ch = int(sc.get("chapter", 0) or 0)
        sc_para = int(sc.get("paragraph", 0) or 0)
        if not (prev_ch <= sc_ch <= cur_ch):
            continue
        if sc_ch == cur_ch and sc_para > cur_para:
            continue
        sc_canon = str(sc.get("canonical", "") or "")
        if not sc_canon:
            continue
        if sc_canon == canon or (len(sc_canon) >= 2 and len(canon) >= 2 and (sc_canon in canon or canon in sc_canon)):
            return sc
    return None


@register_rule("novel", "N-H4-FIXED-TRAIT", "固定屬性跨章衝突主動比對（材質／左右／數量上限，支援狀態變更事件取消）")
def check_h4_fixed_trait(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    """V14: Programmatically pull and compare fixed attributes across arbitrary chapter distances without cue words."""
    reqs: List[AIRequest] = []
    led = getattr(ctx, "_ledger", None)
    if led is None:
        try:
            _try_external_ledger_check(ctx)
            led = getattr(ctx, "_ledger", None)
        except Exception:
            led = None
    if led is None:
        return [], reqs
    ft_list = list(getattr(led, "fixed_traits", []) or [])
    state_changes = list(getattr(led, "state_changes", []) or [])
    if not ft_list:
        return [], reqs

    # Group fixed traits by (canonical, trait_type) ordered by (chapter, paragraph)
    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for ft in ft_list:
        canon = str(ft.get("canonical", "") or "").strip()
        ttype = str(ft.get("trait_type", "") or "").strip()
        val = str(ft.get("value", "") or "").strip()
        if not canon or not ttype or not val:
            continue
        grouped.setdefault((canon, ttype), []).append(ft)

    cancelled_count = 0
    seen_conflicts = set()
    for (canon, ttype) in sorted(grouped.keys()):
        items = sorted(grouped[(canon, ttype)], key=lambda x: (int(x.get("chapter", 0) or 0), int(x.get("paragraph", 0) or 0)))
        if len(items) < 2:
            continue
        first_by_work: Dict[str, Dict[str, Any]] = {}
        for ft in items:
            ch = int(ft.get("chapter", 0) or 0)
            wk = _work_key_map(ctx).get(ch, "")
            prev = first_by_work.get(wk)
            if prev is None:
                first_by_work[wk] = ft
                continue
            prev_ch = int(prev.get("chapter", 0) or 0)
            if ch <= prev_ch:
                continue
            if not ctx.is_active(ch):
                continue
            prev_val = str(prev.get("value", "") or "").strip()
            cur_val = str(ft.get("value", "") or "").strip()
            if prev_val == cur_val:
                continue
            # Check state-changing event cancellation between prev_ch and ch
            cur_para = int(ft.get("paragraph", 1) or 1)
            sc = _has_state_change_between(state_changes, canon, prev_ch, ch, cur_para)
            if sc is not None:
                cancelled_count += 1
                # Update baseline to the post-change trait value
                first_by_work[wk] = ft
                continue
            ckey = (canon, ttype, ch, cur_para, cur_val)
            if ckey in seen_conflicts:
                continue
            seen_conflicts.add(ckey)
            span = (
                f"固定屬性跨章衝突候選［{canon}｜{ttype}］：\n"
                f"前文首見 Ch.{prev_ch} P.{prev.get('paragraph', 1)}（值：{prev_val}）：「{str(prev.get('quote', ''))[:160]}」\n"
                f"本章記載 Ch.{ch} P.{cur_para}（值：{cur_val}）：「{str(ft.get('quote', ''))[:160]}」"
            )
            reqs.append(_mk_req(
                "N-H4-FIXED-TRAIT", "H4", ch, cur_para, span=span,
                question=f"實體「{canon}」的固定屬性（{ttype}）在 Ch.{prev_ch} 記為「{prev_val}」，但在 Ch.{ch} 記為「{cur_val}」，中間未檢出重建或更換事件。請比對兩處原文，確認是否為同一實體且構成設定矛盾；若為不同物件或前文另有交代變更，請引用原文說明排除理由。",
                priority="high",
                extra={"entity": canon, "trait_type": ttype, "prev_chapter": prev_ch, "prev_value": prev_val, "cur_value": cur_val},
            ))
    ctx._fixed_trait_cancelled = cancelled_count
    return [], reqs


@register_rule("novel", "N-H4-EVENTDATE", "事件日期帳本反向核對（交代過去事件日期與前文記載比對）")
def check_h4_eventdate(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    led = getattr(ctx, "_ledger", None)
    if led is None:
        try:
            _try_external_ledger_check(ctx)
            led = getattr(ctx, "_ledger", None)
        except Exception:
            led = None
    ev_dates = list(getattr(led, "event_dates", []) or []) if led is not None else []
    recall_date_re = re.compile(
        r"(?:那是|這是|當時|那時|記得)[^。！？\n]{0,24}([0-9一二三四五六七八九十]+月(?:初[一二三四五六七八九十]|[0-9一二三四五六七八九十廿]+[日號]|初|中|底))"
        r"|([0-9一二三四五六七八九十]+月(?:初[一二三四五六七八九十]|[0-9一二三四五六七八九十廿]+[日號]|初|中|底))[^。！？\n]{0,18}(?:出現前後|出現時|落在|寄來|寄到|收到|發生|開始|到期|那天|那晚)"
    )
    try:
        names, _items = _bible_names_and_items(ctx)
    except Exception:
        names = []

    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        ch_reqs = 0
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            m = recall_date_re.search(p)
            if not m:
                continue
            stated_date = (m.group(1) or m.group(2) or "").strip()
            terms = [t for t in _backref_content_terms(p, names) if len(t) >= 2 and t not in {stated_date, "出現", "前後", "時候", "那天", "那晚"}]
            if not terms:
                continue
            matches = []
            for ed in ev_dates:
                ech = int(ed.get("chapter", 999999) or 999999)
                if ech >= seq or not _same_work(ctx, ech, seq):
                    continue
                eq = str(ed.get("quote", "") or "")
                ov = [t for t in terms if t in eq]
                if len(ov) >= 2 or (len(ov) == 1 and len(ov[0]) >= 3):
                    matches.append((len(ov), ech, int(ed.get("paragraph", 0) or 0), ed, ov))
            if not matches:
                continue
            matches.sort(key=lambda x: (-x[0], x[1]))
            picked = []
            seen_k = set()
            for _, ech, epi, ed, ov in matches:
                k = (ech, epi)
                if k in seen_k:
                    continue
                seen_k.add(k)
                picked.append((ech, epi, ed, ov))
                if len(picked) >= 3:
                    break
            ev_lines = [
                f"事件日期帳本 Ch.{ech} P.{epi}［{ed.get('phase', 'occurred')}｜{ed.get('date_str', '')}］（共同詞：{'、'.join(ov[:4])}）：{str(ed.get('quote', ''))[:160]}"
                for ech, epi, ed, ov in picked
            ]
            span = (
                f"過去事件日期核對 Ch.{seq} P.{pi}（文中稱：「{stated_date}」）\n"
                f"原文：{p[:200]}\n" + "\n".join(ev_lines)
            )
            reqs.append(_mk_req(
                "N-H4-EVENTDATE", "H4", seq, pi, span=span,
                question=(
                    f"本段交代過去事件發生在「{stated_date}」，請對照事件日期帳本中該事件原本發生／到期／開始的章節與日期，"
                    "確認月份、日期或事件階段是否寫錯（TIME）。"
                ),
                priority="medium", extra={"stated_date": stated_date},
            ))
            ch_reqs += 1
            if ch_reqs >= 3:
                break
    return [], reqs


_MULT = re.compile(r"(?:是|為|等於)([^。！？「」]{0,16}?)的\s*([0-9一二兩三四五六七八九十百千]+)\s*倍")
_NUMTOK = re.compile(r"[0-9]+(?:\.[0-9]+)?|[一二兩三四五六七八九十百千]+")


def _num(tok: str) -> Optional[float]:
    try:
        return float(tok)
    except ValueError:
        v = parse_cn_num(tok)
        return float(v) if v is not None else None


@register_rule("novel", "N-H5-MULT", "倍數敘述與前文基準值重算")
def check_h5_mult(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    flat = _flat(ctx)
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        for mm in _MULT.finditer(p):
            base_phrase = mm.group(1)
            claimed = _num(mm.group(2))
            keys = _grams(base_phrase)
            # current value: numbers in this sentence or the previous paragraph
            sent_start = max(p.rfind(x, 0, mm.start()) for x in "。！？")
            cur_txt = p[sent_start + 1: mm.start()]
            prev_p = flat[idx - 1][2] if idx > 0 and flat[idx - 1][0] == seq else ""
            curs = [(_num(t), t) for t in _NUMTOK.findall(cur_txt)] or [(_num(t), t) for t in _NUMTOK.findall(prev_p)]
            curs = [(v, t) for v, t in curs if v]
            bases = []
            for j in range(idx):
                s2, p2, q = flat[j]
                if keys and (keys & _grams(q)):
                    for t in _NUMTOK.findall(q):
                        v = _num(t)
                        if v:
                            bases.append((v, t, s2, p2, q[:80]))
            if not curs or not bases or not claimed:
                continue
            ok = False
            best = None
            for cv, ct in curs:
                for bv, bt, s2, p2, q in bases:
                    r = cv / bv
                    if abs(r - claimed) <= max(0.15 * claimed, 0.1) or abs(r - (claimed + 1)) <= 0.15 * claimed:
                        ok = True
                    d = abs(r - claimed)
                    if best is None or d < best[0]:
                        best = (d, cv, ct, bv, bt, s2, p2, q, r)
            if ok or best is None:
                continue
            _, cv, ct, bv, bt, s2, p2, q, r = best
            span = (f"倍數句 Ch{seq} P{pi}: {p[:200]}\n前一段 P{pi-1}: {prev_p[:160]}\n"
                    f"宣稱倍數：{mm.group(2)}；本句數值：{ct}；最接近的前文基準 Ch{s2} P{p2}「{bt}」→ 比值 {r:.2f}\n基準段：{q}")
            reqs.append(_mk_req(
                "N-H5-MULT", "H5", seq, pi, span=span,
                question=f"此處說是「{base_phrase}」的 {mm.group(2)} 倍。請找出被比較的兩個數值（本句或前一段的新數值、前文的基準值），重算倍數；若與宣稱不符且非「增加 N 倍」等用法差異，判定 H5；相符則回傳空 diagnostics。",
                priority="medium", extra={"claimed": claimed, "ratio": r},
            ))
    return [], reqs


_CNT = re.compile(r"(?<![一二兩三四五六七八九十第\d])([二三四五六七八九十兩]|[2-9]|[1-9][0-9])單[，,]")


@register_rule("novel", "N-H5-COUNT", "「N 單」計數與前文實際事件數對照")
def check_h5_count(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    flat = _flat(ctx)
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        mm = _CNT.search(p)
        if not mm:
            continue
        ledger = []
        for s2, p2, q in flat[:idx + 1]:
            if re.search(r"訂單完成|送達|獎勵|累計|小費|接到|接了", q) and ("【" in q or "單" in q):
                ledger.append(f"Ch{s2} P{p2}: {q[:90]}")
        span = f"計數句 Ch{seq} P{pi}: {p[:200]}\n前文訂單／獎勵／累計紀錄：\n" + "\n".join(ledger[-12:])
        reqs.append(_mk_req(
            "N-H5-COUNT", "H5", seq, pi, span=span,
            question=f"此處提到「{mm.group(1)}單」。請對照前文實際完成的單數與系統累計值，判斷計數是否正確；正確或無法判定則回傳空 diagnostics，不符則判定 H5。",
            priority="low",
        ))
    return [], reqs


_PREM = re.compile(r"(順利|怎麼樣|如何|還好嗎|成功了嗎|見到了嗎|辦完|談得|結果)")


@register_rule("novel", "N-H4-PREMATURE", "事件完成前即以完成式詢問（知識狀態／時序）")
def check_h4_premature(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        for pi, p in enumerate(paras, start=1):
            if "「" not in p:
                continue
            hit = None
            for mm in _PREM.finditer(p):
                if "？" in p[mm.start(): mm.start() + 25]:
                    hit = mm
                    break
            if not hit:
                continue
            after = "\n".join(f" P{j}: {paras[j - 1][:110]}" for j in range(pi + 1, min(len(paras), pi + 8) + 1))
            span = "本段前後：\n" + _window(paras, pi, 5, 1) + "\n其後段落：\n" + after
            reqs.append(_mk_req(
                "N-H4-PREMATURE", "H4", seq, pi, span=span,
                question="這句問話是否把某件事當作已經發生／完成來問（例如問「順利嗎」）？若是，檢查該事件在後文才發生，且前文沒有交代提問者知道此事或事件已完成；若如此判定 H4 時序／知識狀態矛盾，否則回傳空 diagnostics。",
                priority="low",
            ))
    return [], reqs


_CN_D = {"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}


def _cn_int(s: str) -> Optional[int]:
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, b = s.split("十", 1)
        return _CN_D.get(a, 1) * 10 + (_CN_D.get(b, 0) if b else 0)
    return _CN_D.get(s)


_DATE_PAT = re.compile(r"([0-9一二三四五六七八九十]{1,3})月([0-9一二三四五六七八九十]{1,3})日")
_WEEK_PAT = re.compile(r"第([0-9一二三四五六七八九十]{1,3})週")
_LUNAR_PAT = re.compile(r"(正月|二月|三月|四月|五月|六月)初([一二三四五六七八九十])")
_LUNAR_M = {"正月":1,"二月":2,"三月":3,"四月":4,"五月":5,"六月":6}


def _opening_stamp(c: Dict[str, Any]):
    """Return (kind, ordinal, label) from the first two paragraphs, or None."""
    paras = c.get("paragraphs", [])
    # Only a date at the very start of the opening paragraph is the chapter's own date;
    # dates mentioned later (e.g. 民國七十年五月三日) are events inside the story.
    opening = next(
        (q for q in paras if q and q.strip() and not _is_metadata_para(q.strip())
         and not q.strip().startswith("- 分級：") and not q.strip().startswith("分級：")),
        "",
    )
    opening = re.sub(r"^\s*\[(?:P)?\d+\]\s*", "", opening)
    t = opening[:14]
    mw = _WEEK_PAT.search(t)
    md = _DATE_PAT.search(t)
    ml = _LUNAR_PAT.search(t)
    cands = []
    if md:
        mo, da = _cn_int(md.group(1)), _cn_int(md.group(2))
        if mo and da and 1 <= mo <= 12 and 1 <= da <= 31:
            cands.append((md.start(), "date", mo * 31 + da, md.group(0)))
    if ml:
        cands.append((ml.start(), "date", _LUNAR_M[ml.group(1)] * 31 + (_cn_int(ml.group(2)) or 0), ml.group(0)))
    if mw:
        w = _cn_int(mw.group(1))
        if w:
            cands.append((mw.start(), "week", w, mw.group(0)))
    if not cands:
        return None
    cands.sort()
    return cands[0][1:]


@register_rule("novel", "N-H1-ORDER", "閱讀序中章首日期／週次倒退（章節順序錯置）")
def check_h1_order(ctx: NovelContext) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    stamps = [(c["seq"], _opening_stamp(c), c) for c in ctx.chapters]
    dated = [s for s in stamps if s[1] and s[1][0] == "date"]
    # (week stamps are checked separately below)
    max_by_work = {}
    # run_max: (ordinal, seq, label)
    group: List[Diagnostic] = []
    for seq, st, c in stamps:
        if not st or st[0] != "date":
            continue
        wk = _chapter_work_key(c)
        run_max = max_by_work.get(wk)
        _, ordinal, label = st
        if run_max is None or ordinal >= run_max[0]:
            max_by_work[wk] = (ordinal, seq, label)
            continue
        # allow year wrap (e.g. 十二月 -> 一月)
        if run_max[0] - ordinal > 300:
            max_by_work[wk] = (ordinal, seq, label)
            continue
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        diags.append(Diagnostic(
            code="N-H1-ORDER", checklist_code="H1", severity="error", source="rule", module="novel",
            location=f"Ch.{seq}", quote_anchor=(_order_edges(c)[0] or label)[:24],
            message=(f"章節閱讀順序錯誤：讀者先讀到 Ch.{run_max[1]}，該章開頭是「{run_max[2]}」；後面的 Ch.{seq} 卻從較早的「{label}」開始。" f"Ch.{run_max[1]} 開頭：「{_order_edges(next((x for x in ctx.chapters if x['seq'] == run_max[1]), c))[0][:100]}」；本章開頭：「{(_order_edges(c)[0] or label)[:100]}」。"),
            suggestion="核對站上目錄順序；若非刻意插敘／倒敘，應依故事日期調整章節順序",
            meta={"date": label, "prev_max": [run_max[1], run_max[2]]},
        ))
    # week stamps: compare against running max week, only when weeks are used
    week_by_work = {}
    for seq, st, c in stamps:
        if not st or st[0] != "week":
            continue
        wk = _chapter_work_key(c)
        run_w = week_by_work.get(wk)
        w = st[1]
        if run_w is None or w >= run_w[0]:
            week_by_work[wk] = (w, seq, st[2])
            continue
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        diags.append(Diagnostic(
            code="N-H1-ORDER", checklist_code="H1", severity="error", source="rule", module="novel",
            location=f"Ch.{seq}", quote_anchor=(_order_edges(c)[0] or st[2])[:24],
            message=f"章節閱讀順序錯誤：本章開頭週次「{st[2]}」早於閱讀序較前的 Ch.{run_w[1]} 開頭週次「{run_w[2]}」",
            suggestion="核對站上目錄順序；若非刻意插敘／倒敘，應依故事週次調整章節順序",
            meta={"week": st[2], "prev_max": [run_w[1], run_w[2]]},
        ))
    return diags


# =====================================================================
# Round 5: General Low-Severity Prose (R2/R3) & Cross-Chapter Timeline (H4)

def _load_optional_json_resource(rel_path: str) -> Optional[Any]:
    """Pluggable hook: load optional external resource JSON from resources_draft/ if present."""
    base = Path(__file__).resolve().parent.parent / "resources_draft" / rel_path
    if base.exists():
        try:
            return json.loads(base.read_text("utf-8"))
        except Exception:
            return None
    return None


_EXT_RESOURCES_CACHE: Any = None
_EXT_RESOURCES_TRIED: bool = False


def _load_external_resources() -> Optional[Any]:
    """Pluggable hook: load resources_draft/loader.py Resources instance (cached)."""
    global _EXT_RESOURCES_CACHE, _EXT_RESOURCES_TRIED
    if _EXT_RESOURCES_TRIED:
        return _EXT_RESOURCES_CACHE
    _EXT_RESOURCES_TRIED = True
    rc_root = Path(__file__).resolve().parent.parent
    loader_p = rc_root / "resources_draft" / "loader.py"
    if not loader_p.exists():
        return None
    try:
        import sys
        if str(rc_root) not in sys.path:
            sys.path.insert(0, str(rc_root))
        from resources_draft.loader import load_resources
        _EXT_RESOURCES_CACHE = load_resources(rc_root / "resources_draft")
    except Exception:
        _EXT_RESOURCES_CACHE = None
    return _EXT_RESOURCES_CACHE


def _try_external_timeline_check(ctx: "NovelContext") -> Optional[Tuple[List[Diagnostic], List[AIRequest]]]:
    """Pluggable hook: integrate modules_draft/timeline (analyze_work + candidates_to_ai_requests)."""
    if not getattr(ctx, "enable_plugins", True):
        return None
    rc_root = Path(__file__).resolve().parent.parent
    mod_dir = rc_root / "modules_draft" / "timeline"
    if not mod_dir.exists():
        return None
    try:
        import sys
        if str(rc_root) not in sys.path:
            sys.path.insert(0, str(rc_root))
        from modules_draft.timeline import analyze_work, candidates_to_ai_requests
        wt = analyze_work(ctx.chapters, work_id=getattr(ctx, "work_id", "novel"))
        ctx._timeline_result = wt
        raw_reqs = candidates_to_ai_requests(wt, module="novel")
        reqs: List[AIRequest] = []
        for r in raw_reqs:
            raw_loc = r.get("location", "")
            m = re.search(r"(?:Ch\.?\s*)?(\d+)(?:\s*[:\s]?\s*P\.?\s*(\d+))?", raw_loc)
            seq = int(m.group(1)) if m else None
            pi = int(m.group(2)) if (m and m.group(2)) else None
            if seq is not None and not ctx.is_active(seq):
                continue
            norm_loc = f"Ch.{seq} P.{pi}" if (seq is not None and pi is not None) else (f"Ch.{seq}" if seq is not None else raw_loc)
            tc = dict(r.get("tool_context") or {})
            tc["tl_code"] = r.get("check_code", "TL")
            if seq is not None:
                tc["chapter_seq"] = seq
            if pi is not None:
                tc["para_idx"] = pi
            reqs.append(AIRequest(
                request_id=r["request_id"],
                check_code="N-H4-TIMELINE",
                checklist_code="H4",
                module="novel",
                priority="high" if r.get("priority") == "medium" else r.get("priority", "medium"),
                location=norm_loc,
                span=r["span"],
                question=r["question"],
                tool_context=tc,
                allowed_tools=r.get("allowed_tools", ["verify_quote", "find_mentions"]),
            ))
        return [], reqs
    except Exception:
        return None


def _try_external_ledger_check(ctx: "NovelContext") -> Optional[Tuple[List[Diagnostic], List[AIRequest]]]:
    """Pluggable hook: integrate modules_draft/ledger (Story-State Ledger + BM25/ONNX retrieval)."""
    if not getattr(ctx, "enable_plugins", True):
        return None
    import os
    want = getattr(ctx, "packet_mode", "legacy") == "unified" or os.environ.get("DIAOLONG_ENABLE_LEDGER") == "1"
    if not want:
        return None
    rc_root = Path(__file__).resolve().parent.parent
    mod_dir = rc_root / "modules_draft" / "ledger"
    if not mod_dir.exists():
        return None
    try:
        import sys
        if str(rc_root) not in sys.path:
            sys.path.insert(0, str(rc_root))
        from modules_draft.ledger.ledger import run_ledger_check
        enable_vec = bool(getattr(ctx, "enable_vectors", False) or os.environ.get("DIAOLONG_LEDGER_VECTORS") == "1")
        res = run_ledger_check(
            work_id=getattr(ctx, "work_id", "novel"),
            chapters=ctx.chapters,
            active_seqs=getattr(ctx, "active_seqs", None),
            enable_vectors=enable_vec,
            include_timeline_plugin=False,
        )
        ctx._ledger = res.get("ledger")
        ctx._ledger_index = res.get("index")
        diags = [Diagnostic(**d) for d in res.get("diagnostics", [])]
        reqs = []
        for r in res.get("ai_requests", []):
            tc = dict(r.get("tool_context") or {})
            m = re.search(r"Ch\.(\d+)", r.get("location", ""))
            if m:
                tc["chapter_seq"] = int(m.group(1))
            reqs.append(AIRequest(
                request_id=r["request_id"],
                check_code=r["check_code"],
                checklist_code=r["checklist_code"],
                module=r.get("module", "novel"),
                priority=r.get("priority", "medium"),
                location=r["location"],
                span=r["span"],
                question=r["question"],
                tool_context=tc,
                allowed_tools=r.get("allowed_tools", ["find_mentions", "entity_state_at", "verify_quote"]),
                content_hash=r.get("content_hash", ""),
                est_tokens=r.get("est_tokens", 0),
            ))
        return diags, reqs
    except Exception:
        return None


def _try_external_retrieval_check(ctx: "NovelContext") -> Optional[Tuple[List[Diagnostic], List[AIRequest]]]:
    """Pluggable hook: integrate modules_draft/retrieval (TemporalStoryGraph + hybrid retrieval hook)."""
    if not getattr(ctx, "enable_plugins", True):
        return None
    import os
    want = getattr(ctx, "packet_mode", "legacy") == "unified" or os.environ.get("DIAOLONG_ENABLE_RETRIEVAL") == "1"
    if not want:
        return None
    rc_root = Path(__file__).resolve().parent.parent
    mod_dir = rc_root / "modules_draft" / "retrieval"
    if not mod_dir.exists():
        return None
    try:
        import sys
        if str(rc_root) not in sys.path:
            sys.path.insert(0, str(rc_root))
        # Round 7: reuse TemporalStoryGraph alerts already merged into ctx._ledger
        led = getattr(ctx, "_ledger", None)
        if led is not None and hasattr(led, "graph_alerts"):
            class _AlertObj:
                def __init__(self, d):
                    for k, v in d.items():
                        setattr(self, k, v)
                    self.anchor_excerpt = d.get("anchor_evidence", "")
                    self.target_excerpt = d.get("evidence", "")
            alerts = [_AlertObj(a) for a in led.graph_alerts]
        else:
            from modules_draft.retrieval.hybrid import DocChunk
            from modules_draft.retrieval.temporal_graph import TemporalStoryGraph
            docs = [
                DocChunk(
                    doc_id=f"c{c['seq']}p{pi}",
                    chapter_seq=c["seq"],
                    para_idx=pi,
                    text=p,
                    chapter_title=c.get("chapter_title", ""),
                )
                for c in ctx.chapters
                for pi, p in enumerate(c.get("paragraphs", []), start=1)
                if p.strip()
            ]
            if not docs:
                return [], []
            graph = TemporalStoryGraph(embedder=None)
            alerts = graph.build_and_check(docs)
        ctx._retrieval_alerts = alerts
        reqs: List[AIRequest] = []
        for idx, al in enumerate(alerts, start=1):
            seq = getattr(al, "chapter_seq", None)
            pi = getattr(al, "para_idx", 1)
            if seq is not None and not ctx.is_active(seq):
                continue
            anc_seq = getattr(al, "anchor_chapter_seq", None)
            anc_pi = getattr(al, "anchor_para_idx", None)
            anc_loc = f"Ch.{anc_seq} P.{anc_pi}" if anc_seq else "前文"
            span = (
                f"【時序圖譜警訊】{getattr(al, 'summary', '')}\n"
                f"【前文出處 {anc_loc}】{str(getattr(al, 'anchor_excerpt', ''))[:140]}\n"
                f"【本章 Ch.{seq} P.{pi}】{str(getattr(al, 'target_excerpt', ''))[:160]}"
            )
            reqs.append(_mk_req(
                "N-RET-GRAPH", "H4", seq or 1, pi or 1,
                span=span,
                question="請比對時序圖譜的前文出處與本章原文，判定是否存在跨章設定／道具／能力／位置衝突。",
                priority="high",
                extra={"alert_type": getattr(al, "alert_type", "graph"), "chapter_seq": seq},
            ))
        return [], reqs
    except Exception:
        return None

# =====================================================================

_R2_STOP_CHARS = _FUNC | set(
    "個裡頭上方下前左右中外大小多少長短高低好壞新舊老早晚快慢遠近"
    "這那哪誰什什麼麼怎麼怎樣哪裡這裡那裡時候地方東西事情問題"
    "一二三四五六七八九十百千萬兩幾第它牠顆句根行盞張條把隻本面座塊片"
)

_STRICT_CLASSIFIERS: Dict[str, re.Pattern] = {
    "口": re.compile(r"(井|鍋|箱|棺|鐘|缸|牙|齒|氣|水|飯|粥|湯|酒|茶|咖啡|豆漿|牛奶|果汁|飲料|可樂|啤酒|汽水|奶茶|紅茶|綠茶|拿鐵|美式|麵|菜|肉|麵包|餅|糕|藥|血|煙|菸|人|家|刀|劍|袋|唾|痰|鼎|釜|爐|灶|吻|糧|火|風|霧|味|音|腔|話|冷風|涼氣|熱氣|白氣|黑氣|黑煙|濃煙|鮮血|悶氣|怨氣|惡氣|口水|口氣|唾沫)"),
    "盞": re.compile(r"(燈|茶|酒|盞|燭|燈籠|油燈|明燈|孤燈|宮燈|青燈|殘燈|路燈|檯燈)"),
    "匹": re.compile(r"(馬|布|狼|騾|驢|綢|緞|錦|帛|布料|駿馬|戰馬|白馬|黑馬|野馬)"),
    "艘": re.compile(r"(船|艦|舟|艇|帆|舢|畫舫|漁船|木船|戰艦|小船|大船|飛船|星艦)"),
    "輛": re.compile(r"(車|轎|馬車|牛車|汽車|卡車|貨車|公車|機車|單車|推車|板車|戰車|警車)"),
    "尾": re.compile(r"(魚|蝦|鯉|鯽|鯛|鰻|龍|蛇|金魚|錦鯉)"),
    "株": re.compile(r"(樹|草|花|竹|松|柏|柳|梅|蘭|菊|荷|蓮|藥|苗|芽|藤|芝|蔘|參|木)"),
    "棵": re.compile(r"(樹|草|花|竹|松|柏|柳|梅|蘭|菊|荷|蓮|菜|蔥|蒜|苗|木)"),
    "封": re.compile(r"(信|函|書|柬|帖|報|郵|文|摺|箋|啟)"),
    "頂": re.compile(r"(帽|轎|帳|傘|冠|笠|篷|盔|頭盔)"),
    "扇": re.compile(r"(門|窗|屏)"),
    "尊": re.compile(r"(佛|神|像|雕|塑|菩薩|羅漢|金身|砲|炮|鼎|爐|客|位|獸|石獸|獅|石獅)"),
}

_CLF_NON_NOUN_START = set(
    "就便都也還又再不沒把被給向往從在的了著過來去上下進出回起開關"
    "吃喝咬吞吐吸呼吹說道問答笑哭喊叫看望聽摸拿放坐站走跑跳打殺死活"
    "是有成為像似般樣裡外前後中內邊頭底旁乾乾淨淨整整齊齊答應咬定同聲卻慢快早就"
)
_CLF_ADJ_PREFIX = re.compile(r"^(?:大|小|紅|白|黑|老|新|破|舊|長|短|圓|方|金|銀|銅|鐵|木|石|青|藍|綠|黃|紫|灰|暗|亮|冷|熱|厚|薄|高|矮|粗|細|滿|半|空|好|壞|重|輕|溫|冰|滾燙的?|冰冷的?|熱騰騰的?|紅通通的?)")
_CLF_PAT = re.compile(r"(?:[一二兩三四五六七八九十幾數每某]|(?<![0-9])[0-9]{1,2})(口|盞|匹|艘|輛|尾|株|棵|封|頂|扇|尊)([\u4e00-\u9fff]{2,4})")
_DANGLING_REF_PAT = re.compile(
    r"(?:香|香味|香氣|味道|氣味|聲音|聲響|響聲|光線|光芒|光影|氣息|熱氣|寒氣|霧氣|語氣|眼神|目光|情緒|氣氛|感覺)[，,]\s*(裡頭|裡面|裡邊|其中|內裡|那裡頭)"
)
_SYNTAX_CLASH_PAT = re.compile(
    r"[\u4e00-\u9fff]{2,8}的[\u4e00-\u9fff]{2,4}(?:我|你|妳|他|她)(?:認識|知道|明白|懂|記得|看過|聽過|寫過)[\u4e00-\u9fff]{1,2}[，。！？]"
)


def _detect_root_repetition(sent: str, char_names: set) -> Optional[str]:
    """Detect awkward cross-word content-root repetition within a tight window in one sentence.
    Distinguishes awkward root collisions (e.g. 落地...腳下...落腳) from normal repeated 2-char nouns (e.g. 牌子...牌子).
    """
    if len(sent) < 12 or len(sent) > 150:
        return None
    if "、" in sent or re.search(r"有的[^，。]{1,8}有的|一邊[^，。]{1,8}一邊|越[^，。]{1,6}越", sent):
        return None
    # Collect Hanzi with their 2-char left/right context so we know if a char appears in DIFFERENT words
    hanzi = [(idx, ch) for idx, ch in enumerate(sent) if "\u4e00" <= ch <= "\u9fff"]
    if len(hanzi) < 10:
        return None
    name_chars = set("".join(char_names))
    # Build deduped sequence (skip immediate AA reduplication)
    seq: List[Tuple[int, str, str]] = []
    for k, (idx, ch) in enumerate(hanzi):
        if seq and seq[-1][1] == ch and idx == seq[-1][0] + 1:
            continue
        # Local 2-char neighborhood in original sentence
        ctx = sent[max(0, idx - 1): min(len(sent), idx + 2)]
        seq.append((idx, ch, ctx))

    win = 18
    for start in range(0, max(1, len(seq) - 6)):
        seg = seq[start: start + win]
        by_char: Dict[str, List[Tuple[int, str]]] = {}
        for pos, ch, ctx in seg:
            if ch in _R2_STOP_CHARS or ch in name_chars:
                continue
            by_char.setdefault(ch, []).append((pos, ctx))
        # A char is a "cross-word root collision" if it appears >=2 times with DIFFERENT local contexts
        # (not just the same 2-char word repeated verbatim)
        cross_roots: List[str] = []
        triple_roots: List[str] = []
        for ch, occs in by_char.items():
            if len(occs) < 2:
                continue
            # Check if all occurrences share the exact same 2-char bigram
            bigrams = []
            for pos, _ in occs:
                l_bg = sent[max(0, pos - 1): pos + 1]
                r_bg = sent[pos: min(len(sent), pos + 2)]
                bigrams.append((l_bg, r_bg))
            # Distinct if no single 2-char CONTENT compound word covers all occurrences
            # (Exclude function chars like 他/的/了 so "他落地" + "他落腳" is NOT treated as same word "他落")
            l_set = {b[0] for b in bigrams}
            r_set = {b[1] for b in bigrams}
            all_same_left = len(l_set) == 1 and len(bigrams[0][0]) == 2 and bigrams[0][0][0] not in _R2_STOP_CHARS
            all_same_right = len(r_set) == 1 and len(bigrams[0][1]) == 2 and bigrams[0][1][1] not in _R2_STOP_CHARS
            if all_same_left or all_same_right:
                continue
            cross_roots.append(ch)
            if len(occs) >= 3:
                triple_roots.append(ch)
        if len(cross_roots) >= 2:
            return f"短距異詞同根疊用（{'、'.join(sorted(cross_roots)[:4])} 各跨詞出現 ≥2 次）"
        if triple_roots:
            return f"短距同根重複（{'、'.join(sorted(triple_roots)[:3])} 跨詞出現 ≥3 次）"
    return None


@register_rule("novel", "N-R2-FLUENCY", "語句通順度候選（短距詞根疊用、量詞搭配、指涉不清、主賓句法異常）")
def check_r2_fluency(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        full = "\n".join(paras)
        # Frequent 2-3 char proper names in chapter (so name repetitions aren't flagged as root_rep)
        nfreq: Dict[str, int] = {}
        for L in (2, 3):
            for k in range(len(full) - L + 1):
                s = full[k:k + L]
                if re.fullmatch(r"[\u4e00-\u9fff]+", s) and s[0] not in _FUNC and s[-1] not in _FUNC:
                    nfreq[s] = nfreq.get(s, 0) + 1
        char_names = {s for s, n in nfreq.items() if n >= 4}

        for pi, p in enumerate(paras, start=1):
            if len(p) < 10:
                continue
            reasons: List[str] = []

            # 1. Strict measure-word–noun compatibility (with 10-char NP head lookahead across modifiers like 「…的鐵鍋」)
            for mm in _CLF_PAT.finditer(p):
                clf, noun_raw = mm.group(1), mm.group(2)
                if noun_raw[0] in _CLF_NON_NOUN_START:
                    continue
                # Skip reduplicated classifier idioms like 「一封一封」「一口一口」
                if noun_raw.startswith(("一" + clf, "兩" + clf, "半" + clf)) or noun_raw.startswith(("之後", "以後", "正常")):
                    continue
                noun = _CLF_ADJ_PREFIX.sub("", noun_raw)
                if len(noun) < 1:
                    continue
                # Look ahead up to 10 chars (before clause punctuation) for modified head noun
                tail_end = mm.start(2) + 18
                tail_chunk = re.split(r"[，。！？；：「」\n]", p[mm.start(2):tail_end])[0]
                compat = _STRICT_CLASSIFIERS.get(clf)
                if compat and not compat.search(noun) and not compat.search(tail_chunk):
                    reasons.append(f"量詞搭配疑義：「{mm.group(0)}」（量詞「{clf}」與「{noun_raw}」不在常見搭配內）")

            # 2. Dangling locative reference after sensory/abstract noun
            for mm in _DANGLING_REF_PAT.finditer(p):
                reasons.append(f"指涉疑義：「{mm.group(0)}」（指涉詞「{mm.group(1)}」緊接在感官／抽象名詞後）")

            # 3. Topic-NP + pronoun-VO syntax clash
            for mm in _SYNTAX_CLASH_PAT.finditer(p):
                reasons.append(f"句法搭配疑義：「{mm.group(0)}」（前段名詞片語與後段主謂賓疑似缺乏銜接）")

            # 4. Short-range content root repetition within a sentence
            for sent in re.split(r"[。！？]", p):
                rr = _detect_root_repetition(sent.strip(), char_names)
                if rr:
                    reasons.append(f"{rr}：「{sent.strip()[:45]}」")
                    break

            if reasons:
                span = f"候選段落 Ch{seq} P{pi}: {p[:260]}\n觸發線索：{'；'.join(reasons[:3])}"
                reqs.append(_mk_req(
                    "N-R2-FLUENCY", "R2", seq, pi, span=span,
                    question=(
                        "程式在語句通順度檢查中標記了以上線索。請只根據此段原文判定是否構成真實的 R2 語句問題"
                        "（例如詞根疊用生硬、量詞搭配不自然、指涉詞錯指抽象名詞、或主賓句法缺漏／不通）。"
                        "若屬於合理修辭、口語節奏或正常用法，請回傳空 diagnostics；若確實不自然或不通，請給出精確短引錨與簡短修正建議（severity: warning）。"
                    ),
                    priority="medium",
                    extra={"reasons": reasons[:3]},
                ))
    return [], reqs


_VERB_ECHO_PAT1 = re.compile(r"[\u4e00-\u9fff](?:了|過)([\u4e00-\u9fff])[，,]\s*(?:又|再|還|也|便|就)?\1(?:了|過|著|完)")
_VERB_ECHO_PAT2 = re.compile(r"([\u4e00-\u9fff])(?:了|過|著|完)[\u4e00-\u9fff]{0,2}[，,]\s*(?:又|再|還|也|便|就)?\1(?:了|過|著|完|道|聲)")
_SYNONYM_GROUPS: List[Tuple[str, Tuple[str, ...]]] = [
    ("道謝", ("道謝", "道了謝", "謝過", "致謝", "感謝", "多謝")),
    ("點頭", ("點頭", "點了點頭", "頷首", "首肯")),
    ("轉身", ("轉身", "回身", "回過身")),
    ("停步", ("停下腳步", "停步", "駐足", "止步")),
    ("急忙", ("趕緊", "連忙", "急忙", "趕忙")),
    ("立刻", ("立刻", "馬上", "立馬", "隨即", "當即")),
    ("突然", ("突然", "忽然", "猛然", "驟然")),
    ("緩慢", ("慢慢", "緩緩", "漸漸", "徐徐")),
    ("道歉", ("道歉", "賠罪", "賠禮", "致歉")),
]


@register_rule("novel", "N-R3-SYNONYM", "句內同義反覆／相鄰分句同動詞重複候選")
def check_r3_synonym(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            if len(p) < 8:
                continue
            hits: List[str] = []
            for sent in re.split(r"[。！？]", p):
                s = sent.strip()
                if len(s) < 6:
                    continue
                m1 = _VERB_ECHO_PAT1.search(s)
                if m1:
                    hits.append(f"相鄰分句同字重用：「{m1.group(0)}」")
                else:
                    m2 = _VERB_ECHO_PAT2.search(s)
                    if m2 and m2.group(1) not in _R2_STOP_CHARS:
                        hits.append(f"相鄰分句同動詞重用：「{m2.group(0)}」")
                for label, grp in _SYNONYM_GROUPS:
                    found = [(s.find(w), w) for w in grp if w in s]
                    found.sort()
                    # Deduplicate overlapping matches
                    distinct = []
                    for pos, w in found:
                        if not distinct or pos >= distinct[-1][0] + len(distinct[-1][1]):
                            distinct.append((pos, w))
                    if len(distinct) >= 2 and (distinct[1][0] - distinct[0][0]) <= 18:
                        hits.append(f"句內同義反覆（{label}）：「{distinct[0][1]}」與「{distinct[1][1]}」")
            if hits:
                span = f"候選段落 Ch{seq} P{pi}: {p[:240]}\n觸發線索：{'；'.join(hits[:3])}"
                reqs.append(_mk_req(
                    "N-R3-SYNONYM", "R3", seq, pi, span=span,
                    question=(
                        "此句出現相鄰分句同動詞或同義詞反覆。請判斷是否為多餘的句內重複（如把同一次道謝／動作寫兩遍），"
                        "或是合理的連續動作／強調。若是多餘重複，請回傳 R3 診斷（severity: warning）與精準引錨；否則回傳空 diagnostics。"
                    ),
                    priority="medium",
                ))
    return [], reqs


_REDISCOVERY_CUE = re.compile(r"(發現|看見|只見|原來|回頭看|抬頭|停下腳步|注意到|這才看清)")
_RESTATE_STOP = _FUNC | set("這個那個自己什麼已經知道開始不是可以就是他們我們因為所以如果但是現在時候一樣一下一點這麼那麼怎麼還是出來起來過去過來看看著說道問道點了搖了沒有")


def _extract_content_units(p: str) -> List[str]:
    """Extract content 2-grams and salient 1-char Hanzi tokens for intra-chapter restatement detection."""
    clean = re.sub(r"[^\u4e00-\u9fff]", " ", p)
    units: List[str] = []
    seen: set = set()
    for seg in clean.split():
        # 2-grams
        for i in range(len(seg) - 1):
            bg = seg[i:i + 2]
            if bg[0] in _FUNC or bg[1] in _FUNC:
                continue
            if bg in _RESTATE_STOP:
                continue
            if bg not in seen:
                seen.add(bg)
                units.append(bg)
    return units


def _distinct_shared_units(shared: set) -> List[str]:
    """Merge overlapping 2-grams (e.g. 保溫+溫箱+箱裡 -> 1 cluster) so one 3-4 char word isn't counted as 3 clusters."""
    items = sorted(shared)
    clusters: List[str] = []
    used_chars: set = set()
    for bg in items:
        if bg[0] in used_chars or bg[1] in used_chars:
            used_chars.add(bg[0])
            used_chars.add(bg[1])
            continue
        clusters.append(bg)
        used_chars.add(bg[0])
        used_chars.add(bg[1])
    return clusters


@register_rule("novel", "N-R3-RESTATE", "章內換句重述候選（以章內稀有實體與屬性共現比例偵測，不限字面 n-gram）")
def check_r3_restate(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        n = len(paras)
        if n < 3:
            continue
        p_units: List[set] = []
        df: Counter = Counter()
        try:
            _rs_names, _ = _bible_names_and_items(ctx)
        except Exception:
            _rs_names = []
        _rs_date_re = re.compile(r"[0-9一二三四五六七八九十]+月[0-9一二三四五六七八九十初廿]+[日號]|(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨|今天|昨天|前天|明天|隔天|點頭|搖頭|開口|轉身|抬頭|低頭|說道|問道|笑道)")
        for p in paras:
            if len(p) < 16 or re.fullmatch(r"[\s\*＊\-—_─]+", p):
                p_units.append(set())
                continue
            _p_clean = _rs_date_re.sub("，", p)
            for _rn in _rs_names:
                if len(_rn) >= 2 and _rn in _p_clean:
                    _p_clean = _p_clean.replace(_rn, "，")
            u = set(_extract_content_units(_p_clean))
            p_units.append(u)
            for tok in u:
                df[tok] += 1

        max_df = max(4, int(n * 0.45))
        rare_units = [{t for t in u if 2 <= df[t] <= max_df} for u in p_units]

        candidates: List[Tuple[float, int, int, List[str], float]] = []
        for i in range(n):
            if len(rare_units[i]) < 2:
                continue
            # Round 10: widen window beyond 5..12 paragraphs (up to 34 paragraphs) while suppressing adjacent dialogue/action continuation noise.
            for j in range(i + 1, min(n, i + 35)):
                if len(rare_units[j]) < 2:
                    continue
                if jaccard(shingles(paras[i], 4), shingles(paras[j], 4)) >= 0.75:
                    continue
                shared = rare_units[i] & rare_units[j]
                if len(shared) < 3:
                    continue
                clusters = _distinct_shared_units(shared)
                min_len = max(1, min(len(rare_units[i]), len(rare_units[j])))
                ratio = len(shared) / min_len
                dist = j - i
                has_cue = bool(_REDISCOVERY_CUE.search(paras[j]))
                # Suppress adjacent normal continuation (e.g. consecutive dialogue/action) unless very strong overlap or rediscovery cue
                if dist <= 2 and not has_cue and ratio < 0.48:
                    continue
                _substantive = [cl for cl in clusters if not re.fullmatch(r"(?:[0-9一二三四五六七八九十]+(?:月|日|號|點|分|天|年)|早上|上午|中午|下午|傍晚|晚上|深夜|凌晨|今天|昨天|明天|隔天|點頭|搖頭|開口|轉身|抬頭|低頭|看著|望著|說道|問道|笑道)", cl)]
                if len(_substantive) < 3:
                    continue
                if (ratio >= 0.44 and len(_substantive) >= 3) or (ratio >= 0.34 and len(_substantive) >= 3 and (dist >= 4 or has_cue)) or (ratio >= 0.28 and len(_substantive) >= 4):
                    score = ratio * 3.0 + len(clusters) * 0.40 + (0.6 if has_cue else 0.0) - 0.01 * dist
                    candidates.append((score, i, j, clusters, ratio))

        candidates.sort(key=lambda x: (-x[0], x[2], x[1]))
        chosen_j: set = set()
        picked = 0
        for score, i, j, clusters, ratio in candidates:
            if j in chosen_j:
                continue
            chosen_j.add(j)
            picked += 1
            pi, pj = i + 1, j + 1
            span = (
                f"前段 Ch{seq} P{pi}: {paras[i][:200]}\n"
                f"後段 Ch{seq} P{pj}: {paras[j][:200]}\n"
                f"共有場景詞素（{len(clusters)} 組，重疊率 {ratio:.0%}，相隔 {j - i} 段）：{'、'.join(clusters[:8])}"
            )
            reqs.append(_mk_req(
                "N-R3-RESTATE", "R3", seq, pj, span=span,
                question=(
                    f"Ch.{seq} P.{pj} 與前段 P.{pi} 共有多組場景實體與狀態詞。"
                    f"請判斷 P.{pj} 是否屬於「換句重述」（反覆描寫前段已交代過的同件事且幾乎沒有推進新情節，或把前文已寫明的事又寫成『發現』）。"
                    "若屬實請回傳 R3 診斷（severity: warning，location 標記在後段）並說明重複了哪段；若後段推進了實質新情節或屬刻意呼應，回傳空 diagnostics。"
                ),
                priority="medium",
                extra={"earlier_para": pi, "shared_units": clusters[:8], "ratio": round(ratio, 3)},
            ))
            if picked >= 4:
                break
    return [], reqs


_TOD_MAP: List[Tuple[re.Pattern, float, float, str]] = [
    (re.compile(r"(?:凌晨|半夜|深夜|子時|丑時)"), 0.0, 4.0, "凌晨/深夜"),
    (re.compile(r"(?:清晨|拂曉|黎明|天剛亮|寅時|卯時)"), 5.0, 7.0, "清晨"),
    (re.compile(r"(?:早上|早晨|上午|辰時|巳時)"), 7.0, 11.0, "早上/上午"),
    (re.compile(r"(?:中午|正午|晌午|午時)"), 11.5, 13.0, "中午"),
    (re.compile(r"(?:午後|下午|未時|申時)"), 13.5, 17.0, "下午"),
    (re.compile(r"(?:傍晚|黃昏|日落|薄暮|酉時)"), 17.0, 18.5, "傍晚"),
    (re.compile(r"(?:入夜|天黑|晚上|夜裡|戌時)"), 19.0, 22.0, "晚上"),
]
_CLOCK_PAT = re.compile(
    r"(早上|上午|中午|下午|傍晚|晚上|凌晨|半夜)?([0-9一二兩三四五六七八九十]{1,2})[點時](?:([0-9一二三四五六七八九十半]{1,3})分?)?"
)
_COUNTDOWN_PAT = re.compile(
    r"(\d+)\s*[日天]\s*(\d+)\s*(?:時|小時)\s*(\d+)\s*分(?:\s*(\d+)\s*秒)?"
)
_FLASHBACK_CUE = re.compile(r"(回憶|想起|那年|從前|以前|幾天前|昨日|昨天|前天|當初|原本)")


def _parse_clock_hour(period: Optional[str], h_raw: str, m_raw: Optional[str]) -> Optional[float]:
    h = _cn_int(h_raw)
    if h is None or h > 24:
        return None
    if period in ("下午", "傍晚", "晚上") and 1 <= h <= 11:
        h += 12
    elif period in ("凌晨", "半夜") and h == 12:
        h = 0
    mins = 0
    if m_raw:
        if m_raw == "半":
            mins = 30
        else:
            mv = _cn_int(m_raw)
            if mv is not None and 0 <= mv < 60:
                mins = mv
    return h + mins / 60.0


def _extract_chapter_time_anchors(c: Dict[str, Any]) -> Dict[str, Any]:
    seq = c["seq"]
    paras = c.get("paragraphs", [])
    dates: List[Tuple[int, str, Tuple[int, int]]] = []
    tods: List[Tuple[int, str, float, float]] = []
    timers: List[Tuple[int, str, int]] = []  # (pi, raw, total_seconds)
    for pi, p in enumerate(paras, start=1):
        # Dates (prefer opening paragraphs or explicit dates)
        dm = _DATE_PAT.search(p)
        if dm:
            mo, dy = _cn_int(dm.group(1)), _cn_int(dm.group(2))
            if mo and dy and 1 <= mo <= 12 and 1 <= dy <= 31:
                dates.append((pi, dm.group(0), (mo, dy)))
        # Explicit clock time (e.g. 晚上九點)
        cm = _CLOCK_PAT.search(p)
        if cm and (cm.group(1) or cm.group(3)):
            hr = _parse_clock_hour(cm.group(1), cm.group(2), cm.group(3))
            if hr is not None:
                tods.append((pi, cm.group(0), hr, hr))
        else:
            # General time-of-day word (prefer opening 3 paragraphs to avoid passing mentions)
            if pi <= 3:
                for pat, hmin, hmax, _lbl in _TOD_MAP:
                    tm = pat.search(p)
                    if tm:
                        tods.append((pi, tm.group(0), hmin, hmax))
                        break
        # Countdown / timer readings
        for cd in _COUNTDOWN_PAT.finditer(p):
            d_v, h_v, m_v = int(cd.group(1)), int(cd.group(2)), int(cd.group(3))
            s_v = int(cd.group(4)) if cd.group(4) else 0
            total_s = ((d_v * 24 + h_v) * 60 + m_v) * 60 + s_v
            timers.append((pi, cd.group(0), total_s))
    return {"seq": seq, "dates": dates, "tods": tods, "timers": timers}


@register_rule("novel", "N-H4-TIMELINE", "跨章時間軸與倒數／時鐘讀數一致性對照")
def check_h4_timeline(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    seen_tl_locs: set = set()
    ext = _try_external_timeline_check(ctx)
    if ext is not None:
        diags.extend(ext[0])
        for r in ext[1]:
            reqs.append(r)
            seen_tl_locs.add(r.location)
    anchors = [_extract_chapter_time_anchors(c) for c in ctx.chapters]
    chap_map = {c["seq"]: c for c in ctx.chapters}

    # Track latest established date & time-of-day across chapters
    cur_date: Optional[Tuple[int, int, str, int, int]] = None  # (mo, dy, raw, seq, pi)
    cur_tod: Optional[Tuple[float, float, str, int, int]] = None  # (hmin, hmax, raw, seq, pi)
    last_timer: Optional[Tuple[int, int, str, int, Optional[Tuple], Optional[Tuple]]] = None
    # (seq, pi, raw, total_s, date_at_timer, tod_at_timer)

    for info in anchors:
        seq = info["seq"]
        c = chap_map[seq]
        paras = c.get("paragraphs", [])

        # Update chapter opening date & tod before checking timers
        if info["dates"]:
            pi_d, raw_d, (mo, dy) = info["dates"][0]
            cur_date = (mo, dy, raw_d, seq, pi_d)
        if info["tods"]:
            pi_t, raw_t, hmin, hmax = info["tods"][0]
            cur_tod = (hmin, hmax, raw_t, seq, pi_t)

        # Check countdown/timer progression vs date/time-of-day progression
        for pi, raw_cd, total_s in info["timers"]:
            # Refresh date/tod if an anchor appears in this chapter before this timer
            for pi_d, raw_d, (mo, dy) in info["dates"]:
                if pi_d <= pi:
                    cur_date = (mo, dy, raw_d, seq, pi_d)
            for pi_t, raw_t, hmin, hmax in info["tods"]:
                if pi_t <= pi:
                    cur_tod = (hmin, hmax, raw_t, seq, pi_t)

            if last_timer is not None and ctx.is_active(seq):
                l_seq, l_pi, l_raw, l_sec, l_date, l_tod = last_timer
                timer_diff_sec = abs(l_sec - total_s)
                wall_min_sec = 0.0
                wall_desc = ""
                if l_date and cur_date and (l_date[0], l_date[1]) != (cur_date[0], cur_date[1]):
                    # Date changed
                    day_delta = (cur_date[0] - l_date[0]) * 30 + (cur_date[1] - l_date[1])
                    if day_delta > 0:
                        wall_min_sec = max(0.0, (day_delta - 1) * 86400 + 28800)
                        wall_desc = f"日期從 Ch.{l_date[3]}「{l_date[2]}」推進至 Ch.{cur_date[3]}「{cur_date[2]}」"
                elif l_tod and cur_tod and (l_tod[3], l_tod[4]) != (cur_tod[3], cur_tod[4]):
                    # Same day (or unspecified date), time-of-day changed
                    hr_gap_min = cur_tod[0] - l_tod[1]
                    hr_gap_max = cur_tod[1] - l_tod[0]
                    if hr_gap_min >= 1.5:
                        wall_min_sec = hr_gap_min * 3600.0
                        wall_desc = (
                            f"時段從 Ch.{l_tod[3]} P.{l_tod[4]}「{l_tod[2]}」推進至 "
                            f"Ch.{cur_tod[3]} P.{cur_tod[4]}「{cur_tod[2]}」（約 {hr_gap_min:.1f}–{hr_gap_max:.1f} 小時）"
                        )

                # Flag if wall-clock gap and timer elapsed differ by >= 1.5 hours (5400s)
                if wall_min_sec >= 5400.0 and abs(wall_min_sec - timer_diff_sec) >= 5400.0:
                    # Collect timeline excerpts from relevant chapters
                    rel_seqs = sorted({
                        s for s in [
                            l_tod[3] if l_tod else l_seq,
                            l_date[3] if l_date else l_seq,
                            l_seq, seq,
                        ] if s in chap_map
                    })
                    excerpts = []
                    for rs in rel_seqs:
                        rc = chap_map[rs]
                        rp = rc.get("paragraphs", [])
                        if rp:
                            excerpts.append(f"Ch.{rs} P.1: {rp[0][:100]}")
                    excerpts.append(f"前次倒數 Ch.{l_seq} P.{l_pi}: {chap_map[l_seq]['paragraphs'][l_pi - 1][:120]}")
                    excerpts.append(f"本次倒數 Ch.{seq} P.{pi}: {paras[pi - 1][:120]}")
                    span = (
                        f"時間軸對照：{wall_desc}\n"
                        f"倒數／計時變化：「{l_raw}」→「{raw_cd}」（僅經過 {timer_diff_sec // 60} 分 {timer_diff_sec % 60} 秒）\n"
                        + "\n".join(excerpts)
                    )
                    reqs.append(_mk_req(
                        "N-H4-TIMELINE", "H4", seq, pi, span=span,
                        question=(
                            "程式偵測到章首日期／時段推進與故事內倒數／計時器的經過時間差距甚大。"
                            "請檢視前後章時間標記，判斷兩者是否存在時間軸矛盾（或缺少中間數小時的過渡交代）。"
                            "若確為時間軸矛盾，請回傳 H4 診斷（severity: warning，附本次倒數短引錨與前後章證據）；若屬合理跳躍或不同計時器，回傳空 diagnostics。"
                        ),
                        priority="high",
                        extra={"timer_diff_sec": timer_diff_sec, "wall_min_sec": wall_min_sec},
                    ))
            last_timer = (seq, pi, raw_cd, total_s, cur_date, cur_tod)

    # Deduplicate by normalized (seq, para) key in case both external timeline plugin and built-in timer flagged the same anchor
    dedup_reqs: List[AIRequest] = []
    loc_seen: set = set()
    for r in reqs:
        m = re.search(r"(?:Ch\.?\s*)?(\d+)(?:\s*[:\s]?\s*P\.?\s*(\d+))?", r.location or "")
        key = (int(m.group(1)), int(m.group(2)) if (m and m.group(2)) else None) if m else (r.location,)
        if key not in loc_seen:
            loc_seen.add(key)
            dedup_reqs.append(r)
    return diags, dedup_reqs


@register_rule("novel", "N-R2-PROSE-SWEEP", "壓縮段落批次 AI 語句快篩（可選，用於捕捉非固定樣式的低嚴重度 R2/R3 語句問題）")
def check_r2_prose_sweep(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    if not getattr(ctx, "prose_sweep", False):
        return [], []
    reqs: List[AIRequest] = []
    batch_char_limit = 1500
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        batch: List[str] = []
        batch_len = 0
        start_pi = 1
        for pi, p in enumerate(paras, start=1):
            if not p.strip() or re.fullmatch(r"[\s\*＊\-—_─]+", p):
                continue
            line = f"P{pi}: {p}"
            if batch and batch_len + len(line) > batch_char_limit:
                reqs.append(_mk_req(
                    "N-R2-PROSE-SWEEP", "R2", seq, start_pi,
                    span=f"Ch.{seq}（{c.get('chapter_title', '')}）P.{start_pi}–P.{pi - 1}\n" + "\n".join(batch),
                    question=(
                        "請快速掃描以上壓縮段落批次，只回報明確的 R2 語句問題（明顯語病／主賓缺漏、錯用量詞、指涉錯位、生硬詞根疊用）"
                        "或 R3 句內同義反覆。請保持高精確率：風格偏好、角色口吻、正常節奏不要報；若全段自然流暢，回傳空 diagnostics。"
                    ),
                    priority="sweep",
                ))
                batch = []
                batch_len = 0
                start_pi = pi
            if not batch:
                start_pi = pi
            batch.append(line)
            batch_len += len(line)
        if batch:
            reqs.append(_mk_req(
                "N-R2-PROSE-SWEEP", "R2", seq, start_pi,
                span=f"Ch.{seq}（{c.get('chapter_title', '')}）P.{start_pi}–P.{len(paras)}\n" + "\n".join(batch),
                question=(
                    "請快速掃描以上壓縮段落批次，只回報明確的 R2 語句問題（明顯語病／主賓缺漏、錯用量詞、指涉錯位、生硬詞根疊用）"
                    "或 R3 句內同義反覆。請保持高精確率：風格偏好、角色口吻、正常節奏不要報；若全段自然流暢，回傳空 diagnostics。"
                ),
                priority="sweep",
            ))
    return [], reqs


# =====================================================================
# Round 6 (v1.2): Wording/Style Module (N-R2-STYLE), Continuity Plugins
# (N-H4-CONTINUITY), Resources Draft Integration, & Unified Chapter-Chunk Packets
# =====================================================================

@register_rule("novel", "N-R2-STYLE", "用語與文風檢核（AI 套話、大陸用語轉台灣本地用語、禁用流行詞、電報壓縮語句）")
def check_r2_style(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    from .style import scan_style_paragraph
    reqs: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", [])
        full_ch = "\n".join(paras)
        for pi, p in enumerate(paras, start=1):
            hits = scan_style_paragraph(p, chapter_text=full_ch)
            if not hits:
                continue
            # Keep high/medium hits, or dialogue low hits when paired with others
            kept = [h for h in hits if h.get("confidence") in ("high", "medium")]
            if not kept:
                continue
            cue_txt = "；".join(f"[{h['category']}] {h['reason']}" for h in kept[:4])
            prio = "high" if any(h["confidence"] == "high" for h in kept) else "medium"
            reqs.append(_mk_req(
                "N-R2-STYLE", "R2", seq, pi,
                span=f"線索：{cue_txt}\n原文：{p}",
                question=(
                    "請依台灣本地用語與反 AI 套話規範判讀以上段落："
                    "確認是否為 AI 套話／空泛口號、大陸用語（若為角色刻意帶大陸口音或物理「質量」等合法語境則豁免）、"
                    "禁用職場行銷流行詞，或電報式箭頭／碎片壓縮。"
                    "若確有違反，回傳 R2 診斷（附短引錨與台灣本地改寫建議）；若屬合法語境則回空 diagnostics。"
                ),
                priority=prio,
                extra={"style_hits": kept, "chapter_seq": seq, "para_idx": pi},
            ))
    return [], reqs


@register_rule("novel", "N-H4-CONTINUITY", "跨章設定帳本與時序圖譜檢核（modules_draft/ledger + modules_draft/retrieval）")
def check_h4_continuity(ctx: NovelContext) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    led = _try_external_ledger_check(ctx)
    if led is not None:
        diags.extend(led[0])
        reqs.extend(led[1])
    ret = _try_external_retrieval_check(ctx)
    if ret is not None:
        diags.extend(ret[0])
        reqs.extend(ret[1])
    # Also scan resources_draft in unified mode (high/medium confidence hits + multi-candidate ref ambiguity)
    import os
    if getattr(ctx, "packet_mode", "legacy") == "unified" or os.environ.get("DIAOLONG_ENABLE_RESOURCES") == "1":
        ext_res = _load_external_resources()
        if ext_res is not None:
            for c in ctx.chapters:
                seq = c["seq"]
                if not ctx.is_active(seq):
                    continue
                for pi, p in enumerate(c.get("paragraphs", []), start=1):
                    if not p.strip():
                        continue
                    try:
                        rhits = ext_res.scan(p)
                    except Exception:
                        continue
                    sig = [
                        h for h in rhits
                        if h.get("confidence") in ("high", "medium")
                        or (h.get("category") == "reference_ambiguity" and len(h.get("candidates") or []) >= 2)
                    ]
                    if sig:
                        desc = "；".join(f"{h.get('category')}:{h.get('text','')}({h.get('message','')})" for h in sig[:3])
                        reqs.append(_mk_req(
                            "N-R2-RESOURCES", "R2", seq, pi,
                            span=f"詞庫線索：{desc}\n原文：{p[:220]}",
                            question="請檢視詞庫標出的量詞／同義重複／關聯詞／錯別字／指代線索，判定是否構成真實語病。",
                            priority="low",
                            extra={"resource_hits": sig[:4], "chapter_seq": seq, "para_idx": pi},
                        ))
    return diags, reqs


_PRECISION_RULE = (
    "不要回報純粹的文字風格偏好。每一筆 R2 或 R3 問題，都必須在說明中寫明具體缺陷的種類，"
    "例如不合文法、指代不清、缺少主詞或其他字詞、錯字贅字、搭配不當而導致誤解，或五段以內及相隔五段以上的原句、近乎原句重複，並指出兩處原文。"
    "如果句子的意思清楚，只是換成另一種寫法會比較順口，或者後文的再次提及帶出了新資訊、不同人物的反應或情節進展，就不要回報。"
    "寫不出具體缺陷的 R2、R3 項目一律刪除。"
    "【排除強制舉證規則】凡是要排除任何候選或疑點（特別是 CONT、TIME、LOGIC、字數核對、說話者歸屬、物品借還、路程與耗時合理性），"
    "都必須引用能直接消解矛盾的具體原文原句（附 Ch.X P.Y）；若沒有原文直接支持，不可僅以「讀者可自行腦補／合理推測／期間可能發生過」為由排除 CONT、TIME 或 LOGIC 問題。"
    "此外，凡是正文用語已直接蘊含當下持有或穿著狀態（例如「身上那件」「手上的」「口袋裡的」），若要排除與同章或前文時間點的矛盾，必須證明該狀態在那一刻確實為真，不可僅因句子沒有另寫『當時正穿著／拿著』而排除。"
    "【逐項排除對照規則】排除任何回指、矛盾、絕對語句或時間線候選時，必須逐項列出前文與本章各自的「主詞、對象、原因／條件、結果／內容、時間範圍」；確認每一項都相容才能排除，不可只核對前半句就忽略後半句，也不可只確認物件相同就忽略規則或結果不同。"
    "【逐句核對全段規則】在排除任何候選或完成某段審稿前，必須逐句核對整個段落的每一個分句，不可只看完候選標出的那一句就跳過同段其餘句子（同段常同時藏有材質、部位稱呼、認知或日期錯誤）。對【硬帳候選】若判定無矛盾，須在回覆中以 checked_items 列出核對過的句子、帳本欄位與原文依據；未核對的硬帳候選會退回重判。"
    "【實質矛盾與合併規則】若前者屬文學對比（非同一對象或期間），或角色已從知情者轉述得知該事件、只是敘述未逐一寫出轉述時的附帶細節，不應回報。同一根本原因造成的多處問題，應合併為一筆回報並列出所有位置。"
)

_HARD_CHECKLIST_ITEM = "(1)硬性錯誤：上方【程式已判定硬性錯誤】不可自行排除，除非引出正文明確倒敘標示句；"

_UNIFIED_CHECKLIST_PROMPT = (
    "【雕龍v1.4整合清單】請讀完整章節原文並檢查："
    + _HARD_CHECKLIST_ITEM
    + "(2)回指查證：逐條比對【回指前文強制查證】與前文原文（物件細節/位置/車型/數量/頁數/年資/書寫工具/住院與事件日期/等級/重複發現）；"
    "(3)跨章設定與連續性(CONT)：姿勢動作銜接、物品收放消耗、未進門卻有室內痕跡、稱謂口吻、設定集與快照衝突；"
    "(4)時間軸(TIME)：日期/星期/時段/相對時間/跨章順序；"
    "(5)重述(R3)：章內（不限五段，含隔十餘段或睡前重複記錄）原句或近乎原句重複，且沒有新增實質觀察或資訊；"
    "(6)語句通順(R2)：不合文法、指代不清、主詞缺漏造成誤讀、漏字、贅字、搭配不當造成語意錯誤、句內邏輯矛盾、錯字與台灣繁體量詞（如「那只」作量詞應為「那隻」）；正常估量說法（如「一個手掌寬」「一口咖啡」）與「不只＋能……的人」等完整主詞句不可誤判為語病；"
    "(7)用語與文風(R2-STYLE)：AI套話、大陸用語(口音/物理質量豁免)、流行詞、電報壓縮；"
    "(8)標示(LABEL)：核對檔頭分級與內容提醒是否符正文。"
    "(9)時間指向：判斷句子矛盾之前，先確認這句寫的是目前場景，還是回憶、倒敘或 flashback 裡的較早時間；回憶中的舊狀態不能直接當成現在的狀態來比對。這個提醒不能用來排除章節順序或日期倒退的硬性錯誤，那類問題必須引用正文中明確的倒敘或時間跳躍原句才能排除。"
    "附location(Ch.X P.Y)與quote_anchor；無問題回空diagnostics。"
)

_HARD_RULE_CODES = {
    "N-H1-ORDER",
    "N-H1-GAP",
    "N-H4-TIMELINE",
    "N-H5-NUM",
    "N-BIBLE-TEXT",
    "N-STATE-INJURY",
    "N-STATE-ITEM",
    "N-STATE-TIME",
    "N-STATE-HANDOFF",
}

_BACKREF_RE = re.compile(
    r"(?:以前|原本|本來|從前|第一次|上次|前一次|前兩次|前三次|前幾次|前兩天|前陣子|這兩天|幾天前|一個月|一年多|兩年|三十年"
    r"|只要[^，。]{1,12}總會|最早|從沒|從未|上星期|上個星期|上週|隔了[^，。]{1,4}天"
    r"|那輛熟悉|黑色休旅車|廂型車|平常[^，。]{0,16}只覺得|那時候|當年|先前|前幾頁|前十幾頁|右上角|右下角|大夜班"
    r"|煉氣[一二三四五六七八九十]層|築基|金丹|住院|住了一個禮拜|心電圖|複診|期限"
    r"|之前說|之前提過|之前講過|剛才說|剛剛說|那天說|那晚說|你說過|他說過|她說過|提過|講過|說過"
    r"|停權|停職|手寫紅紙|那張紅紙|保命簿|巡邏簿|內測名單|那份名單)"
)

_BACKREF_STOP = {
    "以前", "原本", "本來", "從前", "第一次", "上次", "前一次", "前兩次", "前三次", "前兩天", "前陣子",
    "這兩天", "幾天前", "一個月", "一年多", "兩年", "總是", "一直", "最早", "從沒", "從未", "那時候",
    "當年", "先前", "沒有", "不是", "這個", "那個", "什麼", "怎麼", "因為", "所以", "但是", "可是",
    "然後", "已經", "覺得", "看到", "看見", "聽到", "知道", "記得", "自己", "他們", "她們", "我們",
    "一個", "兩個", "三個", "今天", "明天", "昨天", "剛才", "現在", "以後", "之前", "之後", "裡面", "外面",
}


def _parse_req_seq_para(req: AIRequest) -> Tuple[Optional[int], Optional[int]]:
    seq = None
    pi = None
    if isinstance(req.tool_context, dict):
        if req.tool_context.get("chapter_seq") is not None:
            seq = int(req.tool_context["chapter_seq"])
        if req.tool_context.get("para_idx") is not None:
            pi = int(req.tool_context["para_idx"])
    m = re.search(r"Ch\.(\d+)(?:\s*P\.(\d+))?", req.location or "")
    if m:
        if seq is None:
            seq = int(m.group(1))
        if pi is None and m.group(2):
            pi = int(m.group(2))
    return seq, pi


def _compact_cue_summary(req: AIRequest, full: bool = False) -> str:
    code = req.check_code
    tc = req.tool_context or {}
    if code == "N-R2-STYLE" and tc.get("style_hits"):
        parts = [f"{h['category']}:{h['term']}" for h in tc["style_hits"][:4]]
        return f"文風({','.join(parts)})"
    if code == "N-R2-RESOURCES" and tc.get("resource_hits"):
        parts = [f"{h.get('category')}:{h.get('text','')}" for h in tc["resource_hits"][:3]]
        return f"詞庫({','.join(parts)})"
    non_empty_lines = [ln.strip() for ln in (req.span or "").splitlines() if ln.strip()]
    if not non_empty_lines:
        return code
    if not full:
        return f"{code}({non_empty_lines[0][:48]})"
    # Round 10: include comparison text lines (e.g. 前段/後段/前文檢索/此處/對照) so hint items never miss their comparison text.
    picked_lines = [non_empty_lines[0]]
    for ln in non_empty_lines[1:]:
        if any(k in ln for k in ("前段", "後段", "前文", "對照", "此處", "原文", "引文", "相隔", "實際", "歸還", "借走")):
            picked_lines.append(ln)
        elif len(picked_lines) < 2:
            picked_lines.append(ln)
        if len(picked_lines) >= 3:
            break
    joined = " ｜ ".join(picked_lines)
    if len(joined) > 360:
        joined = joined[:357] + "…"
    return f"{code}({joined})"


def _extract_provenance_snippet(req: AIRequest) -> Optional[str]:
    """Pull cross-chapter provenance quotes (Ch.X P.Y) without aggressive truncation."""
    if req.check_code not in ("N-H4-TIMELINE", "N-H4-SAID", "N-RET-GRAPH", "N-R3-RESTATE", "N-H4-RELTIME", "N-H4-PREMATURE", "N-H4-EVENTDATE", "N-LOGIC-REPEAT-QUOTE", "N-CONT-REALIZATION") and not req.check_code.startswith("N-LEDGER"):
        return None
    lines = [ln.strip() for ln in (req.span or "").splitlines() if ln.strip()]
    kept = []
    for ln in lines:
        if ln.startswith("【待審") or ln.startswith("【本章") or ln.startswith("相對時間句"):
            continue
        if any(k in ln for k in ("【前文檢索】", "【時序圖譜警訊】", "【前文出處", "時間軸對照", "倒數／計時變化", "前次", "事件日期帳本", "前文認知變化", "前文同章", "事件原發")):
            kept.append(ln[:220])
    if not kept and lines:
        kept.append(lines[0][:200])
    return " | ".join(kept[:3]) if kept else None


def _distinctive_terms(text: str) -> List[str]:
    """Extract distinctive 2-4 char Chinese content terms for relevance matching."""
    chunks = re.findall(r"[\u4e00-\u9fff]{2,6}", text)
    terms: List[str] = []
    seen = set()
    for ch in chunks:
        if ch in _BACKREF_STOP:
            continue
        if len(ch) <= 4:
            if ch not in seen:
                seen.add(ch)
                terms.append(ch)
        else:
            for sub in (ch[:2], ch[-2:], ch[:3], ch[-3:]):
                if sub not in _BACKREF_STOP and sub not in seen:
                    seen.add(sub)
                    terms.append(sub)
    return terms


def _rule_relevant_to_text(rule_text: str, chunk_text: str) -> bool:
    """Check if a world rule shares at least one distinctive 2+ char content term with chunk_text."""
    terms = _distinctive_terms(rule_text)
    if not terms:
        return False
    return any(t in chunk_text for t in terms[:12])


_RULE_LIKE_RE = re.compile(r"規定|規矩|規則|法則|鐵律|禁令|禁忌|門規|祖制|(?<!顧)(?<!怪)不得|不可|禁止|不能|上限|冷卻|代價|一旦[^。]{0,20}就|凡是|凡[^。]{0,8}者")


def _looks_like_world_rule(text: str) -> bool:
    """Ledger 'world rules' are triggered by words like 不要; keep only sentences that state a rule."""
    return bool(_RULE_LIKE_RE.search(text or ""))


def _chapter_entities(ctx: "NovelContext", chunk_text: str) -> List[str]:
    """Entities (characters, aliases, items, places) of the work that appear in this chapter chunk."""
    ents: List[str] = []
    def _add_e(e: Any) -> None:
        e = str(e or "").strip()
        if len(e) >= 2 and e in chunk_text and e not in ents:
            ents.append(e)
    try:
        names, items = _bible_names_and_items(ctx)
    except Exception:
        names, items = [], []
    for n in names:
        _add_e(n)
    for it in items:
        _add_e(it.get("name"))
        for a in it.get("aliases", []) or []:
            _add_e(a)
    b = getattr(ctx, "bible", None)
    if b:
        for c in b.get("characters", []) or []:
            _add_e(c.get("name"))
    try:
        _, places = _bible_alias_and_places(ctx)
    except Exception:
        places = []
    for pl in places:
        _add_e(pl)
    led = getattr(ctx, "_ledger", None)
    if led is not None:
        for k, v in (getattr(led, "items", {}) or {}).items():
            nm = getattr(v, "canonical", None) or k
            if len(str(nm)) >= 2 and not re.search(r"[的了是在有和與把被讓給他她我你這那]", str(nm)):
                _add_e(nm)
    try:
        from .chapter_state import find_places
        for pl in find_places(chunk_text):
            if len(pl) >= 2 and pl not in ents:
                ents.append(pl)
    except Exception:
        pass
    return ents


def _build_chunk_ledger_provenance(
    ctx: NovelContext,
    seq: int,
    chunk_text: str,
    chunk_reqs: List[AIRequest],
    max_chars: int = 2400,
) -> str:
    """Assemble relevance-selected ledger facts + earlier quotes with Ch.X P.Y provenance (no 160-char truncation)."""
    pieces: List[str] = []
    used = 0

    def _add(line: str) -> None:
        nonlocal used
        line = line.strip()
        if not line or line in pieces:
            return
        if used + len(line) + 1 > max_chars:
            rem = max_chars - used - 1
            if rem >= 40:
                pieces.append(line[:rem - 1] + "…")
                used = max_chars
            return
        pieces.append(line)
        used += len(line) + 1

    # 1. Previous chapter timeline anchor (if available)
    wt = getattr(ctx, "_timeline_result", None)
    if wt is not None and getattr(wt, "points", None):
        prev_pts = [pt for pt in wt.points if getattr(pt, "seq", 999999) < seq]
        if prev_pts:
            lp = prev_pts[-1]
            _add(f"前文時間錨點(Ch.{lp.seq}): {getattr(lp, 'summary', '') or getattr(lp, 'raw', '')}"[:160])

    # 1b. Direct-trigger provenance (event-date, repeat-quote, cognition, reltime) first so it is never crowded out
    for r in chunk_reqs:
        if r.check_code in ("N-H4-FIXED-TRAIT", "N-H4-EVENTDATE", "N-LOGIC-REPEAT-QUOTE", "N-CONT-REALIZATION", "N-H4-RELTIME"):
            prov = _extract_provenance_snippet(r)
            if prov:
                _add(prov)

    # 2. StoryLedger facts relevant to THIS chapter only (never blind Ch.2/Ch.3 dump)
    led = getattr(ctx, "_ledger", None)
    _add("[帳本狀態：已載入]" if led is not None else "[帳本狀態：未載入]")
    if led is not None:
        char_notes = []
        for cname, cstate in list(getattr(led, "characters", {}).items()):
            if cname in chunk_text:
                fs = getattr(cstate, "first_seen", None) or {}
                fch = fs.get("chapter", "?")
                st = getattr(cstate, "status", "alive")
                extra = []
                if st != "alive":
                    extra.append(st)
                if getattr(cstate, "injuries", None):
                    extra.append("傷:" + str(cstate.injuries[-1])[:24])
                char_notes.append(f"{cname}(初Ch.{fch}" + ("," + ",".join(extra) if extra else "") + ")")
                if len(char_notes) >= 6:
                    break
        if char_notes:
            _add("帳本人物: " + "、".join(char_notes))

        for ab_k, ab_v in list(getattr(led, "abilities", {}).items()):
            if any(tok in chunk_text for tok in str(ab_k).split(":") if len(tok) >= 2):
                hist = getattr(ab_v, "history", None) or []
                prev_h = [h for h in hist if isinstance(h, dict) and h.get("chapter", 999999) < seq]
                if prev_h:
                    lh = prev_h[-1]
                    _add(f"帳本能力({ab_k}, Ch.{lh.get('chapter')} P.{lh.get('paragraph')}): {lh.get('raw', '')}｜「{str(lh.get('quote', ''))[:90]}」")

        # World rules: ONLY include when relevant to chunk_text!
        wr_added = 0
        # Round 8: a world rule is attached only when it shares an ENTITY (character, item or place)
        # with the current chapter, not merely a generic word such as 不要.
        wr_entities = _chapter_entities(ctx, chunk_text)
        for wr in list(getattr(led, "world_rules", [])):
            wch = getattr(wr, "chapter", "?")
            rtxt = getattr(wr, "rule", "")
            if (isinstance(wch, int) and wch < seq and wr_entities and _same_work(ctx, wch, seq)
                    and _looks_like_world_rule(rtxt) and any(e in rtxt for e in wr_entities)):
                _add(f"相關世界規則(Ch.{wch} P.{getattr(wr, 'paragraph', '?')}): {rtxt}")
                wr_added += 1
                if wr_added >= 3:
                    break

        # Round 7 fine-grained attribute facts relevant to this chapter
        attrs = getattr(led, "attributes", None) or []
        if attrs:
            chunk_terms = set(_distinctive_terms(chunk_text))
            scored_attrs: List[Tuple[int, Any]] = []
            for af in attrs:
                if af.chapter >= seq:
                    continue
                if not _same_work(ctx, af.chapter, seq):
                    continue
                score = 0
                if af.entity and len(af.entity) >= 2 and af.entity in chunk_text:
                    score += 3
                if af.value and len(af.value) >= 2 and af.value in chunk_text:
                    score += 2
                # Cross-synonym domain boosts (Round 7; tightened in Round 13 to avoid unrelated leaks)
                has_domain_match = False
                if af.entity and len(af.entity) >= 2 and af.entity in chunk_text:
                    has_domain_match = True
                if af.attr_type == "object_detail" and af.entity == "車輛" and any(v in chunk_text for v in ("休旅車", "廂型車", "轎車", "貨車", "那輛")):
                    score += 5
                    has_domain_match = True
                elif af.attr_type == "tenure" and any(v in chunk_text for v in ("大夜班", "年多", "兩年", "一年", "做了", "進這間")):
                    score += 6
                    has_domain_match = True
                elif af.attr_type == "writing_tool" and any(v in chunk_text for v in ("鉛筆", "原子筆", "鋼筆", "毛筆", "便條紙", "筆字", "寫字", "簽名")):
                    score += 5
                    has_domain_match = True
                elif af.attr_type == "event_date" and any(v in chunk_text for v in ("住院", "急診", "心電圖", "複診", "期限", "單人病房")):
                    if any(v in af.quote for v in ("住院", "急診", "心電圖", "複診", "期限", "單人病房")):
                        score += 4
                        has_domain_match = True
                if af.attr_type in ("object_detail", "writing_tool") and not has_domain_match:
                    continue
                af_terms = _distinctive_terms(af.quote)
                overlap = sum(1 for t in af_terms[:10] if t in chunk_terms)
                score += overlap
                if score >= 4:
                    scored_attrs.append((score, af))
            scored_attrs.sort(key=lambda x: (-x[0], x[1].chapter))
            seen_attr_loc = set()
            attr_added = 0
            for _, af in scored_attrs:
                loc_k = (af.chapter, af.paragraph)
                if loc_k in seen_attr_loc or _is_metadata_para(af.quote):
                    continue
                seen_attr_loc.add(loc_k)
                _add(f"帳本屬性[{af.attr_type}](Ch.{af.chapter} P.{af.paragraph}): {af.value}｜「{af.quote[:140]}」")
                attr_added += 1
                if attr_added >= 5:
                    break
        # Round 13: attach earliest fixed traits for locations/items/diagrams mentioned in this chapter (with alias normalization)
        ft_list = getattr(led, "fixed_traits", []) or []
        if ft_list:
            seen_ft: set = set()
            ft_added = 0
            def _ft_rank(x: Dict[str, Any]) -> Tuple[int, int, int]:
                v = str(x.get("value", "") or "")
                has_spec = 0 if re.search(r"封面|書皮|尖端|筆尖|尾端|起點|終點|並肩|一次只能|公尺|公分|塑膠皮|布面", v) else 1
                return (has_spec, int(x.get("chapter", 999999) or 999999), int(x.get("paragraph", 0) or 0))
            for ft in sorted(ft_list, key=_ft_rank):
                fch = int(ft.get("chapter", 999999) or 999999)
                if fch >= seq or not _same_work(ctx, fch, seq):
                    continue
                canon = str(ft.get("canonical", "") or "")
                ent = str(ft.get("entity", "") or "")
                ttype = str(ft.get("trait_type", "") or "")
                if (canon, ttype) in seen_ft:
                    continue
                matched = (len(canon) >= 2 and canon in chunk_text) or (len(ent) >= 2 and ent in chunk_text)
                if not matched:
                    continue
                seen_ft.add((canon, ttype))
                _add(f"帳本首次固定特徵[{canon}｜{ttype}](Ch.{fch} P.{ft.get('paragraph')}): {ft.get('value', '')}｜「{str(ft.get('quote', ''))[:150]}」")
                ft_added += 1
                if ft_added >= 6:
                    break

        # Round 13: attach recent cognition-change records when chapter has belief/realization cues
        ce_list = getattr(led, "cognition_events", []) or []
        if ce_list and re.search(r"一直以為|還以為|早就知道|原來|才明白|才知道|終於明白", chunk_text):
            ce_hits = []
            for ce in ce_list:
                cch = int(ce.get("chapter", 999999) or 999999)
                if cch >= seq or not _same_work(ctx, cch, seq):
                    continue
                if ce.get("kind") not in ("revised", "learned"):
                    continue
                ov = [t for t in (ce.get("topic_terms") or []) if len(t) >= 2 and t in chunk_text]
                if len(ov) >= 2 or (ce.get("kind") == "revised" and len(ov) >= 1):
                    ce_hits.append((len(ov) + (3 if ce.get("kind") == "revised" else 0), cch, ce))
            ce_hits.sort(key=lambda x: (-x[1], -x[0]))
            for _, cch, ce in ce_hits[:2]:
                _add(f"帳本認知變化[{ce.get('character', '')}｜{ce.get('kind', '')}](Ch.{cch} P.{ce.get('paragraph')}): 「{str(ce.get('quote', ''))[:160]}」")

        # Round 13: attach relevant event_dates when chapter recalls past dates or relative time
        ed_list = getattr(led, "event_dates", []) or []
        if ed_list and re.search(r"那是|出現前後|那天|那晚|前天|昨天|昨晚|第一封|第二封|第三封|催單函|最終訂單", chunk_text):
            ed_hits = []
            c_terms = set(_distinctive_terms(chunk_text))
            for ed in ed_list:
                ech = int(ed.get("chapter", 999999) or 999999)
                if ech >= seq or not _same_work(ctx, ech, seq):
                    continue
                eq = str(ed.get("quote", "") or "")
                ov = [t for t in _distinctive_terms(eq)[:10] if t in c_terms]
                if len(ov) >= 2:
                    ed_hits.append((len(ov), ech, ed))
            ed_hits.sort(key=lambda x: (-x[0], x[1]))
            seen_ed = set()
            for _, ech, ed in ed_hits:
                k = (ech, ed.get("paragraph"))
                if k in seen_ed:
                    continue
                seen_ed.add(k)
                _add(f"帳本事件日期[{ed.get('phase', 'occurred')}｜{ed.get('date_str', '')}](Ch.{ech} P.{ed.get('paragraph')}): 「{str(ed.get('quote', ''))[:150]}」")
                if len(seen_ed) >= 3:
                    break

        # Round 12: surface relevant documents, past_events, known_facts, item_transfers, event_locations, spatial_relations
        def _r12_attach(items_list: List[Dict[str, Any]], label: str, key_fields: Tuple[str, ...], limit: int = 3) -> None:
            scored_r12: List[Tuple[int, int, Dict[str, Any]]] = []
            for it in items_list:
                ich = int(it.get("chapter", 999999) or 999999)
                if ich >= seq or not _same_work(ctx, ich, seq):
                    continue
                sc = 0
                for kf in key_fields:
                    val = str(it.get(kf, "") or "")
                    if len(val) >= 2 and val in chunk_text:
                        sc += 3
                if sc >= 3:
                    scored_r12.append((sc, -ich, it))
            scored_r12.sort(key=lambda x: (-x[0], x[1]))
            seen_r12 = set()
            added_r12 = 0
            for _, _, it in scored_r12:
                lk = (it.get("chapter"), it.get("paragraph"))
                if lk in seen_r12:
                    continue
                seen_r12.add(lk)
                _add(f"帳本{label}(Ch.{it.get('chapter')} P.{it.get('paragraph')}): 「{str(it.get('quote', ''))[:180]}」")
                added_r12 += 1
                if added_r12 >= limit:
                    break
        _r12_attach(getattr(led, "documents", []) or [], "文件原文", ("doc_name",), limit=3)
        _r12_attach(getattr(led, "past_events", []) or [], "過去行蹤", ("actor", "anchor"), limit=2)
        _r12_attach(getattr(led, "known_facts", []) or [], "角色已知與狀態", ("actor", "kind"), limit=3)
        _r12_attach(getattr(led, "item_transfers", []) or [], "物品歸屬與數量", ("item", "from_actor", "to_actor"), limit=3)
        _r12_attach(getattr(led, "event_locations", []) or [], "事件與轉述地點", ("happened_at", "retold_at"), limit=2)
        _r12_attach(getattr(led, "spatial_relations", []) or [], "場景方位", ("landmark_a",), limit=2)
    else:
        prev_keys = [k for k in ctx.entity_state_timeline.keys() if k < seq]
        if prev_keys:
            st = ctx.entity_state_timeline[max(prev_keys)]
            rel = {k: v for k, v in st.items() if k in chunk_text}
            if rel:
                _add(f"前文狀態(Ch.{max(prev_keys)}): " + json.dumps(rel, ensure_ascii=False)[:180])

    # 3. Provenance quotes carried by ledger/timeline/retrieval/said/restate triggers (untruncated)
    for r in chunk_reqs:
        prov = _extract_provenance_snippet(r)
        if prov:
            _add(prov)

    return "\n".join(pieces)


# Round 8: content-word retrieval for back-references.
_BACKREF_FUNC_WORDS = set(_BACKREF_STOP) | {
    "以前", "原本", "本來", "從前", "第一次", "上次", "當年", "那時候", "先前", "之後", "之前", "名字", "點頭", "搖頭", "寫得", "一個地", "溫箱", "問道", "說道", "開口", "轉身", "抬頭", "低頭", "清清楚楚",
    "時候", "那時", "這時", "當時", "後來", "然後", "於是", "其實", "只是", "還是", "就是",
    "可是", "不過", "如果", "因為", "所以", "雖然", "而且", "或者", "一樣", "這樣", "那樣",
    "什麼", "怎麼", "自己", "我們", "你們", "他們", "她們", "大家", "有人", "沒人",
    "知道", "覺得", "看到", "看見", "聽到", "記得", "想起", "想到", "發現", "明白",
    "沒有", "不是", "不會", "不能", "不要", "可以", "應該", "已經", "還有", "只有",
    "一個", "一些", "一下", "一點", "一直", "一起", "一樣", "一次", "這裡", "那裡",
    "起來", "出來", "下來", "上去", "過去", "回來", "過來", "進去", "出去",
    "東西", "事情", "地方", "樣子", "聲音", "時候", "現在", "今天", "昨天", "明天",
    # Round 10: drop high-frequency filler words that cause unrelated backref hits
    "一口", "機器", "走道", "旁邊", "裡面", "外面", "上面", "下面", "前面", "後面",
    "開始", "繼續", "準備", "以為", "聽見", "嘆氣", "口氣", "一句", "一聲", "一步",
}
_BACKREF_FUNC_CHARS = set("的了是在有和與把被讓給對就也都還又再才只這那我你他她牠它們上下裡外前後中之其而或但並且很更最會能要想說看著過個些什怎為因所以不沒")


_PARA_MARKER_RE = re.compile(r"^\s*\[P\d+\]\s*")


def _strip_para_marker(t: str) -> str:
    return _PARA_MARKER_RE.sub("", t or "")


def _is_metadata_para(t: str) -> bool:
    s = (t or "").strip()
    return s.startswith("- slug") or s.startswith("- manifest seq") or "manifest seq：" in s[:80]


def _backref_content_terms(sentence: str, names: Optional[List[str]] = None) -> List[str]:
    """Content words of a back-referencing sentence: known names, numbers, and noun-like runs.

    Function words (以前/上次/當年/那時候...) and runs made only of function characters are dropped,
    so retrieval is driven by names, objects, events and numbers."""
    sentence = _strip_para_marker(sentence or "")
    text = _BACKREF_RE.sub("，", sentence)
    terms: List[str] = []

    def _push(t: str) -> None:
        t = t.strip()
        if len(t) >= 2 and t not in _BACKREF_FUNC_WORDS and t not in terms:
            terms.append(t)

    for n in names or []:
        if n and len(n) >= 2 and n in sentence:
            _push(n)
    for m in re.finditer(r"\d+(?:[.:：]\d+)?|[一二兩三四五六七八九十百千萬]+(?:年|月|日|天|層|級|頁|個|次|歲|點|分)", sentence or ""):
        _push(m.group(0))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        # split runs on function characters to approximate word boundaries
        parts = [x for x in re.split("[" + "".join(sorted(_BACKREF_FUNC_CHARS)) + "]+", run) if x]
        for part in parts:
            if part in _BACKREF_FUNC_WORDS:
                continue
            # Round 10: keep clean 2..6 char runs; avoid arbitrary 2-char slicing that creates broken fragments like 「器拍」「音帶」「伯家」.
            if 2 <= len(part) <= 6:
                _push(part)
    return terms


_BACKREF_GENERIC_ACTIONS = {
    "回到家", "回到", "回家", "出門", "吃飯", "睡覺", "起床", "上班", "下班",
    "走進", "走出", "坐下", "站起", "拿起", "放下", "打開", "關上", "拿出來", "看一眼",
}


def _content_overlap(terms: List[str], hit_text: str) -> List[str]:
    ht = hit_text or ""
    out: List[str] = []
    for t in terms:
        if not t or t not in ht:
            continue
        if re.fullmatch(r"[0-9一二兩三四五六七八九十百千萬]+(?:年|月|日|天|層|級|頁|個|次|歲|點|分)", t):
            if not re.search(r"(?<![0-9一二兩三四五六七八九十百千初廿月第])" + re.escape(t), ht):
                continue
        out.append(t)
    return out


_SLUG_RE = re.compile(r"slug[：:]\s*([A-Za-z0-9_\-]+)")
_TITLE_WORK_RE = re.compile(r"《([^》]+)》")


def _chapter_work_key(c: Dict[str, Any]) -> str:
    """Work identity of a chapter (slug, else 《title》), so multi-work windows never mix evidence across works."""
    if c.get("slug"):
        return str(c["slug"])
    for p in (c.get("paragraphs") or [])[:3]:
        m = _SLUG_RE.search(p or "")
        if m:
            return m.group(1)
    m = _TITLE_WORK_RE.search(c.get("chapter_title", "") or "")
    if m:
        return m.group(1)
    # Continuity windows name files <work-slug>_<position>.md and put no slug in the text.
    src = str(c.get("source_name", "") or "")
    m = re.match(r"^(.+)_\d+$", Path(src).stem)
    if m:
        return m.group(1)
    return str(c.get("work_title", "") or "")


def _work_key_map(ctx: "NovelContext") -> Dict[int, str]:
    cached = getattr(ctx, "_work_keys", None)
    if cached is None:
        cached = {c["seq"]: _chapter_work_key(c) for c in ctx.chapters}
        ctx._work_keys = cached
    return cached


def _same_work(ctx: "NovelContext", seq_a: Any, seq_b: Any) -> bool:
    try:
        km = _work_key_map(ctx)
        a, b = km.get(int(seq_a)), km.get(int(seq_b))
    except Exception:
        return True
    if not a or not b:
        return True
    return a == b


def _build_backref_verification_block(
    ctx: NovelContext,
    seq: int,
    ch_paras: List[Tuple[int, str]],
    max_chars: int = 2400,
) -> str:
    """Mandatory verification of back-reference phrases, retrieving earlier quotes by CONTENT words.

    Round 8: the query is built from names, objects, events and numbers of the sentence (not the
    back-reference function word), retrieval uses BM25 plus vectors when the vector index is on,
    quotes without content overlap are dropped, and at most the top 3 relevant quotes are attached."""
    idx = getattr(ctx, "_ledger_index", None)
    if idx is None:
        return ""
    try:
        names, _items = _bible_names_and_items(ctx)
    except Exception:
        names = []
    lines: List[str] = []
    omitted_entries: List[str] = []
    used = 0

    for pi, p in ch_paras:
        if _is_metadata_para(p):
            continue
        m = _BACKREF_RE.search(p)
        if not m:
            continue
        trig = m.group(0)
        # Round 10: skip generic non-verifiable "以前" phrases like 霧來以前 / 以前的東西 / 以前店裡
        if trig == "以前" and re.search(r"(?:霧來|下班|天亮|天黑|出事|離開|畢業|那|這|很|之|以)以前|以前(?:的(?:東西|事|人|樣子|店|學校|家|日子)|店裡|學校)", p):
            continue
        # sentence containing the trigger
        sent = p
        for s_ in re.split(r"(?<=[。！？])", p):
            if trig in s_:
                sent = s_
                break
        terms = _backref_content_terms(p if len(p) <= 160 else sent, names)
        if not terms:
            entry = f"- P{pi}「{trig}」→ 這句沒有可用來檢索的實詞，請自行用 find_mentions 查前文。"
            if used + len(entry) + 1 <= max_chars:
                lines.append(entry)
                used += len(entry) + 1
            continue
        query = " ".join(terms[:14])
        try:
            hits = idx.retrieve_related(query, before_seq=seq, before_para=0, top_k=12)
        except Exception:
            hits = []
        scored = []
        for h in hits:
            htext = getattr(h, "text", "") or ""
            if _is_metadata_para(htext):
                continue
            hch_ = getattr(h, "chapter", getattr(h, "chapter_seq", None))
            # Round 10: never include the same chapter's own paragraphs or later chapters in backref verification
            if hch_ is not None:
                try:
                    if int(hch_) >= int(seq):
                        continue
                except Exception:
                    pass
                if not _same_work(ctx, hch_, seq):
                    continue
            htext_clean = _strip_para_marker(htext)
            ov = _content_overlap(terms, htext_clean)
            if not ov or all(re.fullmatch(r"[\d.:：]+", t) for t in ov):
                continue
            # sharing only a character name or generic daily action (e.g. 回到家) is not content overlap
            if all((t in names or t in _BACKREF_GENERIC_ACTIONS) for t in ov):
                continue
            name_bonus = sum(2 for n in names if n and n in ov)
            scored.append((len(ov) + name_bonus, float(getattr(h, "score", 0.0) or 0.0), h, ov))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        hit_strs = []
        seen_local = set()
        for _, _, h, ov in scored:
            hch = getattr(h, "chapter", getattr(h, "chapter_seq", "?"))
            hpi = getattr(h, "paragraph", getattr(h, "para_idx", "?"))
            if (hch, hpi) in seen_local:
                continue
            seen_local.add((hch, hpi))
            raw_h = _strip_para_marker(h.text or "")
            if len(raw_h) > 260:
                cut = max(raw_h.rfind("。", 0, 260), raw_h.rfind("！", 0, 260), raw_h.rfind("？", 0, 260))
                raw_h = raw_h[:cut + 1] if cut >= 80 else (raw_h[:257] + "…")
            hit_strs.append(f"Ch.{hch} P.{hpi}（共同實詞：{'、'.join(ov[:4])}）「{raw_h}」")
            if len(hit_strs) >= 3:
                break
        if hit_strs:
            entry = f"- P{pi}「{trig}」（檢索實詞：{'、'.join(terms[:6])}）→ " + "；".join(hit_strs)
        else:
            entry = f"- P{pi}「{trig}」（檢索實詞：{'、'.join(terms[:6])}）→ 前文沒有找到含相同實詞的段落，請用 find_mentions 再查一次，不要拿只共用虛詞的段落當依據。"
        if not hit_strs and re.search(r"之前說|之前提過|之前講過|剛才說|剛剛說|那天說|那晚說|你說過|他說過|她說過|提過|講過|說過", trig):
            _sp_hits: List[Tuple[int, int, int, str]] = []
            _p_names = [n for n in names if len(n) >= 2 and n in p]
            for _oc in reversed([x for x in ctx.chapters if x["seq"] < seq and _same_work(ctx, x["seq"], seq)]):
                _ops = _oc.get("paragraphs", [])
                for _opi, _op in enumerate(_ops, start=1):
                    if "「" not in _op:
                        continue
                    _ov2 = [t for t in terms if t in _op and t not in _BACKREF_FUNC_WORDS]
                    _sp_ov = [n for n in _p_names if n in _op]
                    if _ov2 or _sp_ov:
                        _ctx_prev = _ops[_opi - 2][:80] if _opi >= 2 else ""
                        _snip = (f"[前段]{_ctx_prev} / " if _ctx_prev else "") + _op[:180]
                        _sp_hits.append((len(_ov2) * 2 + len(_sp_ov), _oc["seq"], _opi, _snip))
                        if len(_sp_hits) >= 6:
                            break
                if len(_sp_hits) >= 6:
                    break
            _sp_hits.sort(key=lambda x: (-x[0], -x[1], -x[2]))
            if _sp_hits:
                _top_sp = [f"Ch.{hch} P.{hpi}「{sn}」" for _, hch, hpi, sn in _sp_hits[:2]]
                entry = f"- P{pi}「{trig}」（轉述近期對話回查）→ " + "；".join(_top_sp)
        if used + len(entry) + 1 > max_chars or len(lines) >= 10:
            omitted_entries.append(f"P{pi}「{trig}」")
            continue
        lines.append(entry)
        used += len(entry) + 1

    if omitted_entries:
        lines.append(f"（尚有 {len(omitted_entries)} 筆回指候選因長度上限省略：{'、'.join(omitted_entries[:8])}）")
    return "\n".join(lines)



def _order_paras(c: Dict[str, Any]) -> List[str]:
    return [p.strip() for p in (c.get("paragraphs") or []) if p and p.strip() and not _is_metadata_para(p.strip())]


def _order_edges(c: Dict[str, Any]) -> Tuple[str, str]:
    ps = _order_paras(c)
    return (ps[0], ps[-1]) if ps else ("", "")


def _dialogue_pieces(text: str) -> List[str]:
    out = []
    for q in re.findall(r"「([^「」]{4,})」", text or ""):
        for part in re.split(r"[，。！？；、…]", q):
            part = part.strip()
            if len(part) >= 5 and part not in out:
                out.append(part)
    return out


def _order_evidence(ctx: "NovelContext", seq: int) -> str:
    """Show adjacent chapters and any chapter boundary that continues the same dialogue out of order."""
    cache = getattr(ctx, "_order_dialogue_index", None)
    if cache is None:
        cache = {}
        for c in ctx.chapters:
            ps = _order_paras(c)
            head = "\n".join(ps[:2])
            tail = "\n".join(ps[-2:])
            cache[c["seq"]] = (head, tail, _dialogue_pieces(head), _dialogue_pieces(tail))
        ctx._order_dialogue_index = cache
    by = {c["seq"]: c for c in ctx.chapters}
    c = by.get(seq)
    if c is None:
        return ""
    same = [x for x in ctx.chapters if _same_work(ctx, x["seq"], seq)]
    idx = next(i for i, x in enumerate(same) if x["seq"] == seq)
    lines = []
    if idx > 0:
        prev = same[idx - 1]
        lines.append(f"閱讀順序上的前一章 Ch.{prev['seq']} 結尾：「{_order_edges(prev)[1][-120:]}」")
    if idx + 1 < len(same):
        nxt = same[idx + 1]
        lines.append(f"閱讀順序上的下一章 Ch.{nxt['seq']} 開頭：「{_order_edges(nxt)[0][:120]}」")

    head, tail, head_q, tail_q = cache[seq]
    found = 0
    for x in same:
        xs = x["seq"]
        if xs == seq:
            continue
        xh, xt, xh_q, xt_q = cache[xs]
        hit = next((q for q in tail_q if q in xh), None)
        if hit:
            pos = "前面" if xs < seq else "後面"
            adjacent = abs(next(i for i, y in enumerate(same) if y["seq"] == xs) - idx) == 1
            if not adjacent:
                lines.append(f"對話銜接證據：本章結尾的對話「{hit}」，在排列於本章{pos}的 Ch.{xs} 開頭被直接承接。Ch.{xs} 開頭：「{xh[:140]}」")
                found += 1
        hit2 = next((q for q in xh_q + xt_q if q in head and q in xt), None)
        if hit2:
            adjacent = abs(next(i for i, y in enumerate(same) if y["seq"] == xs) - idx) == 1
            if not adjacent:
                pos = "前面" if xs < seq else "後面"
                lines.append(f"對話銜接證據：本章開頭直接回應排列於本章{pos}的 Ch.{xs} 結尾對話「{hit2}」。Ch.{xs} 結尾：「{xt[-140:]}」")
                found += 1
        if found >= 3:
            break

    st = _opening_stamp(c)
    if st:
        before = None
        after = None
        for x in same:
            if x["seq"] == seq:
                continue
            sx = _opening_stamp(x)
            if not sx or sx[0] != st[0]:
                continue
            if sx[1] <= st[1] and (before is None or sx[1] > before[0][1]):
                before = (sx, x)
            if sx[1] > st[1] and (after is None or sx[1] < after[0][1]):
                after = (sx, x)
        neigh = []
        if before:
            neigh.append(f"故事時間在本章之前的 Ch.{before[1]['seq']}（{before[0][2]}）")
        if after:
            neigh.append(f"故事時間在本章之後的 Ch.{after[1]['seq']}（{after[0][2]}）")
        if neigh:
            lines.append("依故事日期，本章位於" + "與".join(neigh) + "之間。" if len(neigh) == 2 else
                         "依故事日期，最接近本章的是" + neigh[0] + "。")
    return "\n".join("  " + ln for ln in lines)


_ORDER_HARD_RULE = (
    "【章節順序／日期倒退：硬性錯誤，必須回報】"
    "請把「故事內容是否一致」和「目錄的閱讀順序是否正確」分開判斷。"
    "即使把章節依故事日期重排後內容前後相接，仍表示目前的閱讀順序有錯，必須列為 TIME 問題。"
    "只有引用本章標題或本章正文中明確標示倒敘、回憶、補敘或時間跳躍的原句，才能排除這一項，例如「以下是回憶」「時間倒回三天前」「三天後」。"
    "只寫較早的日期、其他章節也有類似倒退，或由判讀者自行推測是補敘，都不能作為排除的理由。"
)


def _build_hard_findings_block(ctx: NovelContext, seq: int) -> str:
    """Hard code findings on this chapter that the judge CANNOT dismiss without a quoted flashback/signpost."""
    rdiags = getattr(ctx, "_rule_diagnostics", None) or []
    hard: List[str] = []
    seen = set()
    order = False
    for d in rdiags:
        code = getattr(d, "code", "")
        if code not in _HARD_RULE_CODES:
            continue
        loc = getattr(d, "location", "")
        m = re.search(r"Ch\.(\d+)", loc)
        if not m or int(m.group(1)) != seq:
            continue
        msg = getattr(d, "message", "")
        key = (code, loc, msg[:40])
        if key in seen:
            continue
        seen.add(key)
        hard.append(f"- [{code} / {getattr(d, 'severity', 'warning')}] {loc}：{msg}")
        if code == "N-H1-ORDER":
            order = True
    for r in getattr(ctx, "_hard_source_requests", None) or []:
        tc = getattr(r, "tool_context", None) or {}
        is_date_back = tc.get("tl_code") == "TL-DATE_BACKWARDS" or (
            getattr(r, "check_code", "") == "N-H4-TIMELINE" and "[時間線候選｜日期倒退]" in (getattr(r, "span", "") or ""))
        if not is_date_back:
            continue
        m = re.search(r"Ch\.(\d+)", getattr(r, "location", "") or "")
        if not m or int(m.group(1)) != seq:
            continue
        key = ("date_backwards", r.location)
        if key in seen:
            continue
        seen.add(key)
        detail = [ln.strip() for ln in (r.span or "").splitlines() if ln.strip()]
        detail = [ln for ln in detail[1:] if not ln.startswith("請判斷：")]
        prev_seq = (tc.get("detail") or {}).get("prev_seq")
        if prev_seq is not None and not _same_work(ctx, prev_seq, seq):
            continue
        prefix = f"前文場景在 Ch.{prev_seq}。" if prev_seq is not None and prev_seq != seq else ""
        cleaned = "。".join(ln.rstrip("。") for ln in detail)
        hard.append(f"- [N-H4-TIMELINE / error] {r.location}：日期倒退。{prefix}此處的場景日期早於前文場景。" + (cleaned + "。" if cleaned else ""))
        order = True
    for d in rdiags:
        if getattr(d, "code", "") == "N-STATE-TIME":
            m = re.search(r"Ch\.(\d+)", getattr(d, "location", "") or "")
            if m and int(m.group(1)) == seq and ("倒退" in d.message or "早於" in d.message):
                order = True
    if not hard:
        return ""
    if order:
        ev = _order_evidence(ctx, seq)
        if ev and any("[N-H1-ORDER" in h for h in hard):
            hard.append("  章節銜接證據：\n" + ev)
        hard.insert(0, _ORDER_HARD_RULE)
    return (
        "【程式已判定硬性錯誤（不可自行排除；除非正文有明確倒敘／回溯標示，且須原文引出該標示句）】\n"
        + "\n".join(hard)
    )


def _format_chapter_meta_header(c: Dict[str, Any]) -> str:
    """Include chapter metadata (chapter_no, rating, warnings) so LABEL mismatches are always visible."""
    seq = c["seq"]
    title = c.get("chapter_title", "")
    cno = c.get("chapter_no")
    parts = [f"Ch.{seq}（{title}）"]
    if cno is not None and str(cno) != str(seq):
        parts.append(f"章號:{cno}")
    rating = (c.get("rating") or "").strip()
    warnings = (c.get("warnings") or c.get("content_warnings") or "").strip()
    if rating:
        parts.append(f"分級:{rating}")
    if warnings:
        parts.append(f"內容提醒:{warnings}")
    return "｜".join(parts)


_FMT_CODES = {"N-R2-MD", "N-ARTIFACT", "N-FMT-PUNCT"}
_MD_SEPARATOR_RE = re.compile(r"\s*(?:-{3,}|\*{3,}|_{3,}|─{3,})\s*")
_MD_BOLD_RE = re.compile(r"\*\*[^*]+\*\*")
_MD_HEADING_RE = re.compile(r"#{1,6}\s+\S")


def _fmt_mark(p: str, allow_bold_sys_panel: bool = False) -> str:
    """Mark raw Markdown residue so the judge can see it (round 8; round 11 learned panel bold)."""
    s = p.strip()
    tags = []
    if _MD_SEPARATOR_RE.fullmatch(s):
        tags.append("單獨成段的分隔線")
    bold_src = _BOLD_SYS_PANEL_RE.sub("", s) if allow_bold_sys_panel else s
    if _MD_BOLD_RE.search(bold_src):
        tags.append("粗體記號 **")
    if _MD_HEADING_RE.match(s):
        tags.append("行首 # 標題記號")
    if not tags:
        return p
    return f"〔Markdown 殘留：{'、'.join(tags)}〕{p}"


def _chapter_fmt_findings(ctx: "NovelContext", seq: int, p_start: int, p_end: int) -> List[Any]:
    out = []
    for d in getattr(ctx, "_rule_diagnostics", None) or []:
        if getattr(d, "code", "") not in _FMT_CODES:
            continue
        if d.code == "N-ARTIFACT" and "Markdown" not in (getattr(d, "message", "") or ""):
            continue
        m = re.search(r"Ch\.(\d+)(?:\s*P\.(\d+))?", getattr(d, "location", "") or "")
        if not m or int(m.group(1)) != seq:
            continue
        if m.group(2) and not (p_start <= int(m.group(2)) <= p_end):
            continue
        out.append(d)
    return out


def _checklist_for_packet(has_hard: bool) -> str:
    if not has_hard:
        # No hard-error block in this packet: do not point the judge at a block that is not there.
        txt = _UNIFIED_CHECKLIST_PROMPT.replace(_HARD_CHECKLIST_ITEM, "")
        for a, b in (("(2)", "(1)"), ("(3)", "(2)"), ("(4)", "(3)"), ("(5)", "(4)"),
                     ("(6)", "(5)"), ("(7)", "(6)"), ("(8)", "(7)")):
            txt = txt.replace(a, b)
    else:
        txt = _UNIFIED_CHECKLIST_PROMPT
    return txt + _PRECISION_RULE


SOFT_RULE_CODES = {
    "N-R2-FLUENCY", "N-R2-STYLE", "N-R2-TERM", "N-R2-PROSE-SWEEP",
    "N-R3-RESTATE", "N-R3-SYNONYM", "N-R3-PAD", "N-R3-LEN",
    "N-SENSE", "N-DIALOG",
}


def classify_candidate_queue(check_code: str) -> str:
    """V14 dual-queue classifier: hard (cross-chapter/fact/time contradictions) vs soft (style/repetition)."""
    return "soft" if check_code in SOFT_RULE_CODES else "hard"


def _novel_build_unified_packets(
    self: NovelContext,
    raw_reqs: List[AIRequest],
    token_budget: Optional[int] = None,
) -> Tuple[List[AIRequest], Dict[str, Any]]:
    """Round 7: 1 full-chapter packet per active chapter (unless huge) + precise context, no clue truncation."""
    reqs_by_seq: Dict[int, List[Tuple[Optional[int], AIRequest]]] = {}
    for r in raw_reqs:
        if r.check_code == "N-R2-PROSE-SWEEP":
            continue
        seq, pi = _parse_req_seq_para(r)
        if seq is None:
            continue
        if not self.is_active(seq):
            continue
        reqs_by_seq.setdefault(seq, []).append((pi, r))

    active_chaps = [c for c in self.chapters if self.is_active(c["seq"])]
    if not active_chaps:
        return [], {"depth_mode": "full", "uncovered_spans": []}

    chunk_limit = max(800, int(getattr(self, "chunk_char_limit", 12000)))
    blind_stage = getattr(self, "blind_stage", None)

    def _assemble(depth_mode: str) -> Tuple[List[AIRequest], List[str]]:
        packets: List[AIRequest] = []
        uncovered_spans: List[str] = []
        prov_cap = 1400 if depth_mode == "full" else (650 if depth_mode == "compressed" else 320)
        backref_cap = 1150 if depth_mode == "full" else (550 if depth_mode == "compressed" else 250)
        cue_cap = 360 if depth_mode == "full" else 220

        for c in active_chaps:
            seq = c["seq"]
            meta_hdr = _format_chapter_meta_header(c)
            paras = c.get("paragraphs", [])
            non_empty = [
                (pi, p.strip())
                for pi, p in enumerate(paras, start=1)
                if p.strip()
            ]
            if not non_empty:
                packets.append(AIRequest(
                    request_id=f"N-UNIFIED-Ch{seq}-C1",
                    check_code="N-UNIFIED-CHUNK",
                    checklist_code="ALL",
                    module="novel",
                    priority="medium",
                    location=f"Ch.{seq}",
                    span=f"【章節】{meta_hdr} 無有效正文段落",
                    question=_checklist_for_packet(False),
                    tool_context={"chapter_seq": seq, "chunk_index": 1, "depth_mode": depth_mode},
                    allowed_tools=["find_mentions", "chapter_stats", "entity_state_at", "verify_quote"],
                ))
                continue

            chunks: List[List[Tuple[int, str]]] = []
            cur: List[Tuple[int, str]] = []
            cur_len = 0
            for pi, p in non_empty:
                if cur and cur_len + len(p) + 6 > chunk_limit:
                    chunks.append(cur)
                    cur = []
                    cur_len = 0
                cur.append((pi, p))
                cur_len += len(p) + 6
            if cur:
                chunks.append(cur)

            chap_reqs = reqs_by_seq.get(seq, [])
            hard_block = "" if blind_stage == 1 else _build_hard_findings_block(self, seq)

            for ci, ch_paras in enumerate(chunks, start=1):
                p_start = ch_paras[0][0]
                p_end = ch_paras[-1][0]
                chunk_reqs: List[AIRequest] = []
                hard_chunk_reqs: List[AIRequest] = []
                soft_chunk_reqs: List[AIRequest] = []
                flagged_pis: set = set()
                hard_cues_by_pi: Dict[int, List[str]] = {}
                soft_cues_by_pi: Dict[int, List[str]] = {}
                required_hard_checks: List[Dict[str, Any]] = []
                for r_pi, r in chap_reqs:
                    if (r_pi is None and ci == 1) or (r_pi is not None and p_start <= r_pi <= p_end):
                        chunk_reqs.append(r)
                        key_pi = r_pi if r_pi is not None else p_start
                        flagged_pis.add(key_pi)
                        q_kind = classify_candidate_queue(r.check_code)
                        c_sum = _compact_cue_summary(r, full=(depth_mode == "full"))
                        if q_kind == "hard":
                            hard_chunk_reqs.append(r)
                            lst = hard_cues_by_pi.setdefault(key_pi, [])
                            if c_sum not in lst:
                                lst.append(c_sum)
                            required_hard_checks.append({
                                "id": f"{r.check_code}@Ch.{seq}P.{key_pi}",
                                "code": r.check_code,
                                "para": key_pi,
                                "summary": c_sum[:120],
                            })
                        else:
                            soft_chunk_reqs.append(r)
                            lst = soft_cues_by_pi.setdefault(key_pi, [])
                            if c_sum not in lst:
                                lst.append(c_sum)

                allow_bold_panel = _work_uses_bold_system_panels(self, seq)
                body_lines: List[str] = []
                omitted_pis: List[int] = []
                for idx_in_chunk, (pi, p) in enumerate(ch_paras):
                    is_edge = (idx_in_chunk == 0 or idx_in_chunk == len(ch_paras) - 1)
                    is_near_flag = any(abs(pi - fp) <= 1 for fp in flagged_pis)
                    mp = _fmt_mark(p, allow_bold_sys_panel=allow_bold_panel)
                    if depth_mode == "full":
                        body_lines.append(f"P{pi}: {mp}")
                    elif depth_mode == "compressed":
                        if pi in flagged_pis or is_near_flag or is_edge or mp != p:
                            body_lines.append(f"P{pi}: {mp}")
                        else:
                            body_lines.append(f"P{pi}: {p[:42]}…")
                            omitted_pis.append(pi)
                    else:
                        if pi in flagged_pis or is_edge or mp != p:
                            body_lines.append(f"P{pi}: {mp}")
                        else:
                            omitted_pis.append(pi)

                if omitted_pis:
                    uncovered_spans.append(f"Ch.{seq} P.{min(omitted_pis)}–P.{max(omitted_pis)} ({depth_mode}, {len(omitted_pis)}段壓縮/略過)")

                raw_chunk_text = "\n".join(p for _, p in ch_paras)
                sections = [f"【章節】{meta_hdr}｜P.{p_start}–P.{p_end}"]
                if blind_stage != 1 and ci == 1 and _ORDER_HARD_RULE in hard_block:
                    sections.append("【本章硬性要求】本章有章節順序或日期倒退的硬性錯誤。除非引用本章正文或標題中明確的倒敘或時間跳躍原句，否則必須回報。")

                if blind_stage != 1:
                    if hard_block and ci == 1:
                        sections.append(hard_block)
                    backref_block = _build_backref_verification_block(self, seq, ch_paras, max_chars=backref_cap)
                    if backref_block:
                        sections.append(f"【回指前文強制查證（請逐條比對原文）】\n{backref_block}")
                    prov_block = _build_chunk_ledger_provenance(self, seq, raw_chunk_text, chunk_reqs, max_chars=prov_cap)
                    if prov_block:
                        sections.append(f"【帳本與前文出處（依本章相關性挑選）】\n{prov_block}")
                    bible_block = _build_chunk_bible_and_state_block(self, seq, raw_chunk_text, depth_mode)
                    if bible_block:
                        sections.append(bible_block)
                    # V14 Dual-Queue Rendering: Hard queue gets full dedicated budget; Soft queue is compressed and capped independently
                    prescan_parts: List[str] = []
                    hard_lines = []
                    for kpi in sorted(hard_cues_by_pi.keys()):
                        hard_lines.append(f"P{kpi}: " + "; ".join(hard_cues_by_pi[kpi]))
                    if hard_lines:
                        prescan_parts.append("[硬帳候選（高優先，必查）]\n" + "\n".join(hard_lines))
                    soft_cap = 3200 if depth_mode == "full" else 220
                    soft_max_items = 20 if depth_mode == "full" else 4
                    soft_lines = []
                    soft_kept_count = 0
                    soft_total_count = sum(len(v) for v in soft_cues_by_pi.values())
                    soft_used = 0
                    for kpi in sorted(soft_cues_by_pi.keys()):
                        dedup_soft = soft_cues_by_pi[kpi][:2]
                        ln = f"P{kpi}: " + "; ".join(dedup_soft)
                        if (soft_used + len(ln) + 1 > soft_cap or soft_kept_count >= soft_max_items) and soft_lines:
                            break
                        soft_lines.append(ln)
                        soft_used += len(ln) + 1
                        soft_kept_count += len(dedup_soft)
                    soft_omitted = max(0, soft_total_count - soft_kept_count)
                    if soft_lines:
                        if soft_omitted:
                            soft_lines.append(f"（軟帳另已壓縮略過 {soft_omitted} 條重複／文風提示，不影響硬帳預算。）")
                        prescan_parts.append("[軟帳提示（文風／重複，抽樣參考）]\n" + "\n".join(soft_lines))
                    if prescan_parts:
                        sections.append("【程式預掃線索】\n" + "\n".join(prescan_parts))

                fmt_findings = _chapter_fmt_findings(self, seq, p_start, p_end)
                if fmt_findings:
                    sections.append(
                        "【程式格式檢查（FMT，程式直接判定，已直接列入 lint 結果，不需要 AI 再判斷）】\n"
                        + "\n".join(f"- [{d.code}] {d.location}：{d.message}" for d in fmt_findings)
                    )
                if blind_stage != 1:
                    list_block = _build_canonical_list_block(self, seq, raw_chunk_text)
                    alias_block = _roster_alias_block(self, seq, raw_chunk_text)
                    if alias_block:
                        if not list_block:
                            list_block = alias_block
                        else:
                            # Add the alias result only when it points to a different original passage.
                            import re as _re
                            origins = _re.findall(r"最初記載內容的原文，Ch\.(\d+) P\.(\d+)", alias_block)
                            if not any(f"Ch.{a} P.{b}" in list_block for a, b in origins):
                                list_block += "\n" + alias_block
                    if list_block:
                        sections.append(list_block)
                sections.append("【正文】\n" + "\n".join(body_lines))
                if blind_stage != 1:
                    sections.append(_LANGUAGE_SECTION_NOTE)
                span = "\n".join(sections)

                has_hard_here = bool(hard_block) and ci == 1 and blind_stage != 1
                has_high = any(r.priority == "high" for r in chunk_reqs) or has_hard_here
                packets.append(AIRequest(
                    request_id=f"N-UNIFIED-Ch{seq}-C{ci}",
                    check_code="N-UNIFIED-CHUNK",
                    checklist_code="ALL",
                    module="novel",
                    priority="high" if has_high else "medium",
                    location=f"Ch.{seq} P.{p_start}",
                    span=span,
                    question=_checklist_for_packet(has_hard_here) + (_ORDER_HARD_RULE if has_hard_here and _ORDER_HARD_RULE in hard_block else ""),
                    tool_context={
                        "chapter_seq": seq,
                        "work_key": _work_key_map(self).get(seq, ""),
                        "chunk_index": ci,
                        "p_start": p_start,
                        "p_end": p_end,
                        "depth_mode": depth_mode,
                        "blind_stage": blind_stage,
                        "merged_rule_codes": sorted({r.check_code for r in chunk_reqs}),
                        "merged_candidate_count": len(chunk_reqs),
                        "hard_candidate_count": len(hard_chunk_reqs),
                        "soft_candidate_count": len(soft_chunk_reqs),
                        "required_hard_checks": required_hard_checks,
                    },
                    allowed_tools=["find_mentions", "chapter_stats", "entity_state_at", "verify_quote"],
                ))
        return packets, uncovered_spans

    full_pkts, full_uncov = _assemble("full")
    full_est = sum(max(120, int((len(p.span) + len(p.question)) / 1.4)) for p in full_pkts)
    _q_hard = sum(1 for r in raw_reqs if r.check_code != "N-R2-PROSE-SWEEP" and classify_candidate_queue(r.check_code) == "hard")
    _q_soft = sum(1 for r in raw_reqs if r.check_code != "N-R2-PROSE-SWEEP" and classify_candidate_queue(r.check_code) == "soft")
    _queue_stats = {
        "hard_candidates": _q_hard,
        "soft_candidates": _q_soft,
        "fixed_trait_cancelled_by_state_change": int(getattr(self, "_fixed_trait_cancelled", 0) or 0),
    }
    if token_budget is None or full_est <= token_budget:
        return full_pkts, {"depth_mode": "full", "uncovered_spans": full_uncov, "depth_warning": "", "queue_stats": _queue_stats}

    chosen_mode = "full"
    chosen_packets: List[AIRequest] = full_pkts
    chosen_uncovered: List[str] = full_uncov
    for mode in ("compressed", "flagged_only"):
        pkts, uncov = _assemble(mode)
        est = sum(max(120, int((len(p.span) + len(p.question)) / 1.4)) for p in pkts)
        chosen_mode, chosen_packets, chosen_uncovered = mode, pkts, uncov
        if est <= token_budget:
            break
    warning = (
        f"【警告】token 預算 {token_budget} 不足以容納完整正文（完整正文約需 {full_est} token），"
        f"封包已降級為 {chosen_mode} 模式，部分段落被壓縮或略過。要讓判讀者讀到完整正文，請不要設定 --token-budget，"
        f"或把 --token-budget 提高到 {full_est} 以上。"
    )
    import sys as _sys
    print(warning, file=_sys.stderr)
    return chosen_packets, {
        "depth_mode": chosen_mode,
        "uncovered_spans": chosen_uncovered,
        "depth_warning": warning,
        "queue_stats": _queue_stats,
    }



_LANGUAGE_SECTION_NOTE = (
    "【語言專項複查（請在讀完劇情後，另外逐句再讀一次正文，只看文字本身）】\n"
    "請逐句檢查：(1)語句不通：成分殘缺、搭配不當、語序不順、贅字漏字、句內邏輯矛盾、錯字與量詞誤用；"
    "(2)指代不清：他、她、它、這、那指不出是誰或是什麼，或可能指兩個人；"
    "(3)主詞省略造成誤讀：省略的主詞讓讀者以為動作是另一個人做的；"
    "(4)用語：大陸用語或大陸習慣說法，對照台灣本地用語（角色刻意的口音與物理上的「質量」除外）；"
    "(5)格式殘留：正文直接出現的 Markdown 記號。這一輪不要因為劇情說得通，就跳過文字本身的問題。" + _PRECISION_RULE
)

_LANGUAGE_PASS_PROMPT = (
    "【雕龍語言專項判讀】這一包只檢查文字本身，不檢查劇情合理性。請逐段、逐句讀完整章節原文，專門找："
    "(1)語句不通(R2)：成分殘缺、搭配不當、語序不順、贅字漏字、句內邏輯矛盾、錯字與量詞誤用；"
    "(2)指代不清：代名詞（他、她、它、這、那）指不出是誰或是什麼，或同一句裡的代名詞可能指兩個人；"
    "(3)主詞省略造成誤讀：省略的主詞讓讀者以為動作是另一個人做的；"
    "(4)用語(TERM)：大陸用語或大陸習慣說法，對照台灣本地用語；角色刻意的口音對話與物理上的「質量」不算；"
    "(5)格式殘留：正文裡直接出現的 Markdown 記號。"
    "劇情、時間軸與跨章設定不在這一包的範圍。每一筆都要附 location(Ch.X P.Y) 與原文 quote_anchor；沒有問題就回空 diagnostics。" + _PRECISION_RULE
)

_LIST_CUE_RE = re.compile(
    r"名單|名冊|清單|名錄|分別是|依序是|依次是|順序是|如下|包括以下|分為[^。]{0,6}(?:種|類|項)|第[一二三四五六七八九十]+條|(?:一|1)[、.．][^。]{1,30}(?:二|2)[、.．]"
)
_LIST_NOUN_RE = re.compile(r"(名單|名冊|清單|名錄)")
_LIST_PREFIX_STOP = set("的了是在有和與把被讓給對就也都還又再才只這那我你他她它們份個張本後面上下起想到看拿翻收攤帶找問說")


def _list_refs(text: str) -> set:
    """List/roster references with their modifier, e.g. 連署名單, 舊名冊. Bare 名單 is kept as is."""
    refs = set()
    for m in _LIST_NOUN_RE.finditer(text or ""):
        i = m.start()
        j = i
        while j > 0 and i - j < 3 and "\u4e00" <= text[j - 1] <= "\u9fff" and text[j - 1] not in _LIST_PREFIX_STOP:
            j -= 1
        refs.add(text[j:m.end()])
    return refs



_LIST_COUNT_RE = re.compile(
    r"(?:一共|合計|共有|共)\s*[一二三四五六七八九十百兩零〇\d]+\s*(?:個|戶|人|名|位)"
    r"|[二三四五六七八九十百兩\d]+\s*(?:個名字|戶|個人|名)"
)


def _list_records_contents(text: str) -> bool:
    """True when the excerpt records members or a count, not merely the list's name."""
    if "、" in (text or ""):
        return True
    return bool(_LIST_COUNT_RE.search(text or ""))


def _later_list_contents(ctx: "NovelContext", intro_seq: int, current_seq: int, ref: str, max_chars: int = 900) -> str:
    """Earliest later passage, before the current chapter, that records this list's contents."""
    noun = ref[-2:]
    modifier = ref[:-2]
    for c in ctx.chapters:
        cseq = c["seq"]
        if cseq <= intro_seq or cseq >= current_seq or not _same_work(ctx, cseq, current_seq):
            continue
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            if not p or _is_metadata_para(p) or not _LIST_COUNT_RE.search(p):
                continue
            window = "".join(paras[max(0, pi - 3):pi + 1])
            if noun not in window and "連署" not in window and "名字" not in window:
                continue
            if modifier and modifier not in window and noun not in window:
                continue
            lo = max(1, pi - 1)
            hi = min(len(paras), pi + 1)
            lines = [f"Ch.{cseq} P.{pj} {(paras[pj - 1] or '').strip()}" for pj in range(lo, hi + 1)
                     if (paras[pj - 1] or "").strip() and not _is_metadata_para(paras[pj - 1])]
            text = f"（「{ref}」記載內容的段落）\n" + "\n".join(lines)
            return text[:max_chars]
    return ""


def _list_content_score(p: str) -> int:
    """How much a paragraph looks like the recorded contents of a list, not a bare mention."""
    score = 0
    if "、" in p:
        score += 3
    if re.search(r"「[^」]{1,40}，[^」]{1,40}」", p):
        score += 3
    if re.search(r"一共|合計|共[一二三四五六七八九十百\d]+|足有|名字", p):
        score += 1
    if re.search(r"寫著|記作|註著|寫得很清楚|那一行|這一頁", p):
        score += 2
    return score


# Round 9: later chapters may refer to a roster through a physical object (木牌、牌子).
_ROSTER_ALIAS_GROUPS = (
    ("木牌", "牌子", "名牌"),
    ("牌位", "靈牌"),
    ("石碑", "墓碑"),
    ("竹簡",),
    ("玉牌",),
    ("銅牌", "鐵牌"),
    ("冊子",),
)
_ROSTER_LINK_RE = re.compile(
    r"對照|比對|逐一|對應|一對一|核對|排列|順序|編號|第[一二三四五六七八九十百\d]+(?:行|欄|格|個|塊)|一樣|就是|刻著|寫著|寫的是"
)
_ROSTER_ROW_RE = re.compile(r"第[一二三四五六七八九十百\d]+(?:行|欄)")


def _roster_content_score(window: str) -> int:
    score = 0
    score += min(4, len(set(_ROSTER_ROW_RE.findall(window)))) * 2
    if re.search(r"(?:名單|名冊|清單|名錄|表格|冊子).{0,12}(?:有|列|共|一共)[一二三四五六七八九十百\d]+", window):
        score += 2
    if re.search(r"[一二三四五六七八九十百\d]+歲", window):
        score += 2
    if re.search(r"(?:分別是|依序是|依次是|名單上有|名冊上有|名單：|名單:|名冊：)", window):
        score += 2
    return score


def _roster_alias_block(ctx: "NovelContext", seq: int, chunk_text: str) -> str:
    groups = [g for g in _ROSTER_ALIAS_GROUPS if any(a in (chunk_text or "") for a in g)]
    if not groups:
        return ""
    previous = [c for c in ctx.chapters if c["seq"] < seq and _same_work(ctx, c["seq"], seq)]
    entries: List[str] = []
    used_chapters = set()
    for group in groups:
        links = []
        for c in previous:
            ps = c.get("paragraphs", []) or []
            text = "\n".join(ps)
            if not any(a in text for a in group) or not _LIST_NOUN_RE.search(text):
                continue
            for i, p in enumerate(ps):
                if not p or _is_metadata_para(p):
                    continue
                near = "\n".join(ps[max(0, i - 2):min(len(ps), i + 3)])
                if any(a in p for a in group) and _LIST_NOUN_RE.search(near) and _ROSTER_LINK_RE.search(near):
                    m = _LIST_NOUN_RE.search(p) or _LIST_NOUN_RE.search(near)
                    links.append((c, i + 1, p, m.group(1)))
                elif _LIST_NOUN_RE.search(p) and any(a in near for a in group) and _ROSTER_LINK_RE.search(near):
                    m = _LIST_NOUN_RE.search(p)
                    links.append((c, i + 1, p, m.group(1)))
        if not links:
            continue

        # Use the linking chapters to distinguish this roster from unrelated lists.
        link_chapters = []
        for lc, _, _, _ in links:
            if lc["seq"] not in {x["seq"] for x in link_chapters}:
                link_chapters.append(lc)
        nouns = {lk[3] for lk in links}
        descriptors = set()
        link_rows = set()
        for lc in link_chapters[:8]:
            for p in lc.get("paragraphs", []) or []:
                if not p:
                    continue
                if _LIST_NOUN_RE.search(p) or any(a in p for a in group) or _ROSTER_ROW_RE.search(p):
                    link_rows.update(_ROSTER_ROW_RE.findall(p))
                    for m in re.finditer(r"([\u4e00-\u9fff]{2})(?:名單|名冊|清單|名錄)", p):
                        mod = m.group(1)
                        if not any(ch in _LIST_PREFIX_STOP for ch in mod):
                            descriptors.add(mod)
        # Words shared with the current reference, such as an occupation or a person's name.
        current_lines = [ln for ln in re.split(r"[\n]", chunk_text or "") if any(a in ln for a in group)]

        def grams(t: str) -> set:
            out = set()
            for run in re.findall(r"[\u4e00-\u9fff]+", t or ""):
                out.update(run[k:k + 2] for k in range(len(run) - 1))
            return out

        link_text = []
        for lc in link_chapters[:8]:
            for p in lc.get("paragraphs", []) or []:
                if p and (_LIST_NOUN_RE.search(p) or _ROSTER_ROW_RE.search(p)):
                    link_text.append(p)
        link_grams = grams("\n".join(link_text))
        cur_grams = grams("\n".join(current_lines))
        generic = {"名單", "名冊", "清單", "名錄", "木牌", "牌子", "名牌", "一個", "的是", "在這", "他們", "這個", "那個", "就是", "沒有", "編號"}

        last_link = max(lk[0]["seq"] for lk in links)
        candidates = []
        for c in previous:
            if c["seq"] > last_link:
                continue
            ps = c.get("paragraphs", []) or []
            for i, p in enumerate(ps):
                if not p or _is_metadata_para(p) or not any(n in p for n in nouns):
                    continue
                lo = i
                hi = min(len(ps), i + 12)
                window = "\n".join(ps[lo:hi])
                content = _roster_content_score(window)
                if content <= 0:
                    continue
                wg = grams(window) - generic
                score = content
                score += 5 * sum(1 for d in descriptors if d in window)
                score += 2 * len(link_rows.intersection(_ROSTER_ROW_RE.findall(window)))
                score += min(8, len(wg & link_grams) / 12)
                score += min(6, len(wg & (cur_grams - generic)) / 2)
                candidates.append((score, c["seq"], i + 1))
                break  # first mention in each chapter anchors its candidate scene
        if not candidates:
            # The linking passage itself may be the earliest available record.
            lc, li, lp, noun = links[0]
            candidates.append((0, lc["seq"], li))
        # Later linking chapters share many words with one another. Use the roster's
        # identifying modifier and prefer the earliest passage that records its entries.
        by_prev = {c["seq"]: c for c in previous}
        modifier_counts = {}
        mod_re = re.compile(r"([\u4e00-\u9fff]{2})((?:名單|名冊|清單|名錄))")
        for c in previous:
            for p in c.get("paragraphs", []) or []:
                for m in mod_re.finditer(p or ""):
                    modifier_counts[m.group(0)] = modifier_counts.get(m.group(0), 0) + 1
        strong_mods = set()
        for lc in link_chapters:
            for p in lc.get("paragraphs", []) or []:
                for m in mod_re.finditer(p or ""):
                    if m.group(1) in descriptors and modifier_counts.get(m.group(0), 0) >= 2:
                        strong_mods.add(m.group(1))

        substantive = []
        identified = []
        for cand in candidates:
            c = by_prev[cand[1]]
            ps = c.get("paragraphs", []) or []
            window = "\n".join(ps[cand[2] - 1:cand[2] + 11])
            detailed = bool(re.search(r"[一二三四五六七八九十百\d]+歲|表格有|名單上有|分別是|依序是", window))
            if detailed:
                substantive.append(cand)
                text = "\n".join(ps)
                if any(d in text for d in strong_mods):
                    identified.append(cand)
        if identified:
            chosen = min(identified, key=lambda x: (x[1], x[2]))
        elif substantive:
            best = max(substantive, key=lambda x: (x[0], -x[1]))
            close = [x for x in substantive if x[0] >= max(4, best[0] * 0.5)]
            chosen = min(close, key=lambda x: (x[1], x[2])) if close else best
        else:
            chosen = max(candidates, key=lambda x: (x[0], -x[1]))
        _, cseq, first = chosen
        if cseq in used_chapters:
            continue
        used_chapters.add(cseq)
        c = next(x for x in previous if x["seq"] == cseq)
        ps = c.get("paragraphs", []) or []
        excerpt = []
        for pj in range(first, min(len(ps), first + 14) + 1):
            q = (ps[pj - 1] or "").strip()
            if not q or _is_metadata_para(q):
                continue
            if pj > first + 2 and re.fullmatch(r"[＊*\s]+", q):
                # Keep the following paragraph only when the list itself resumes; stop at scene break otherwise.
                break
            excerpt.append(f"P.{pj} {q}")

        relevant_links = [lk for lk in links if lk[0]["seq"] >= cseq] or links
        lc, li, lp, noun = next(
            (lk for lk in relevant_links if any(a in lk[2] for a in group) and _LIST_NOUN_RE.search(lk[2])),
            relevant_links[0])
        current_alias = next(a for a in group if a in chunk_text)
        entry = (
            f"- 本章提到「{current_alias}」。Ch.{lc['seq']} P.{li} 將它與「{noun}」對應：「{lp[:220]}」\n"
            f"「{noun}」最初記載內容的原文，Ch.{cseq} P.{first}：\n" + "\n".join(excerpt)
        )
        entries.append(entry)
        if len(entries) >= 2:
            break
    if not entries:
        return ""
    return "【最早出現的名單／清單／名冊原文（本章以其他名稱提到這些名單，請逐項核對內容、人數與順序是否一致）】\n" + "\n".join(entries)


def _build_canonical_list_block(ctx: "NovelContext", seq: int, chunk_text: str, max_chars: int = 2600) -> str:
    """Attach the first-introduced canonical list / roster, including the paragraphs that record its contents."""
    refs = _list_refs(chunk_text)
    if not refs:
        return ""
    specific = {r for r in refs if len(r) > 2}
    bare_covered = {r[-2:] for r in specific}
    refs = specific | {r for r in refs if len(r) == 2 and r not in bare_covered}
    chapter_mods = _list_refs(chunk_text)
    found: Dict[str, Tuple[int, int, int]] = {}
    for c in ctx.chapters:
        cseq = c["seq"]
        if cseq >= seq or not _same_work(ctx, cseq, seq):
            continue
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            if not p or _is_metadata_para(p) or not _LIST_CUE_RE.search(p):
                continue
            for ref in refs:
                if ref not in p:
                    continue
                if len(ref) == 2:
                    mods = {r[:-2] for r in chapter_mods if r.endswith(ref) and len(r) > 2}
                    if mods:
                        if not any((mo + ref) in p for mo in mods):
                            continue
                    else:
                        k = p.find(ref)
                        before = p[max(0, k - 2):k]
                        if before and all("\u4e00" <= ch <= "\u9fff" and ch not in _LIST_PREFIX_STOP for ch in before):
                            if before not in (chunk_text or ""):
                                continue
                if ref in found:
                    continue
                # earliest mention; then look ahead in the same chapter for the passage that records the contents
                best_pi, best_score = pi, _list_content_score(p)
                for pj in range(pi, min(len(paras), pi + 8) + 1):
                    q = paras[pj - 1]
                    if not q or _is_metadata_para(q):
                        continue
                    sc = _list_content_score(q)
                    if ref in q or pj == pi:
                        sc += 1
                    if sc > best_score:
                        best_pi, best_score = pj, sc
                found[ref] = (cseq, pi, best_pi)
    if not found:
        return ""
    by_seq = {c["seq"]: c for c in ctx.chapters}
    lines = []
    used = 0
    seen = set()
    for ref, (cseq, first_pi, content_pi) in sorted(found.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        if (cseq, content_pi) in seen:
            continue
        seen.add((cseq, content_pi))
        paras = by_seq[cseq].get("paragraphs", []) or []
        # Keep the scene that follows the first mention, because the recorded entries
        # are often written several paragraphs after the list is named.
        lo = first_pi
        hi = min(len(paras), first_pi + 14)
        excerpt = []
        for pj in range(lo, hi + 1):
            q = (paras[pj - 1] or "").strip()
            if q and not _is_metadata_para(q):
                excerpt.append(f"P.{pj} {q}")
        body = "\n".join(excerpt)
        # The first mention may only name the list. If that scene never records the
        # members or the count, carry the later passage that first records them.
        if not _list_records_contents(body):
            extra = _later_list_contents(ctx, cseq, seq, ref)
            if extra:
                body = body + "\n" + extra
        entry = f"- 「{ref}」最早出現於 Ch.{cseq} P.{first_pi}。以下附上當時記下內容的前後原文：\n{body}"
        if used + len(entry) + 1 > max_chars and lines:
            break
        lines.append(entry)
        used += len(entry) + 1
    if not lines:
        return ""
    return "【最早出現的名單／清單／名冊原文（本章提到這些名稱，請逐項核對內容、人數與順序是否一致）】\n" + "\n".join(lines)


def _language_pass_packets(ctx: "NovelContext", packets: List[AIRequest]) -> List[AIRequest]:
    """One separate language-only packet per active chapter (full text), judged independently of plot."""
    out: List[AIRequest] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        lines = []
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            if p and p.strip():
                lines.append(f"P{pi}: {_fmt_mark(p.strip())}")
        if not lines:
            continue
        fmt = _chapter_fmt_findings(ctx, seq, 1, 10 ** 6)
        sections = [f"【章節】{_format_chapter_meta_header(c)}", "【本包任務】語言專項：只看語句、指代、主詞與用語，不看劇情。"]
        if fmt:
            sections.append("【程式格式檢查（FMT，程式直接判定，已直接列入 lint 結果）】\n" + "\n".join(
                f"- [{d.code}] {d.location}：{d.message}" for d in fmt))
        sections.append("【正文】\n" + "\n".join(lines))
        out.append(AIRequest(
            request_id=f"N-LANG-Ch{seq}",
            check_code="N-LANG-PASS",
            checklist_code="R2",
            module="novel",
            priority="medium",
            location=f"Ch.{seq} P.1",
            span="\n".join(sections),
            question=_LANGUAGE_PASS_PROMPT,
            tool_context={"chapter_seq": seq, "language_pass": True, "depth_mode": "full"},
            allowed_tools=["find_mentions", "verify_quote"],
        ))
    return out


NovelContext.build_unified_packets = _novel_build_unified_packets


def _build_chunk_bible_and_state_block(ctx: "NovelContext", seq: int, chunk_text: str, depth_mode: str = "full") -> str:
    """Relevant 作品設定集 facts (chapter-0, provenance=bible) and the previous chapter-end state snapshot."""
    parts: List[str] = []
    bible = getattr(ctx, "bible", None)
    cap = 520 if depth_mode == "full" else (300 if depth_mode == "compressed" else 200)
    if bible:
        try:
            from .bible_check import relevant_bible_lines
            lines = relevant_bible_lines(bible, seq, chunk_text, max_chars=cap)
            if lines:
                parts.append("【作品設定集（第 0 章權威設定，provenance=bible）】\n" + "\n".join(lines)
                             + "\n請比對正文是否違反上述設定；若違反，請判斷是正文寫錯，還是文中設定已改變、需要更新設定集。")
        except Exception:
            pass
    snaps = getattr(ctx, "chapter_states", None) or []
    if snaps:
        try:
            from .chapter_state import snapshot_lines_for_packet
            s = snapshot_lines_for_packet(snaps, seq, chunk_text, max_chars=cap - 100 if cap > 200 else 160)
            if s:
                parts.append("【前一章章末狀態快照】\n" + s)
        except Exception:
            pass
    return "\n".join(parts)


def _bible_names_and_items(ctx: "NovelContext"):
    names: List[str] = []
    items: List[Dict[str, Any]] = []
    b = getattr(ctx, "bible", None)
    if b:
        for c in b.get("characters", []) or []:
            names.append(c.get("name", ""))
            names.extend(c.get("aliases", []) or [])
        items = list(b.get("items", []) or [])
    led = getattr(ctx, "_ledger", None)
    if led is not None:
        ledger_names = list(getattr(led, "characters", {}) or {})
        for n in ledger_names:
            if n not in names:
                names.append(n)
        for k, v in (getattr(led, "items", {}) or {}).items():
            nm = getattr(v, "canonical", None) or k
            if not any(i.get("name") == nm for i in items):
                items.append({"name": nm, "aliases": [], "owner": getattr(v, "owner", "")})
    names = _clean_character_names([n for n in names if n], ctx)
    items = [i for i in items if _plausible_item_name(i.get("name", ""))]
    bible_items = {i.get("name") for i in ((b or {}).get("items", []) or [])}
    items = [
        i for i in items
        if i.get("name") in bible_items or (
            i.get("name") not in {"封鎖", "好幾箱", "門把", "包裹"}
            and not re.match(r"^(?:點開|打開|拿起|拿出|抽出|幾張|好幾|一張|面抽出)", str(i.get("name", "")))
            and not re.search(r"抽出|幾張", str(i.get("name", "")))
        )
    ]
    return names, items


# Round 8: name segmentation against the character list.
_NAME_TAIL_ADVERBS = set("剛點又也才已正就便卻仍還再先都在說問把將想要會能可趴站坐走看笑回頭低抬伸轉")
_NON_NAME_WORDS = {
    "從來不", "後來他", "後來她", "然後他", "然後她", "這時候", "那時候", "為什麼", "什麼人", "一個人",
    "沒有人", "有時候", "老闆娘", "阿姨", "老先生",
}
_NAME_BAD_TAIL = set("的了是在有和與把被讓給說點剛又也就都還")


def _clean_character_names(names: List[str], ctx: "NovelContext") -> List[str]:
    """Drop segmentation errors such as 「韓冬剛」「韓冬點」「從來不」.

    A candidate whose prefix is itself a known character and whose last character is an adverb/verb
    (韓冬 + 剛) is a segmentation error. Candidates made of function words are dropped too."""
    bible_names: set = set()
    b = getattr(ctx, "bible", None)
    if b:
        for c in b.get("characters", []) or []:
            if c.get("name"):
                bible_names.add(c["name"])
            bible_names.update(a for a in (c.get("aliases", []) or []) if a)
    pool = set(names) | bible_names
    out: List[str] = []
    for n in names:
        if n in bible_names:
            out.append(n)
            continue
        if n in _NON_NAME_WORDS and n not in ("老闆娘", "阿姨", "老先生"):
            continue
        if len(n) == 3 and n[:2] in pool and n[2] in _NAME_TAIL_ADVERBS:
            continue
        # 「承安苦」: the first two characters are the tail of a longer known name (杜承安)
        if len(n) == 3 and any(o != n and len(o) >= 3 and o.endswith(n[:2]) for o in pool):
            continue
        if len(n) >= 2 and (n[-1] in "的了" or n[0] in "的了是在有和與把被讓給"):
            continue
        if re.search(r"[他她我你它們]", n):
            continue
        if re.search(r"(?:文化局|警察局|衛生局|教育局|建設局|市政府|派出所|管理局|委員會|計時器|儀器|機器|系統|公文)$", n) or n.startswith((
            "公文", "計時", "系統", "任務", "訂單", "資料", "檔案", "紀錄", "記錄", "名單", "巡邏", "保溫", "信封",
        )) or n in {
            "包裹", "老師", "老闆", "店長", "隊長", "能不能", "是不是", "有沒有", "白天要", "時間正", "古蹟還"
        }:
            continue
        if len(n) == 3 and n[-1] in "還也又再就才卻都已沒不要會能可正剛先便則並":
            continue
        if len(n) == 3 and n[:2] in pool and n[2] in "不沒還要想會能可點搖笑喊問答拿握提放推拉開關進出回轉低抬伸縮靠停跑跳倒想聽聞":
            continue
        if len(n) == 3 and n[1:] in pool and n[0] in "後前早晚":
            continue
        out.append(n)
    return out


def _plausible_item_name(nm: str) -> bool:
    """Reject ledger 'items' that are really sentence fragments (「師父帶他去了後」「他把書放在桌」)."""
    nm = str(nm or "")
    if len(nm) < 2 or len(nm) > 8:
        return False
    if re.search(r"[他她我你它們的了是在有和與把被讓給就都還又再才不沒去來想看著過從向往到裡中上下個這那用時每另得叫順手倒進隻]", nm):
        return False
    return True


def prepare_chapter_states(ctx: "NovelContext") -> List[Dict[str, Any]]:
    from .chapter_state import extract_chapter_states, load_chapter_states, merge_states
    names, items = _bible_names_and_items(ctx)
    alias_map, places = _bible_alias_and_places(ctx)
    works = {_chapter_work_key(c) for c in ctx.chapters}
    if len(works - {""}) > 1:
        # Never carry one work's ending state into another work.
        extracted: List[Dict[str, Any]] = []
        for wk in dict.fromkeys(_chapter_work_key(c) for c in ctx.chapters):
            group = [c for c in ctx.chapters if _chapter_work_key(c) == wk]
            extracted.extend(extract_chapter_states(group, names, items, source="diaolong_extract", alias_map=alias_map, places=places))
        positions = {c["seq"]: i for i, c in enumerate(ctx.chapters)}
        extracted.sort(key=lambda x: positions.get(x["chapter"], 0))
    else:
        extracted = extract_chapter_states(ctx.chapters, names, items, source="diaolong_extract", alias_map=alias_map, places=places)
    provided = list(getattr(ctx, "chapter_states_provided", None) or [])
    d = getattr(ctx, "chapter_states_dir", None)
    if d:
        provided.extend(load_chapter_states(d))
    ctx.chapter_states = merge_states(extracted, provided) if provided else extracted
    return ctx.chapter_states


@register_rule("novel", "N-BIBLE", "正文與作品設定集（第 0 章權威設定）比對")
def check_bible(ctx: "NovelContext") -> List[Diagnostic]:
    b = getattr(ctx, "bible", None)
    if not b:
        return []
    from .bible_check import attach_bible_to_ledger, check_bible_conflicts
    if getattr(ctx, "_ledger", None) is not None:
        ctx.bible_ledger_facts = attach_bible_to_ledger(ctx._ledger, b)
    else:
        from .bible import iter_facts
        ctx.bible_ledger_facts = len(iter_facts(b))
    out = []
    for i in check_bible_conflicts(ctx.chapters, b, getattr(ctx, "active_seqs", None)):
        out.append(Diagnostic(
            code=i["code"], checklist_code="設定集", severity=i["severity"], source="rule", module="novel",
            location=f"Ch.{i['chapter']} P.{i['paragraph']}", quote_anchor=i["quote"][:40],
            message=i["message"],
            suggestion=("在設定集新增版本紀錄，寫明從第幾章起生效" if i["verdict"] == "bible_update_needed" else "依設定集修正正文"),
            meta={"bible_conflict_kind": i["verdict"], **i["evidence"]},
        ))
    return out


@register_rule("novel", "N-STATE", "逐章狀態快照比對（本章開頭對前一章章末）")
def check_chapter_states(ctx: "NovelContext") -> List[Diagnostic]:
    from .chapter_state import compare_chapter_states
    snaps = prepare_chapter_states(ctx)
    out = []
    for i in compare_chapter_states(ctx.chapters, snaps, getattr(ctx, "active_seqs", None)):
        out.append(Diagnostic(
            code=i["code"], checklist_code="狀態快照", severity=i["severity"], source="rule", module="novel",
            location=f"Ch.{i['chapter']} P.{i['paragraph']}", quote_anchor=i["quote"][:40],
            message=i["message"], suggestion="補上過渡交代，或修正本章開頭的狀態",
            meta={"state_kind": i["kind"], **i["evidence"]},
        ))
    return out


def _bible_alias_and_places(ctx: "NovelContext"):
    alias_map: Dict[str, str] = {}
    places: List[str] = []
    b = getattr(ctx, "bible", None)
    if not b:
        return alias_map, places
    for c in b.get("characters", []) or []:
        for a in c.get("aliases", []) or []:
            alias_map[a] = c.get("name", "")
    blob = json.dumps({k: v for k, v in b.items() if not k.startswith("_")}, ensure_ascii=False)
    from .chapter_state import find_places
    for pl in find_places(blob):
        pl = pl.lstrip("在到往從")
        if len(pl) >= 2 and pl not in places:
            places.append(pl)
    for g in b.get("geography", []) or []:
        for k in ("origin", "destination"):
            if g.get(k) and g[k] not in places:
                places.append(g[k])
    return alias_map, places


# 0.15.0-dev 新增的連續性檢查（匯入時註冊規則）
from . import continuity_v15 as _continuity_v15  # noqa: E402,F401
from . import continuity_v16 as _continuity_v16  # noqa: E402,F401
from . import fact_ledgers_v17 as _fact_ledgers_v17  # noqa: E402,F401
