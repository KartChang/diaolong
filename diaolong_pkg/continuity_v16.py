"""雕龍 0.16.0-dev：純內容正規化雜湊、時辰算術、物件帳本、視線與知覺條件、明示能力規則、白天時間斷層、無來源專詞與知識帳本。

規則只依賴通用中文敘事結構與語意標記，不寫死任何作品的角色名、地名或物品名。
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .continuity_v15 import _all_names, _diag, _flat, _quoted_spans, _sentence_around, _short, build_day_ledger, cn_num
from .core import Diagnostic, register_rule


# ---------------------------------------------------------------- 0. 純內容正規化雜湊

_VOLATILE_KEYS = {
    "created_at", "updated_at", "generated_at", "timestamp", "run_id",
    "elapsed_ms", "duration_ms", "out_dir", "source", "cache_path",
    "content_hash", "file",
}


def canonicalize_for_hash(obj: Any) -> Any:
    """正規化物件以供雜湊：字串轉 NFC、換行統一 LF、字典鍵排序並排除會隨次變動的 metadata 欄位。"""
    if isinstance(obj, str):
        s = obj.replace("\r\n", "\n").replace("\r", "\n")
        return unicodedata.normalize("NFC", s)
    if isinstance(obj, dict):
        return {
            canonicalize_for_hash(str(k)): canonicalize_for_hash(v)
            for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))
            if str(k) not in _VOLATILE_KEYS
        }
    if isinstance(obj, (list, tuple)):
        return [canonicalize_for_hash(x) for x in obj]
    return obj


def canonical_content_hash(payload: Any) -> str:
    """只對正規化後的內容算 SHA-256 雜湊；同一份稿重跑兩次必相同，改一字必變。"""
    norm = canonicalize_for_hash(payload)
    raw = json.dumps(norm, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def split_archive_and_ai_payload(archive_obj: Dict[str, Any], max_span_chars: int = 1200) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    """存檔版先算內容雜湊，送 AI 前再裁剪，確保兩者不互相污染。"""
    h = canonical_content_hash(archive_obj)
    ai_obj = {}
    for k, v in archive_obj.items():
        if k in _VOLATILE_KEYS:
            continue
        if isinstance(v, str) and len(v) > max_span_chars:
            ai_obj[k] = v[:max_span_chars] + "…"
        else:
            ai_obj[k] = v
    return archive_obj, ai_obj, h


# ---------------------------------------------------------------- 1. 時辰算術 (N-SHICHEN-ARITH)

# 12 地支中心點（24 小時制）：子=0(24), 丑=2, ..., 午=12, ..., 亥=22；每時辰 = 2 小時
_BRANCH_BASE = {
    "子": 0.0, "丑": 2.0, "寅": 4.0, "卯": 6.0, "辰": 8.0, "巳": 10.0,
    "午": 12.0, "未": 14.0, "申": 16.0, "酉": 18.0, "戌": 20.0, "亥": 22.0,
}

# 匹配複合交界（如「申末酉初」）或單一時辰（如「午初」「巳時初刻」「申正過半」「卯初剛過」「未時末」）
_SHICHEN_RE = re.compile(
    r"(?P<b1>[子丑寅卯辰巳午未申酉戌亥])(?:時)?(?P<m1>末)(?P<b2>[子丑寅卯辰巳午未申酉戌亥])(?:時)?(?P<m2>初)"
    r"|(?P<b>[子丑寅卯辰巳午未申酉戌亥])(?:時)?(?P<mod>初剛過|初過後|初刻|初|正過後|正過半|正|過半|過後|末)"
)

_DUR_SHICHEN_RE = re.compile(
    r"(?P<qual>將近|近|約|大約|不到|快|整整|足足|不過|超過)?"
    r"(?P<num>[0-9]+(?:.[0-9]+)?|[一二兩三四五六七八九十]+(?:個半|半)?|半)個?時辰"
)

_TRAVEL_VERB_RE = re.compile(r"走|行|趕|奔|出發|啟程|出門|離|折返|返|回|到|抵|進山|出谷|山路|山道|路程|踏上")


def _parse_shichen_num(s: str) -> Optional[float]:
    s = (s or "").strip()
    if not s:
        return None
    if s == "半":
        return 0.5
    if re.fullmatch(r"d+(?:.d+)?", s):
        return float(s)
    if s.endswith("個半"):
        base = cn_num(s[:-2])
        return (base + 0.5) if base is not None else None
    if s.endswith("半"):
        base = cn_num(s[:-1])
        return (base + 0.5) if base is not None else None
    v = cn_num(s)
    return float(v) if v is not None else None


def parse_shichen_hours(match: re.Match) -> Tuple[float, str]:
    """把時辰正則匹配轉成 24 小時制數值（小時）與原字串。"""
    raw = match.group(0)
    if match.group("b1"):
        # 交界如「申末酉初」：b1 的末與 b2 的初交會於 b1_base + 1.0
        h = (_BRANCH_BASE[match.group("b1")] + 1.0) % 24.0
        return h, raw
    b = match.group("b")
    mod = match.group("mod")
    base = _BRANCH_BASE[b]
    if mod in ("初", "初刻"):
        h = (base - 1.0) % 24.0
    elif mod == "初剛過":
        h = (base - 0.75) % 24.0
    elif mod == "初過後":
        h = (base - 0.5) % 24.0
    elif mod == "正":
        h = base
    elif mod in ("正過半", "過半", "正過後", "過後"):
        h = (base + 0.5) % 24.0
    elif mod == "末":
        h = (base + 1.0) % 24.0
    else:
        h = base
    return h, raw


def _shichen_diff_in_shichen(start_h: float, end_h: float) -> float:
    """從 start_h 到 end_h 的經過時辰數（1 時辰 = 2 小時），處理跨午夜。"""
    dh = (end_h - start_h) % 24.0
    return dh / 2.0


def extract_shichen_events(chapters: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """擷取每章的時辰錨點與耗時敘述（供規則檢查與 review packet 時間帳本使用）。"""
    events: List[Dict[str, Any]] = []
    for c in sorted(chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            anchors = [(m.start(), *parse_shichen_hours(m)) for m in _SHICHEN_RE.finditer(p)]
            durs = []
            for dm in _DUR_SHICHEN_RE.finditer(p):
                val = _parse_shichen_num(dm.group("num"))
                if val is not None:
                    durs.append((dm.start(), val, dm.group("qual") or "", dm.group(0)))
            if anchors or durs:
                events.append({
                    "chapter": seq,
                    "paragraph": pi,
                    "anchors": [{"pos": a[0], "hours": a[1], "label": a[2]} for a in anchors],
                    "durations": [{"pos": d[0], "shichen": d[1], "qual": d[2], "label": d[3]} for d in durs],
                    "text": p,
                })
    return events


def _check_shichen_triple(start_h: float, start_lbl: str, dur_sc: float, qual: str, dur_lbl: str, end_h: float, end_lbl: str) -> Optional[str]:
    """檢查 start + dur ≈ end。回傳錯誤訊息或 None。"""
    actual_sc = _shichen_diff_in_shichen(start_h, end_h)
    # 排除跨天或超過半天的不相關遠距配對
    if actual_sc > 8.0 or actual_sc <= 0.0:
        return None
    # 「近／將近／不到／快 N 個時辰」意味實際耗時略小於或至多等於 N（容許 (N - 0.45, N + 0.15]）
    if qual in ("近", "將近", "不到", "快"):
        lo = max(0.25, dur_sc - 0.45)
        hi = dur_sc + 0.15
    # 若終點帶有「過後」（區間起點，例如申初過後＝15:00–16:00），放寬下界 0.25 時辰
    if "過後" in end_lbl:
        lo = max(0.25, lo - 0.25)
    else:
        lo = max(0.25, dur_sc - 0.45)
        hi = dur_sc + 0.45
    if not (lo <= actual_sc <= hi):
        return (
            f"時辰算術不合：從「{start_lbl}」（{start_h:g}:00）到「{end_lbl}」（{end_h:g}:00）"
            f"實際經過 {actual_sc:g} 個時辰（{actual_sc * 2:g} 小時），但文中寫「{dur_lbl}」（應約 {dur_sc:g} 個時辰）。"
        )
    return None


@register_rule("novel", "N-SHICHEN-ARITH", "傳統時辰（子丑寅卯…初／正／末）與耗時（N 個時辰）算術核對")
def check_shichen_arith(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    seen: Set[Tuple[int, int, str, str]] = set()
    for c in sorted(ctx.chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        para_anchors: List[List[Tuple[int, float, str]]] = [
            [(m.start(), *parse_shichen_hours(m)) for m in _SHICHEN_RE.finditer(p)]
            for p in paras
        ]
        for pi_idx, p in enumerate(paras):
            pi = pi_idx + 1
            durs = list(_DUR_SHICHEN_RE.finditer(p))
            if not durs:
                continue
            anchors = para_anchors[pi_idx]
            for dm in durs:
                # 跳過「來回將近四個時辰」這類總行程說明，只核對單程出發→抵達
                before_dur = p[max(0, dm.start() - 8):dm.start()]
                if re.search(r"來回|往返|合計|總共|一共", before_dur):
                    continue
                dur_sc = _parse_shichen_num(dm.group("num"))
                if dur_sc is None or dur_sc <= 0 or dur_sc > 6:
                    continue
                qual = dm.group("qual") or ""
                dur_lbl = dm.group(0)
                # 找緊接在耗時後的結束時辰（同一段內）
                after_anchors = [a for a in anchors if a[0] > dm.end()]
                if not after_anchors:
                    continue
                end_pos, end_h, end_lbl = after_anchors[0]
                # 確認耗時與結束時辰在相近敘述（同段且距離不太遠）
                if end_pos - dm.end() > 80:
                    continue
                # 找起點時辰：優先同段在耗時之前，其次往前 1-2 段找帶出發/移動動詞的時辰
                before_anchors = [a for a in anchors if a[0] < dm.start()]
                start_info = None
                if before_anchors:
                    # 取距離耗時最近的同段前錨點
                    start_info = (pi, before_anchors[-1][1], before_anchors[-1][2])
                else:
                    for back in range(pi_idx - 1, max(-1, pi_idx - 3), -1):
                        if para_anchors[back] and _TRAVEL_VERB_RE.search(paras[back] + p):
                            # 若該段有「出門/離/踏上/啟程/折返」，取其最後一個時辰
                            if re.search(r"出門|離|踏上|啟程|動身|出發|折返|往|背上|起身", paras[back]):
                                a = para_anchors[back][-1]
                                start_info = (back + 1, a[1], a[2])
                                break
                if not start_info:
                    continue
                start_pi, start_h, start_lbl = start_info
                err = _check_shichen_triple(start_h, start_lbl, dur_sc, qual, dur_lbl, end_h, end_lbl)
                if err:
                    key = (seq, pi, start_lbl, end_lbl)
                    if key in seen:
                        continue
                    seen.add(key)
                    loc_note = f"（起點見 Ch.{seq} P.{start_pi}）" if start_pi != pi else ""
                    diags.append(_diag(
                        "N-SHICHEN-ARITH", "H4", "warning", seq, pi,
                        _sentence_around(p, dm.start()).strip()[:60],
                        err + loc_note,
                        "以 1 時辰＝2 小時重算起點、耗時與抵達時辰，三者須一致",
                        confidence=0.92,
                        start=start_lbl, duration=dur_lbl, end=end_lbl,
                        actual_shichen=_shichen_diff_in_shichen(start_h, end_h),
                    ))
    return diags


# ---------------------------------------------------------------- 2. 白天時間斷層 (N-DAY-GAP)

_MORNING_ANCHOR_RE = re.compile(r"清晨|一早|今早|上午|辰初|辰正|辰時|巳初|巳正|巳時|早飯")
_AFTERNOON_ANCHOR_RE = re.compile(r"午後|下午|未初|未正|未時末|未時")
_DUSK_NIGHT_RE = re.compile(r"天色已經擦黑|天色擦黑|天已經黑了|暮色四合|夜幕降臨|入夜後|天色徹底暗了下來")
_TIME_PASS_BRIDGE_RE = re.compile(
    r"忙碌|忙活|過了半日|過了大半日|過了半晌|轉眼|不知不覺|一直忙到|直到傍晚|直到黃昏|"
    r"吃了午飯|用過午膳|午飯|午膳|歇息|睡了|小憩|申時|申初|申正|申末|酉時|酉初|傍晚|黃昏|日頭偏西|夕陽|斜陽|午後|下午"
)


@register_rule("novel", "N-DAY-GAP", "同章內從早晨／午後直接跳至擦黑／入夜而無中間時間過渡")
def check_day_gap(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in sorted(ctx.chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        for pi_idx, p in enumerate(paras):
            dm = _DUSK_NIGHT_RE.search(p)
            if not dm:
                continue
            # 跳過回憶或假設句
            sent = _sentence_around(p, dm.start())
            if re.search(r"回憶|記得|以前|要是|怕|前得|之前", sent):
                continue
            # 檢查同段前半或往前最多 3 段是否有早晨／未時錨點，且中間缺少過渡
            # 1) 同段：例如「送走……，天色已經擦黑」往前看最近 3 段
            found_anchor = None
            bridge_found = False
            # 先檢查本段 dm 之前
            pre_here = p[:dm.start()]
            if _TIME_PASS_BRIDGE_RE.search(pre_here):
                continue
            for back in range(pi_idx - 1, max(-1, pi_idx - 4), -1):
                q = paras[back]
                # 如果中間遇到較晚的過渡（傍晚/申時/午飯/忙活大半天），表示有交代
                if _TIME_PASS_BRIDGE_RE.search(q):
                    # 但若「午後／下午」本身就是最近錨點（例如未時末→入夜後僅隔 1 段），且距離為 1 段，仍檢查
                    if back == pi_idx - 1 and _AFTERNOON_ANCHOR_RE.search(q) and not re.search(r"申時|酉時|傍晚|黃昏|日頭偏西|過了|忙|轉眼|不知不覺", q):
                        found_anchor = (back + 1, _AFTERNOON_ANCHOR_RE.search(q).group(0))
                        break
                    bridge_found = True
                    break
                mm = _MORNING_ANCHOR_RE.search(q)
                if mm:
                    found_anchor = (back + 1, mm.group(0))
                    break
            if found_anchor and not bridge_found:
                # 若本段與錨點相距 <= 3 段且總字數很短，判定為白天時間斷層
                span_chars = sum(len(paras[k]) for k in range(found_anchor[0] - 1, pi_idx))
                if span_chars <= 900:
                    diags.append(_diag(
                        "N-DAY-GAP", "H4", "warning", seq, pi_idx + 1,
                        sent.strip()[:60],
                        f"Ch.{seq} P.{found_anchor[0]} 仍是「{found_anchor[1]}」，中間僅隔 {pi_idx + 1 - found_anchor[0]} 段（約 {span_chars} 字）"
                        f"且未交代午後／傍晚經過，P.{pi_idx + 1} 卻直接跳到「{dm.group(0)}」。",
                        "補寫中間時段的人物活動或過渡句（例如忙碌了半日、日頭偏西、傍晚時分）",
                        confidence=0.82,
                        anchor=found_anchor[1], anchor_para=found_anchor[0], dusk_cue=dm.group(0),
                    ))
    return diags


# ---------------------------------------------------------------- 3. 物件帳本 (N-OBJ-LEDGER)

_OIL_LAMP_ON_RE = re.compile(r"點亮[^。！？]{0,8}油燈|借著油燈|油燈[^。！？]{0,6}(?:挪近|亮起|昏黃)")
_CANDLE_OFF_RE = re.compile(r"吹熄(?:了)?燭火|吹滅(?:了)?燭火|熄了燭火|蠟燭熄")
_CANDLE_ON_RE = re.compile(r"點亮[^。！？]{0,8}(?:蠟燭|燭火)|點起[^。！？]{0,8}(?:蠟燭|燭火)")
_OIL_LAMP_OFF_RE = re.compile(r"吹熄(?:了)?油燈|吹滅(?:了)?油燈|熄了油燈")

_EMPTY_ROOM_RE = re.compile(r"空蕩蕩的([一-鿿]{1,3}(?:廳|屋|房|堂|殿|室))")
_FURNITURE_RE = re.compile(r"(?:方桌|長案|藥櫃|書架|桌椅|木桌|石桌|櫃子|矮凳|長凳)")
_FURNITURE_ACQ_RE = re.compile(r"(?:買|搬|添置|打製|借|移|擺進|置辦)[^。！？]{0,12}(?:方桌|長案|藥櫃|書架|桌椅|木桌|櫃子)")

_CARRY_TOOL_RE = re.compile(
    r"(?:抄起|握緊|提著|拎著|扛著|拿著|抓起)(?:[^。！？，]{0,8}?的)?"
    r"([\u4e00-\u9fff]{1,3}(?:鋤|刀|劍|棍|棒|斧|錘|槍|鞭|鏟|叉|匕首|短刀|藥鋤|柴刀))"
)
_DROP_TOOL_RE = re.compile(r"丟下|扔下|鬆手|脫手|甩開|摔落|掉在|擱在|靠在|放回|插回|收回|撿回|拾回|找回|收妥|提回")
_COMBAT_CUE_RE = re.compile(r"黑影|偷襲|夜襲|破空|飛鏢|鐵網|砍|劈|擋住|搏鬥|交手|敵人|逃命|撲面而來")
_ENEMY_NET_RE = re.compile(r"((?:帶鉤)?(?:鐵網|捕網|大網|刺網|漁網))")
_RECOVERY_LIST_RE = re.compile(r"(?:遺落|留下|丟下|掉落)的(?:物件|東西|器物)[^。！？]{0,20}(?:撿|拾|收)(?:了)?回來[：:]?([^。！？]{10,120})")


def build_object_ledger(chapters: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """逐章擷取主要物件狀態（光源、攜帶工具、取得／遺落／回收）供規則與 review packet 使用。"""
    ledger: List[Dict[str, Any]] = []
    for c in sorted(chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        lights: List[str] = []
        carried: List[str] = []
        acquired: List[str] = []
        dropped: List[str] = []
        for p in paras:
            if _OIL_LAMP_ON_RE.search(p) and "油燈" not in lights:
                lights.append("油燈")
            if _CANDLE_ON_RE.search(p) and "蠟燭" not in lights:
                lights.append("蠟燭")
            for m in _CARRY_TOOL_RE.finditer(p):
                item = m.group(1)
                if item not in carried:
                    carried.append(item)
            for m in re.finditer(r"(?:買齊|買了|撿回|拾回|翻出|取得)([^。！？，]{2,20})", p):
                s = m.group(1).strip()
                if s and len(acquired) < 6:
                    acquired.append(s[:18])
            for m in re.finditer(r"(?:丟下|脫手|遺落|棄下)([^。！？，]{2,14})", p):
                s = m.group(1).strip()
                if s and len(dropped) < 6:
                    dropped.append(s[:16])
        ledger.append({
            "chapter": seq,
            "lights": lights,
            "carried": carried[:8],
            "acquired": acquired,
            "dropped": dropped,
        })
    return ledger


@register_rule("novel", "N-OBJ-LEDGER", "物件去向、光源前後矛盾與空屋家具衝突檢查")
def check_object_ledger(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])

    # (a) 同章光源前後矛盾：點亮油燈→吹熄燭火（或反之）
    for c in chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        active_light = None
        light_pi = 0
        for pi, p in enumerate(paras, start=1):
            has_oil_on = bool(_OIL_LAMP_ON_RE.search(p))
            has_candle_on = bool(_CANDLE_ON_RE.search(p))
            if has_oil_on and not has_candle_on:
                active_light = "油燈"
                light_pi = pi
            elif has_candle_on and not has_oil_on:
                active_light = "蠟燭"
                light_pi = pi
            if active_light == "油燈" and _CANDLE_OFF_RE.search(p) and not has_candle_on:
                diags.append(_diag(
                    "N-OBJ-LEDGER", "CONT", "warning", seq, pi,
                    _short(p, 60),
                    f"光源前後不一致：前文 Ch.{seq} P.{light_pi} 點亮／使用的是「油燈」，未改點蠟燭，此處卻寫「吹熄燭火」。",
                    "統一為「油燈／燈火」或交代改用蠟燭",
                    confidence=0.90,
                    kind="lighting_mismatch", expected="油燈", found="燭火",
                ))
            elif active_light == "蠟燭" and _OIL_LAMP_OFF_RE.search(p) and not has_oil_on:
                diags.append(_diag(
                    "N-OBJ-LEDGER", "CONT", "warning", seq, pi,
                    _short(p, 60),
                    f"光源前後不一致：前文 Ch.{seq} P.{light_pi} 點亮的是「蠟燭」，未改點油燈，此處卻寫「吹熄油燈」。",
                    "統一光源名稱",
                    confidence=0.90,
                    kind="lighting_mismatch", expected="蠟燭", found="油燈",
                ))

    # (b) 空屋宣告與後續家具矛盾：前章明寫「空蕩蕩的<室名>」，中間未買／搬家具，後章卻出現該室的方桌／藥櫃等
    empty_rooms: Dict[str, Tuple[int, int]] = {}
    furniture_acquired = False
    for c in chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            if _FURNITURE_ACQ_RE.search(p):
                furniture_acquired = True
            for em in _EMPTY_ROOM_RE.finditer(p):
                empty_rooms[em.group(1)] = (seq, pi)
            if not ctx.is_active(seq) or furniture_acquired or not empty_rooms:
                continue
            for room, (eseq, epi) in list(empty_rooms.items()):
                if seq <= eseq:
                    continue
                # 允許「正廳」出現在本段或前 3 段內，接著出現方桌／藥櫃等固定家具
                recent = "".join(paras[max(0, pi - 4):pi])
                if room in recent:
                    fm = _FURNITURE_RE.search(p)
                    if fm:
                        diags.append(_diag(
                            "N-OBJ-LEDGER", "CONT", "warning", seq, pi,
                            _short(p, 60),
                            f"空間陳設前後矛盾：Ch.{eseq} P.{epi} 曾寫「空蕩蕩的{room}」，中間未見添置或搬入家具，此處在{room}卻出現「{fm.group(0)}」。",
                            f"在 Ch.{eseq} 改寫{room}原本就有舊桌櫃，或補寫添置／搬移經過",
                            confidence=0.85,
                            kind="empty_room_furniture", room=room, furniture=fm.group(0), declared_at=[eseq, epi],
                        ))
                        del empty_rooms[room]

    # (c) 帶入衝突的工具憑空消失，或戰後清點遺落物漏掉大件（如鐵網）
    for idx, c in enumerate(chapters):
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        ch_text = "\n".join(paras)
        if not _COMBAT_CUE_RE.search(ch_text):
            continue
        # 找出戰鬥中抄起／帶出門的工具
        carried_in_combat: Dict[str, int] = {}
        for pi, p in enumerate(paras, start=1):
            for m in _CARRY_TOOL_RE.finditer(p):
                tool = m.group(1)
                # 只追蹤實體手持工具（長度 2-4）
                if 2 <= len(tool) <= 4 and tool not in carried_in_combat:
                    carried_in_combat[tool] = pi
        # 檢查每一件帶入戰鬥的工具：若本章後續從未再提它（既沒交代丟下、擱下、收回，也沒在動作中出現），且下一章善後也沒撿回
        next_ch = chapters[idx + 1] if idx + 1 < len(chapters) else None
        next_text = "\n".join(next_ch.get("paragraphs", []) or []) if next_ch else ""
        for tool, start_pi in carried_in_combat.items():
            if not ctx.is_active(seq):
                continue
            after_paras = paras[start_pi:]
            core_tool = tool[-2:] if len(tool) >= 2 else tool
            mentioned_after = any(core_tool in q for q in after_paras)
            # 必須後續還有相當篇幅（至少 8 段衝突描寫）卻完全沒再提這件工具
            if len(after_paras) >= 8 and not mentioned_after:
                if not (core_tool in next_text and _DROP_TOOL_RE.search(next_text)):
                    diags.append(_diag(
                        "N-OBJ-LEDGER", "CONT", "warning", seq, start_pi,
                        _short(paras[start_pi - 1], 60),
                        f"物件去向不明：Ch.{seq} P.{start_pi} 帶了「{tool}」進入衝突場景，但後續 {len(after_paras)} 段與次章皆未再交代它的去向（丟下、使用或收回）。",
                        f"補寫「{tool}」在衝突中脫手／丟下，或於事後收回",
                        confidence=0.84,
                        kind="vanished_tool", item=tool,
                    ))
        # 檢查敵方在場留下／壓下的鐵網等大件，次章若有「遺落的物件一一撿了回來：...」清點清單卻漏列
        if next_ch and ctx.is_active(next_ch["seq"]):
            net_m = _ENEMY_NET_RE.search(ch_text)
            if net_m:
                net_word = net_m.group(1)
                net_core = net_word[-2:]  # e.g. 鐵網/捕網/刺網
                # 若本章未寫敵人把網收走
                if not re.search(r"收(?:起|回)[^。！？]{0,6}" + re.escape(net_core), ch_text):
                    for npi, np in enumerate(next_ch.get("paragraphs", []) or [], start=1):
                        rm = _RECOVERY_LIST_RE.search(np)
                        if rm and net_core not in rm.group(1) and net_core not in next_text:
                            diags.append(_diag(
                                "N-OBJ-LEDGER", "CONT", "warning", next_ch["seq"], npi,
                                _short(np, 60),
                                f"善後清點遺漏：上一章 Ch.{seq} 衝突中曾出現「{net_word}」且未寫敵人帶走，但本章清點遺落物件清單未提及「{net_core}」去向。",
                                f"在清點清單中補上「{net_word}」的回收或處置，或於前章交代敵人捲走",
                                confidence=0.86,
                                kind="unaccounted_abandoned_item", item=net_word, source_chapter=seq,
                            ))
                            break
    return diags


# ---------------------------------------------------------------- 4. 視線與知覺條件 (N-PERCEPT-COND)

_LOW_VIS_RE = re.compile(
    r"分不清顏色|辨不出細處|只剩一片灰黑輪廓|伸手不見五指|漆黑一片|看不清(?:模樣|長相|細節|顏色)"
    r"|三步之外(?:什麼也)?看不見|白霧徹底吞沒|濃得伸手不見五指"
)
_VIS_EXPIRY_RE = re.compile(r"霧散|散去|天亮|天明|晨光|日光下|點亮|油燈|蠟燭|提燈|燈光|火摺子|照見|推開門|拉開門|走進屋")

# 純顏色／材質視覺詞（不能靠「風聲」聽出來，僅在提燈／亮處／事後推想時豁免）
_PURE_COLOR_MAT_RE = re.compile(r"深藍|淺藍|墨綠|暗紅|烏黑|雪白|青銅|金絲|銀線|繡著|刻著|細針正泛")
_COLOR_CAVEAT_RE = re.compile(r"猜|後來|日光下|燈光|提燈|照見")
# 可由觸覺或近距離感知的細節詞（若同句為觸感／刮傷描寫則豁免）
_TACTILE_DETAIL_RE = re.compile(r"火星四濺|倒鉤")
_TACTILE_CAVEAT_RE = re.compile(r"摸到|觸感|劃破|扯破|刺痛|刮過|燙|耳邊|聽見|聽到|悶響|聞到|氣味|猜|後來|日光下")
_FAR_ANCHOR_RE = re.compile(r"屋脊|屋頂|遠處|牆頭|樹梢")
_MICRO_MOVE_RE = re.compile(r"(?:滑了|移了|偏了|動了)(?:半寸|一寸|幾分|半毫)")


@register_rule("novel", "N-PERCEPT-COND", "視線受限條件（夜暗／濃霧／遠距）下的顏色、材質與細節越界描寫")
def check_perception_conditions(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    # 若設定集宣告全書全知視角，則不檢查限知視線越界
    bible = getattr(ctx, "bible", None) or {}
    pov_mode = str(bible.get("pov_mode") or bible.get("pov") or "")
    if "全知" in pov_mode:
        return diags

    for c in sorted(ctx.chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        vis_limit = None  # (pi, cue_text)
        limit_age = 0
        for pi, p in enumerate(paras, start=1):
            # (b) 遠距微小細節（例如屋脊上滑了半寸）
            if _FAR_ANCHOR_RE.search(p):
                fm = _MICRO_MOVE_RE.search(p)
                if fm:
                    diags.append(_diag(
                        "N-PERCEPT-COND", "CONT", "warning", seq, pi,
                        _sentence_around(p, fm.start()).strip()[:60],
                        f"遠距知覺越界：這裡描寫遠處細節「{fm.group(0)}」，在限知視角下從地面或遠處難以精確看清「半寸／一寸」級的位移。",
                        "改寫為從遠處可感知的動態或聲音（例如瓦片刮擦聲、身形一晃）",
                        confidence=0.82,
                        reason_code="知覺",
                        limit_cue="遠距精細位移",
                    ))

            # 檢查視線限制狀態是否失效
            if vis_limit and _VIS_EXPIRY_RE.search(p):
                vis_limit = None
                limit_age = 0

            # 檢查是否開啟新的視線限制狀態
            lm = _LOW_VIS_RE.search(p)
            if lm:
                vis_limit = (pi, lm.group(0))
                limit_age = 0
                continue

            if vis_limit:
                limit_age += 1
                if limit_age > 14:
                    vis_limit = None
                    continue
                # 對話引文內若是對方自己喊的話，不視為主角視覺越界
                narration = re.sub(r"「[^「」]*」", "", p)
                hits = []
                for cm in _PURE_COLOR_MAT_RE.finditer(narration):
                    sent = _sentence_around(narration, cm.start())
                    if _COLOR_CAVEAT_RE.search(sent):
                        continue
                    hits.append((cm.group(0), sent))
                for cm in _TACTILE_DETAIL_RE.finditer(narration):
                    sent = _sentence_around(narration, cm.start())
                    if _TACTILE_CAVEAT_RE.search(sent):
                        continue
                    hits.append((cm.group(0), sent))
                if hits:
                    words = "、".join(dict.fromkeys(h[0] for h in hits))
                    diags.append(_diag(
                        "N-PERCEPT-COND", "CONT", "warning", seq, pi,
                        hits[0][1].strip()[:60],
                        f"視線條件矛盾：前文 Ch.{seq} P.{vis_limit[0]} 已限定「{vis_limit[1]}」，"
                        f"尚未見光線改善或霧散，此處旁白卻直接寫出明確顏色／材質細節「{words}」。",
                        "改為符合當下能見度的輪廓、光點、聲響或觸感，細節留待亮處再辨認",
                        confidence=0.88,
                        reason_code="知覺",
                        limit_para=vis_limit[0], limit_cue=vis_limit[1], details=words,
                    ))
    return diags


# ---------------------------------------------------------------- 5. 明示能力／物件規則 (N-RULE-LEDGER)

_CONTACT_RULE_RE = re.compile(
    r"(?:只要|必須|非得)[^。！？]{0,12}(?:皮膚直接相貼|直接相貼|皮膚相貼|觸碰|貼上)[^。！？]{0,35}(?:心聲|念頭|想法)"
)
_CALM_FAINT_RE = re.compile(r"平靜時[^。！？]{0,16}(?:微弱|雜音|模糊|聽不清)")
_RULE_EXCEPTION_RE = re.compile(r"除非|刻意|主動|羈絆|熟識|隔著毛|隔著羽")
_TOUCH_VERB_RE = re.compile(r"貼|觸|摸|搭|按|扶|握|抓|抱|拂|碰|拍|托|捧|捏|順毛|指腹|掌心|手背|手指")

_INAUDIBLE_RULE_RE = re.compile(r"(人耳聽不見|人耳聽不到|常人聽不見|凡人聽不見)")
_AUDIBLE_EVENT_RE = re.compile(r"發出[「『]?[嗡叮噹鏘啪轟][」』]?的一聲|聽見[^。！？]{0,12}(?:銳響|冷響|清響|嗡鳴|鈴響)")
_OVERLOAD_EXCUSE_RE = re.compile(r"頭一回|第一次|破例|過載|連人耳都|竟然[^。！？]{0,8}聽見|竟能聽見|失控|裂響")


def extract_explicit_rules(chapters: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """從正文抽取明示規則句（供規則檢查與 review packet 使用）。"""
    rules: List[Dict[str, Any]] = []
    for c in sorted(chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            m = _CONTACT_RULE_RE.search(p)
            if m:
                sent = _sentence_around(p, m.start()).strip()
                rules.append({
                    "kind": "contact_telepathy",
                    "chapter": seq,
                    "paragraph": pi,
                    "strict_calm": bool(_CALM_FAINT_RE.search(sent)),
                    "has_exception": bool(_RULE_EXCEPTION_RE.search(sent)),
                    "text": sent[:120],
                })
            im = _INAUDIBLE_RULE_RE.search(p)
            if im:
                sent = _sentence_around(p, im.start()).strip()
                # 取附近 12 字內的對象名詞（如金鈴、符紋）
                sound_m = re.search(r"(鈴|鐘|笛|哨|琴)", sent)
                if not sound_m:
                    sound_m = re.search(r"([\u4e00-\u9fff]{1,2}(?:符|陣))", sent)
                rules.append({
                    "kind": "inaudible_object",
                    "chapter": seq,
                    "paragraph": pi,
                    "subject": sound_m.group(1) if sound_m else "",
                    "text": sent[:120],
                })
    return rules


@register_rule("novel", "N-RULE-LEDGER", "前文明示的能力／器物規則與後續場景違反檢查")
def check_rule_ledger(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    rules = extract_explicit_rules(chapters)
    if not rules:
        return diags

    contact_rules = [r for r in rules if r["kind"] == "contact_telepathy"]
    inaudible_rules = [r for r in rules if r["kind"] == "inaudible_object"]

    # (a) 觸碰讀心規則：若有『...』心聲引用，檢查前後 ±1 段內是否有觸碰動詞
    if contact_rules:
        # 若後續章節補寫了例外條款，以最新規則為準
        rule0 = contact_rules[0]
        has_exc = any(r["has_exception"] for r in contact_rules)
        for c in chapters:
            seq = c["seq"]
            if not ctx.is_active(seq) or seq < rule0["chapter"]:
                continue
            paras = c.get("paragraphs", []) or []
            for pi, p in enumerate(paras, start=1):
                if seq == rule0["chapter"] and pi <= rule0["paragraph"]:
                    continue
                # 心聲常用『...』標記（獨立段落或句中）
                if "『" not in p or "』" not in p:
                    continue
                # 排除書名或明確引述語
                inner = re.findall(r"『([^『』]{4,})』", p)
                if not inner:
                    continue
                prev_p = paras[pi - 2] if pi >= 2 else ""
                next_p = paras[pi] if pi < len(paras) else ""
                window = prev_p[-120:] + " " + p + " " + next_p[:120]
                if not _TOUCH_VERB_RE.search(window):
                    diags.append(_diag(
                        "N-RULE-LEDGER", "CONT", "warning", seq, pi,
                        _short(p, 60),
                        f"能力規則違反：前文 Ch.{rule0['chapter']} P.{rule0['paragraph']} 明示讀心需接觸觸碰（「{rule0['text'][:45]}」），"
                        f"但此處出現清晰心聲「『{inner[0][:24]}』」，前後未見任何接觸動作。",
                        "補寫身體／手指接觸動作，或在前文規則補上遠距例外條件",
                        confidence=0.86,
                        rule_kind="contact_telepathy", rule_origin=[rule0["chapter"], rule0["paragraph"]],
                    ))
                elif rule0["strict_calm"] and not has_exc and re.search(r"悠哉|懶洋洋|得意|平靜|翻了個白眼|理直氣壯", window) and len(inner[0]) >= 12:
                    diags.append(_diag(
                        "N-RULE-LEDGER", "CONT", "warning", seq, pi,
                        _short(p, 60),
                        f"能力規則衝突：前文 Ch.{rule0['chapter']} P.{rule0['paragraph']} 明示對方平靜時心聲僅剩微弱雜音（且未設例外），"
                        f"但此處在平靜／日常狀態下卻聽見完整長句心聲「『{inner[0][:24]}』」。",
                        "在前文規則補上「主動傳念／羈絆加深」等例外條件，或縮短為零碎感應",
                        confidence=0.78,
                        rule_kind="calm_clarity", rule_origin=[rule0["chapter"], rule0["paragraph"]],
                    ))

    # (b) 人耳聽不見規則：後續同一章或之後若寫該器物發出「嗡」聲且未說明破例／過載
    for ir in inaudible_rules:
        subj = ir["subject"]
        for c in chapters:
            seq = c["seq"]
            if not ctx.is_active(seq) or seq < ir["chapter"]:
                continue
            paras = c.get("paragraphs", []) or []
            for pi, p in enumerate(paras, start=1):
                if seq == ir["chapter"] and pi <= ir["paragraph"]:
                    continue
                if subj and subj not in p:
                    continue
                am = _AUDIBLE_EVENT_RE.search(p)
                if am and not _OVERLOAD_EXCUSE_RE.search(p):
                    diags.append(_diag(
                        "N-RULE-LEDGER", "CONT", "warning", seq, pi,
                        _sentence_around(p, am.start()).strip()[:60],
                        f"器物規則違反：Ch.{ir['chapter']} P.{ir['paragraph']} 剛說明「{subj or '該物'}」人耳聽不見，"
                        f"但此處卻直接寫出「{am.group(0)}」而未交代破例（如過載或首次異響）。",
                        "改為只由靈獸聽見反應，或明寫共鳴過載導致頭一回發出人耳可聞的異響",
                        confidence=0.88,
                        rule_kind="inaudible_object", subject=subj, rule_origin=[ir["chapter"], ir["paragraph"]],
                    ))
                    break
    return diags


# ---------------------------------------------------------------- 6. 專詞無來源檢查 & 知識帳本 (N-KNOW-TERM)

# 具專有名詞尾綴的詞彙（3-5 字），避免抓到一般名詞
_PROPER_TERM_RE = re.compile(
    r"([^\s，。！？「」『』的種道那這源本離抽著了是有之笨粗]{1,2}(?:殘鎖|魂鎖|私印|秘術|禁術|靈鎖|咒印))|(新東家)"
)
_TERM_HEDGE_RE = re.compile(r"猜|像|彷彿|似乎|莫非|許是|也許|大概|不知|像是|名為|叫做|稱作|原來叫|刻著|寫著|落款|見過|看過|親眼")
_SOURCE_SPEECH_RE = re.compile(r"「[^「」]*」")


def build_knowledge_ledger(ctx) -> List[Dict[str, Any]]:
    """建立精簡知識帳本：(item, first_chapter, first_para, source_type)。"""
    entries: List[Dict[str, Any]] = []
    seen_terms: Dict[str, Tuple[int, int, str]] = {}
    for seq, pi, p in _flat(ctx):
        for m in _PROPER_TERM_RE.finditer(p):
            term = m.group(1) or m.group(2)
            if not term or term in seen_terms:
                continue
            sent = _sentence_around(p, m.start())
            if re.search(r"刻著|寫著|印著|見過|親眼", sent):
                src = "親見"
            elif re.search(r"說|告|聽|提|道", sent) and "「" in sent:
                src = "被告知"
            elif _TERM_HEDGE_RE.search(sent):
                src = "推論"
            else:
                src = "無來源"
            seen_terms[term] = (seq, pi, src)
            entries.append({
                "item": term,
                "first_chapter": seq,
                "first_para": pi,
                "source_type": src,
            })
    return entries


@register_rule("novel", "N-KNOW-TERM", "專有名詞／稱謂首次出現時缺少書內得知來源")
def check_term_provenance(ctx) -> List[Diagnostic]:
    """檢查角色或限知旁白首次精確叫出專有名詞（如 X鎖、X私印、新東家）時，是否有前文來源或推測語氣。"""
    diags: List[Diagnostic] = []
    bible = getattr(ctx, "bible", None) or {}
    if "全知" in str(bible.get("pov_mode") or bible.get("pov") or ""):
        return diags

    seen: Set[str] = set()
    for seq, pi, p in _flat(ctx):
        for m in _PROPER_TERM_RE.finditer(p):
            term = m.group(1) or m.group(2)
            if not term or term in seen:
                continue
            seen.add(term)
            if not ctx.is_active(seq):
                continue
            sent = _sentence_around(p, m.start())
            # 若句中本身有推測、比喻或文字來源（刻著／寫著／猜／像），不誤報
            if _TERM_HEDGE_RE.search(sent):
                continue
            # 「新東家」在對話中稱呼剛見面的人，若未解釋為何知道她是屋主
            if term == "新東家":
                # 只要在對話中出現且無「聽說／原來是」即提示
                if "「" in p and not re.search(r"聽說|原來|難不成", sent):
                    diags.append(_diag(
                        "N-KNOW-TERM", "CONT", "warning", seq, pi,
                        sent.strip()[:60],
                        f"無來源稱謂：角色在此首次稱對方為「{term}」，但前文未交代說話者如何得知對方身分。",
                        "改為一般稱呼（如「姑娘」「住進來的人家」）或補寫得知來源",
                        confidence=0.80,
                        term=term, source_type="無來源",
                    ))
                continue
            # 其他專有名詞（殘鎖、魂鎖、私印等）：若是首次在限知敘事中直接斷言其全稱
            if re.search(r"絕不是|這是一道|那枚|正是|便是|竟是", sent):
                diags.append(_diag(
                    "N-KNOW-TERM", "CONT", "warning", seq, pi,
                    sent.strip()[:60],
                    f"無來源專詞：此處首次直接斷言專稱「{term}」，但前文沒有出現過該名稱，也無刻字、他人告知或推測語氣。",
                    f"補寫前文見聞／他人告知，或改為推測描述（不直接給出「{term}」全稱）",
                    confidence=0.83,
                    term=term, source_type="無來源",
                ))
    return diags
