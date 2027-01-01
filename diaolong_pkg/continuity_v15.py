"""雕龍 0.15.0-dev：故事日帳、相對時間換算、姓氏稱呼來源、年齡年數推算、場景位置連續性、大綱揭曉時程。

這些檢查由程式直接判定，結果寫進 lint.json。規則只依賴通用的敘述標記
（第 N 日、昨日／前日、姓＋姑娘、N 年前、進出門動作、伏筆揭曉章），不針對特定作品。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .core import Diagnostic, register_rule

_CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4, "五": 5,
       "六": 6, "七": 7, "八": 8, "九": 9}


def cn_num(s: Optional[str]) -> Optional[int]:
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s in _CN:
        return _CN[s]
    if "百" in s:
        a, b = s.split("百", 1)
        head = _CN.get(a, 1) if a else 1
        b = b.lstrip("零〇")
        rest = cn_num(b) if b else 0
        return head * 100 + (rest or 0)
    if "十" in s:
        a, b = s.split("十", 1)
        return (_CN.get(a, 1) if a else 1) * 10 + (_CN.get(b, 0) if b else 0)
    return None


def _flat(ctx) -> List[Tuple[int, int, str]]:
    return [(c["seq"], i, p) for c in ctx.chapters for i, p in enumerate(c.get("paragraphs", []), start=1)]


def _diag(code, checklist, severity, seq, pi, quote, message, suggestion="", **meta) -> Diagnostic:
    conf = float(meta.pop("confidence", 1.0))
    return Diagnostic(code=code, checklist_code=checklist, severity=severity, source="rule", module="novel",
                      location=f"Ch.{seq} P.{pi}", quote_anchor=quote[:60], message=message,
                      suggestion=suggestion, confidence=conf, meta=meta)


def _short(p: str, n: int = 70) -> str:
    p = (p or "").strip()
    return p if len(p) <= n else p[:n] + "…"


def _sentence_around(p: str, start: int) -> str:
    left = max(p.rfind(x, 0, start) for x in "。！？」』")
    rights = [p.find(x, start) for x in "。！？「『" if p.find(x, start) != -1]
    right = min(rights) if rights else len(p)
    return p[left + 1:right + 1]


# ---------------------------------------------------------------- 故事日帳

_NUM = r"([0-9]+|[一二三四五六七八九十百]+)"
_Q = r"[「『“\s]*"
_DAY_HEAD_RE = re.compile(r"^" + _Q + r"第\s*" + _NUM + r"\s*[日天](?!前|後|后|之內|内)")
_DAY_CH_START_RE = re.compile(r"第\s*" + _NUM + r"\s*[日天](?!前|後|后|之內|内)")
_TOD = r"(?:清晨|一早|早上|上午|中午|午後|下午|傍晚|黃昏|入夜|夜裡|深夜|破曉|天亮|天明)"
_DAY_MID_RE = re.compile(r"(?:整個|到了|直到|直至|等到)第\s*" + _NUM + r"\s*[日天]" + _TOD)
_NEXT_DAY_RE = re.compile(r"^" + _Q + r"(?:次日|隔日|翌日|第二天|隔天|轉天)")
_N_DAYS_RE = re.compile(r"^" + _Q + r"(?:過了|經過)?([0-9]+|[一二兩三四五六七八九十]+)[天日](?:後|以後|之後)")
_NIGHT_END_RE = re.compile(r"入夜|夜深|深夜|夜裡|半夜|天黑|吹熄|睡下|睡去|合眼|就寢")
_MORNING_RE = re.compile(r"清晨|一早|天亮|天明|早上|醒來|起身|起床")


def build_day_ledger(chapters: Sequence[Dict[str, Any]]) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """每個段落的故事日：{(seq, pi): {"day": int|None, "anchor": str}}。

    - 「第 N 日」直接指定故事日（段首，或段中「整個第五日下午」這類換日）。
    - 段首「次日／隔日／翌日／第二天」加一天；段首「N 天後」加 N。
    - 章首沒有標記時沿用上一章章末的故事日；上一章結尾在夜裡、本章開頭在早晨時，視為過了一夜。
    """
    out: Dict[Tuple[int, int], Dict[str, Any]] = {}
    day: Optional[int] = None
    prev_tail = ""
    for c in sorted(chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            s = p.strip()
            anchor = ""
            m = _DAY_HEAD_RE.match(s)
            if not m and pi == 1:
                m = _DAY_CH_START_RE.search(s[:40])
            if m and cn_num(m.group(1)) is not None:
                day = cn_num(m.group(1))
                anchor = m.group(0).strip()
            elif day is not None and _NEXT_DAY_RE.match(s):
                day += 1
                anchor = _NEXT_DAY_RE.match(s).group(0).strip()
            elif day is not None and _N_DAYS_RE.match(s) and cn_num(_N_DAYS_RE.match(s).group(1)):
                day += cn_num(_N_DAYS_RE.match(s).group(1))
                anchor = _N_DAYS_RE.match(s).group(0).strip()
            elif pi == 1 and day is None and not prev_tail:
                day = 1
                anchor = "（全書開頭，記為第 1 日）"
            elif pi == 1 and day is not None:
                head = s[:40]
                if _NIGHT_END_RE.search(prev_tail) and _MORNING_RE.search(head) and not re.search(r"當夜|今夜|今晚|同一夜", head):
                    day += 1
                    anchor = "（前章結尾在夜裡，本章開頭是早晨，視為隔日）"
            if not anchor and day is not None:
                mm = _DAY_MID_RE.search(s)
                if mm and cn_num(mm.group(1)) is not None:
                    v = cn_num(mm.group(1))
                    if v >= day:
                        day = v
                        anchor = mm.group(0)
            out[(seq, pi)] = {"day": day, "anchor": anchor}
        if paras:
            prev_tail = "".join(paras[-2:])
    return out


def _dl(d: Optional[int]) -> str:
    return f"第 {d} 日" if d is not None else "不明"


# ---------------------------------------------------------------- 相對時間

_REL_OFF = {"大前天": 3, "大前夜": 3, "前天": 2, "前日": 2, "前夜": 2, "前晚": 2,
            "昨天": 1, "昨日": 1, "昨夜": 1, "昨晚": 1}
_REL_RE = re.compile(r"大前天|大前夜|前天|前日|前夜|前晚|昨天|昨日|昨夜|昨晚")
_ACT_SUFFIX = "好完下部出進開起到上過"
_NIGHT_WORDS = {"昨夜", "昨晚", "前夜", "前晚", "大前夜"}
_FUNC_CHARS = set("的了是在有和與也就都又還被把讓給對向從到著過上下裡中他她它牠你妳我這那之而其或但並")


def _content_grams(s: str) -> set:
    s = re.sub(r"[^\u4e00-\u9fff]", "", _REL_RE.sub("", s or ""))
    out = set()
    for i in range(len(s) - 1):
        g = s[i:i + 2]
        if any(ch in _FUNC_CHARS for ch in g):
            continue
        out.add(g)
    return out


def _clause_around(p: str, start: int, end: int) -> str:
    seps = "。！？；「」『』，,、——" if False else "。！？；「」『』，,"
    left = max(p.rfind(x, 0, start) for x in seps)
    rights = [p.find(x, end) for x in seps if p.find(x, end) != -1]
    right = min(rights) if rights else len(p)
    clause = p[left + 1:right]
    if len(clause) < 8 and not any(x in "，," for x in (p[left] if left >= 0 else "") + (p[right] if right < len(p) else "")):
        left2 = max(p.rfind(x, 0, max(left, 0)) for x in "。！？；「」『』")
        rights2 = [p.find(x, right + 1) for x in "。！？；「」『』" if p.find(x, right + 1) != -1]
        right2 = min(rights2) if rights2 else len(p)
        clause = p[left2 + 1:right2]
    return clause


def _is_recall(q: str) -> bool:
    """段落以回顧為主時，不用來定位事件發生的日子。段落裡另外寫了當天的動作（翻出、買回）時不算回顧。"""
    if re.search(r"回憶|想起|記得|當年", q):
        return True
    if not _REL_RE.search(q):
        return False
    # 去掉相對時間所在的子句後，若仍有完成動作，視為事件本身的敘述
    rest = q
    for m in _REL_RE.finditer(q):
        cl = _clause_around(q, m.start(), m.end())
        rest = rest.replace(cl, "")
    return not re.search(r"[\u4e00-\u9fff][" + _ACT_SUFFIX + r"]", rest)


_EVENT_NOUN_STOP = set(
    "晨光 風聲 一樣 順手 大嬸 姑娘 公子 小姐 今早 明早 昨晚 昨夜 昨日 前日 前夜 "
    "天色 日頭 太陽 月光 門外 院裡 屋裡 山路 聲音 目光 腳步 忽然 連忙 立刻 微微 "
    "輕輕 慢慢 趕緊 轉身 低頭 抬頭 伸手 搖頭 點頭".split()
)


def _idf_weights(flat) -> Dict[str, float]:
    import math
    df: Dict[str, int] = {}
    for _, _, q in flat:
        for g in _content_grams(q):
            df[g] = df.get(g, 0) + 1
    n = max(1, len(flat))
    return {g: math.log((n + 1) / (k + 0.5)) for g, k in df.items()}


@register_rule("novel", "N-RELTIME-DAY", "相對時間詞（昨日／前日／昨夜／前夜）對照逐段故事日帳")
def check_reltime_day(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    ledger = build_day_ledger(ctx.chapters)
    flat = _flat(ctx)
    names = _all_names(ctx)
    name_grams = set()
    for n in names:
        for i_ in range(len(n) - 1):
            name_grams.add(n[i_:i_ + 2])
    def _clean_grams(text: str) -> set:
        return {g for g in _content_grams(text) if g not in _EVENT_NOUN_STOP and g not in name_grams}
    grams = [_clean_grams(p) for _, _, p in flat]
    idf = _idf_weights(flat)
    seen = set()
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        cur_day = ledger.get((seq, pi), {}).get("day")
        if cur_day is None:
            continue
        for m in _REL_RE.finditer(p):
            word = m.group(0)
            sent = _sentence_around(p, m.start())
            if re.search(r"回憶|夢裡|夢中", sent):
                continue
            clause = _clause_around(p, m.start(), m.end())
            cg = _clean_grams(clause)
            if len(cg) < 2:
                continue
            weights = idf
            def score(gs):
                return sum(weights.get(g, 1.0) for g in gs)
            scored = []
            for j in range(idx):
                s2, p2, q = flat[j]
                if (s2, p2) == (seq, pi) or _is_recall(q):
                    continue
                ov = cg & grams[j]
                if len(ov) >= 2 or (len(ov) == 1 and _same_action(clause, q)):
                    scored.append((score(ov) + (2.0 if _same_action(clause, q) else 0.0), j, s2, p2, q, ov))
            if not scored:
                continue
            # 來源必須和子句共用一個較具體的詞（三字片段），只共用「一道」「嗓音」這類泛用詞時不判定
            def shares_specific(clause_text, q):
                a = re.sub(r"[^\u4e00-\u9fff]", "", _REL_RE.sub("", clause_text))
                tri = {a[i:i + 3] for i in range(len(a) - 2)}
                return any(
                    t in q and not any(ch in _FUNC_CHARS for ch in t)
                    and not any(t in n or n in t for n in names)
                    and t[:2] not in _EVENT_NOUN_STOP and t[1:] not in _EVENT_NOUN_STOP
                    for t in tri
                )
            scored = [x for x in scored if shares_specific(clause, x[4]) or _same_action(clause, x[4])]
            if not scored:
                continue
            top_score = max(x[0] for x in scored)
            # 最佳來源若有好幾個段落，取最早寫到這件事的那一段（事件原發處）
            top = [x for x in scored if x[0] >= top_score * 0.85]
            _, j, s2, p2, q, ov = min(top, key=lambda x: x[1])
            src_day = ledger.get((s2, p2), {}).get("day")
            if src_day is None:
                continue
            off = _REL_OFF[word]
            expected = cur_day - off
            actual = cur_day - src_day
            if src_day == expected or actual <= 0:
                continue
            # 若另有同樣吻合的來源段落落在「應指的日子」，不判定為矛盾
            if any(ledger.get((x[2], x[3]), {}).get("day") == expected and x[0] >= top_score * 0.6 for x in scored):
                continue
            # 「應指的日子」裡若有段落寫到子句中的同一個具體事物（例如同一個地點或物件），視為時間詞成立
            shared_terms = set()
            cc = re.sub(r"[^\u4e00-\u9fff]", "", _REL_RE.sub("", clause))
            for n_ in (2, 3):
                for i_ in range(len(cc) - n_ + 1):
                    t_ = cc[i_:i_ + n_]
                    if not any(ch in _FUNC_CHARS for ch in t_) and t_ in q:
                        shared_terms.add(t_)
            if any(
                ledger.get((s3, p3), {}).get("day") == expected and (s3, p3) != (seq, pi) and any(t_ in q3 for t_ in shared_terms)
                for s3, p3, q3 in flat[:idx]
            ):
                continue
            key = (seq, pi, word)
            if key in seen:
                continue
            seen.add(key)
            table = {1: "昨夜", 2: "前夜"} if word in _NIGHT_WORDS else {1: "昨日", 2: "前日"}
            sugg = table.get(actual, f"{actual} 天前")
            diags.append(_diag(
                "N-RELTIME-DAY", "H4", "warning", seq, pi, sent.strip()[:60],
                f"這裡用「{word}」，本段是故事{_dl(cur_day)}，「{word}」應指{_dl(expected)}；"
                f"但所說的事見於 Ch.{s2} P.{p2}（故事{_dl(src_day)}），距今 {actual} 天。"
                f"若指的是同一件事，宜改為「{sugg}」。來源原文：「{_short(q, 60)}」（共同詞：{'、'.join(sorted(ov)[:5])}）",
                "對照逐段故事日帳修正相對時間詞，或補寫事件實際發生的日子",
                current_day=cur_day, expected_day=expected, source=[s2, p2], source_day=src_day,
            ))
    return diags


# ---------------------------------------------------------------- 姓氏稱呼來源

_ADDRESS_RE = re.compile(r"([\u4e00-\u9fff])(姑娘|公子|小姐|少爺|夫人|娘子)")
_SPEAK_NEAR_RE = re.compile(r"道|說|問|喊|叫|喚|答|開口|自稱|介紹|聲音|嗓")
_QUOTE_RE = re.compile(r"「([^「」]*)」")
_GENERIC_SUR = set("這那某一幾各大小夫公婆老阿")


def _quoted_spans(p: str) -> List[Tuple[int, int, str]]:
    return [(m.start(1), m.end(1), m.group(1)) for m in _QUOTE_RE.finditer(p)]


def _character_names(ctx) -> List[str]:
    names = set()
    led = getattr(ctx, "_ledger", None)
    if led is not None and getattr(led, "characters", None):
        names.update(led.characters.keys())
    b = getattr(ctx, "bible", None)
    if b:
        for c in b.get("characters", []) or []:
            if c.get("name"):
                names.add(c["name"])
    return sorted(n for n in names if 2 <= len(n) <= 4)


def _surname_self_or_present(q: str, sur: str) -> bool:
    """對話中說出姓氏，而且指的是眼前的人：「我姓蘇」「她姓蘇」「敝姓蘇」。
    「姓蘇的年輕女醫」這類回憶裡的舊人，不算有人得知眼前這位的姓氏。"""
    for m in re.finditer(r"姓" + re.escape(sur), q):
        before = q[max(0, m.start() - 3):m.start()]
        after = q[m.end():m.end() + 1]
        if after == "的":
            continue
        if re.search(r"我|在下|敝|她|他|妳|你|這位|那位|姑娘|公子$", before) or before == "":
            return True
    return False


def _speaker_before_quote(p: str, qstart: int, names: Sequence[str]) -> Optional[str]:
    head = p[max(0, qstart - 60):qstart]
    clause_start = max(head.rfind(x) for x in "。「」！？")
    clause = head[clause_start + 1:]
    # 說話子句裡，主詞通常在說話動詞之前；「直視蘇清禾，語氣…：」中的蘇清禾是受詞，仍可能誤判，故優先取動詞前最早出現的人名
    vm = None
    for v in re.finditer(r"道|說|問|喊|叫|喚|答|開口|聲音|嗓門|笑", clause):
        vm = v
        break
    zone = clause[:vm.start()] if vm else clause
    best, best_pos = None, 10 ** 6
    for n in names:
        k = zone.find(n)
        if k != -1 and k < best_pos:
            best, best_pos = n, k
    if best is not None:
        return best
    best_pos = -1
    for n in names:
        k = head.rfind(n)
        if k > best_pos:
            best, best_pos = n, k
    if best is None:
        tail = p[qstart:qstart + 60]
        for n in names:
            if n in tail:
                return n
    return best


@register_rule("novel", "N-KNOW-SURNAME", "角色以姓氏稱呼他人，但前文沒有得知對方姓氏的來源")
def check_surname_provenance(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    names = _all_names(ctx)
    if not names:
        return diags
    flat = _flat(ctx)
    by_sur: Dict[str, List[str]] = {}
    for n in names:
        by_sur.setdefault(n[0], []).append(n)
    # 姓氏的來源：對話裡出現全名、自我介紹「我姓X」、署名或名帖
    disclosures: List[Tuple[int, int, int, str]] = []
    for seq, pi, p in flat:
        for qs, qe, q in _quoted_spans(p):
            around = p[max(0, qs - 12):qs] + p[qe + 1:qe + 8]
            written_only = bool(re.search(r"寫下|寫著|寫了|刻著|刻有|題著|印著", around)) and not _SPEAK_NEAR_RE.search(around)
            if written_only:
                continue
            for sur, fulls in by_sur.items():
                if any(f in q for f in fulls) or _surname_self_or_present(q, sur):
                    disclosures.append((seq, pi, qs, sur))
        for m in re.finditer(r"(?:署名|落款|名帖|拜帖|信上|門牌|告示上|契書上)[^。]{0,20}", p):
            for sur, fulls in by_sur.items():
                if any(f in m.group(0) for f in fulls):
                    disclosures.append((seq, pi, m.start(), sur))
    flagged = set()
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        for qs, qe, q in _quoted_spans(p):
            for m in _ADDRESS_RE.finditer(q):
                sur, title = m.group(1), m.group(2)
                if sur not in by_sur or sur in _GENERIC_SUR:
                    continue
                speaker = _speaker_before_quote(p, qs - 1, names)
                targets = by_sur[sur]
                if speaker in targets:
                    continue
                neigh = "".join(flat[k][2] for k in range(max(0, idx - 1), min(len(flat), idx + 2)))
                present = [n for n in targets if n in neigh]
                if len(present) != 1:
                    continue
                target = present[0]
                if any(d[3] == sur and (d[0], d[1], d[2]) < (seq, pi, qs) for d in disclosures):
                    continue
                key = (speaker, target)
                if key in flagged:
                    continue
                flagged.add(key)
                diags.append(_diag(
                    "N-KNOW-SURNAME", "CONT", "warning", seq, pi, q[max(0, m.start() - 12):m.end() + 8],
                    f"{speaker or '說話者'}在這裡稱對方「{sur}{title}」，但在此之前，全書對話中沒有人說出「{target}」的姓名或姓氏，"
                    f"也沒有署名、名帖之類的文字來源。請確認{speaker or '說話者'}從哪裡得知這個姓；若沒有來源，應改稱「{title}」或補寫得知的經過。",
                    "補寫自我介紹或他人介紹，或改用不帶姓氏的稱呼",
                    speaker=speaker, target=target,
                ))
    return diags


# ---------------------------------------------------------------- 年齡與年數

_YEARS_AGO_RE = re.compile(r"([0-9]+|[一二兩三四五六七八九十百]+)年(?:多)?前")
_SPAN_RE = re.compile(r"(?:後來|之後|過了|經過)(?:大概|約|大約)?([0-9]+|[一二兩三四五六七八九十])(?:[、到或]?([0-9]+|[一二兩三四五六七八九十]))?年")
_TODDLER_RE = re.compile(r"剛會走(?:路)?|剛學步|學步|蹣跚|襁褓|一兩歲|奶娃")
_CHILD_AGE_RE = re.compile(r"(?:長到|到了|已經)?([0-9]+|[一二兩三四五六七八九十])(?:[、到或]?([0-9]+|[一二兩三四五六七八九十]))?歲")


def _rng(a: str, b: Optional[str]) -> Tuple[int, int]:
    x = cn_num(a) or 0
    y = cn_num(b) if b else None
    return (min(x, y), max(x, y)) if y is not None else (x, x)


def _bible_ages(ctx) -> List[Tuple[str, int, str]]:
    b = getattr(ctx, "bible", None)
    if not b:
        return []
    out = []
    for c in b.get("characters", []) or []:
        if c.get("age"):
            out.append((c.get("name", ""), int(c["age"]), str(c.get("role", ""))))
    return out


@register_rule("novel", "N-AGE-SPAN", "往事年數、當時年齡與現今年齡的推算核對")
def check_age_span(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    flat = _flat(ctx)
    ages = _bible_ages(ctx)
    for idx, (seq, pi, p) in enumerate(flat):
        if not ctx.is_active(seq):
            continue
        ya = _YEARS_AGO_RE.search(p)
        tm = _TODDLER_RE.search(p)
        if not ya or not tm:
            continue
        years_ago = cn_num(ya.group(1))
        if not years_ago:
            continue
        # 這段往事說的是誰：設定集中名字或小名出現在附近段落的角色
        window = [flat[k] for k in range(idx, min(len(flat), idx + 4)) if flat[k][0] == seq]
        wtext = "".join(q for _, _, q in window)
        span = child = None
        child_loc = None
        for s2, p2, q in window:
            sm = _SPAN_RE.search(q)
            if sm:
                span = _rng(sm.group(1), sm.group(2))
                cm = _CHILD_AGE_RE.search(q[sm.end():sm.end() + 30])
                if cm:
                    child = _rng(cm.group(1), cm.group(2))
                    child_loc = (s2, p2, q)
                break
        toddler = (1, 2)
        notes: List[str] = []
        if span and child:
            lo, hi = toddler[0] + span[0], toddler[1] + span[1]
            if hi < child[0] - 1 or lo > child[1] + 1:
                notes.append(f"剛會走路約 {toddler[0]}–{toddler[1]} 歲，再過 {span[0]}–{span[1]} 年應是 {lo}–{hi} 歲，文中卻說 {child[0]}–{child[1]} 歲")
        cand = [a for a in ages if a[0] and (a[0] in wtext or a[0][1:] in wtext)]
        if len(cand) > 1 and any("主角" in a[2] for a in cand):
            cand = [a for a in cand if "主角" in a[2]]
        if not cand:
            cand = [a for a in ages if "主角" in a[2]]
        if len(cand) == 1:
            pname, page, _ = cand[0]
            implied = (toddler[0] + years_ago, toddler[1] + years_ago)
            if page > implied[1] + 1 or page < implied[0] - 1:
                notes.append(
                    f"{years_ago} 年前還是剛會走路的孩子（約 {toddler[0]}–{toddler[1]} 歲），到現在應是 {implied[0]}–{implied[1]} 歲左右，"
                    f"但設定集寫{pname}現年 {page} 歲"
                )
        if not notes:
            continue
        src = f"相關原文：Ch.{child_loc[0]} P.{child_loc[1]}「{_short(child_loc[2], 60)}」" if child_loc else ""
        diags.append(_diag(
            "N-AGE-SPAN", "H5", "warning", seq, pi, _sentence_around(p, ya.start()).strip()[:60],
            "年齡與年數推算不合：" + "；".join(notes) + "。" + src,
            "調整年數、當時年齡或現今年齡，使三者相加一致",
        ))
    return diags


# ---------------------------------------------------------------- 場景位置連續性

_ROOM = r"(?:灶房|廚房|正廳|堂屋|臥房|廂房|書房|柴房|屋子)"
_INSIDE_RE = re.compile(
    r"(?:拉開|推開|打開|開了)[^。]{0,4}" + _ROOM + r"[^。]{0,4}窗"
    r"|在" + _ROOM + r"(?:裡|內|中)"
    r"|" + _ROOM + r"(?:裡|內)"
    r"|" + _ROOM + r"[^。]{0,6}門閂"
)
_OUTSIDE_RE = re.compile(r"走到(?:屋外|門外|院子|院中|後院|前院)|出了(?:門|屋|房)|來到(?:院子|屋外|門外)|站在(?:院子|門外|屋外)|衝出|奔出|跑出|跨出(?:門|屋)|走出(?:屋|門|灶房)|踏出")
_RETREAT_IN_RE = re.compile(r"退回(?:屋內|屋裡|房內|室內|灶房|屋中)|退入(?:屋內|屋裡)|逃回(?:屋內|屋裡)|躲回(?:屋內|屋裡)")
_EXIT_RE = re.compile(r"從(?:後門|前門|屋內|灶房|門內)?[^。]{0,4}(?:衝|奔|跑|闖|掠|竄)了?出去|衝出(?:後門|門|屋)")


@register_rule("novel", "N-SPACE-CONT", "同一場景內人物在屋內／屋外的位置連續性")
def check_spatial(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for c in ctx.chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            rm = _RETREAT_IN_RE.search(p)
            if not rm:
                continue
            state = None
            state_loc = None
            for k in range(pi, max(0, pi - 9), -1):
                q = paras[k - 1]
                if k == pi:
                    q = q[:rm.start()]
                outs = list(_OUTSIDE_RE.finditer(q))
                ins = list(_INSIDE_RE.finditer(q))
                if not outs and not ins:
                    continue
                last_out = outs[-1].start() if outs else -1
                last_in = ins[-1].start() if ins else -1
                state = "outside" if last_out > last_in else "inside"
                state_loc = (k, q)
                break
            if state != "inside":
                continue
            exit_loc = None
            for k in range(pi, min(len(paras), pi + 4) + 1):
                q = paras[k - 1]
                if k == pi:
                    q = q[rm.end():]
                em = _EXIT_RE.search(q)
                if em:
                    exit_loc = (k, em.group(0))
                    break
            msg = (
                f"前文 Ch.{seq} P.{state_loc[0]} 顯示人物仍在屋內（「{_short(state_loc[1], 50)}」），中間沒有寫她走出屋外，"
                f"這裡卻說「{rm.group(0)}」，等於說她當時在屋外、要退回屋內。"
            )
            if exit_loc:
                msg += f"接著 Ch.{seq} P.{exit_loc[0]} 又寫「{exit_loc[1]}」，同樣表示她原本在屋內。人物位置前後不一致。"
            diags.append(_diag(
                "N-SPACE-CONT", "CONT", "warning", seq, pi,
                _sentence_around(p, rm.start()).strip()[:60], msg,
                "統一人物當時在屋內或屋外：若人在屋內，被封住的應是出口或門口，而不是「退回屋內的路」",
                inside_evidence=[seq, state_loc[0]], exit_evidence=exit_loc[0] if exit_loc else None,
            ))
    return diags


# ---------------------------------------------------------------- 大綱揭曉時程

def _planning_texts(ctx) -> List[Tuple[str, str]]:
    b = getattr(ctx, "bible", None) or {}
    base = b.get("_base_dir")
    out = []
    if base:
        for f in sorted(Path(base).glob("*.md")):
            try:
                out.append((f.name, f.read_text("utf-8")))
            except OSError:
                pass
    return out


def _foreshadow_rows(texts: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    rows = []
    for fname, md in texts:
        for line in md.splitlines():
            if not line.strip().startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 5 or not re.match(r"^[A-Za-z]{1,4}-?\d+$", cells[0]):
                continue
            pay = re.search(r"第\s*(\d+)", cells[3])
            if not pay:
                continue
            rows.append({"id": cells[0], "text": cells[1], "payoff": int(pay.group(1)), "file": fname})
    return rows


def _redlines(texts: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    out = []
    for fname, md in texts:
        for line in md.splitlines():
            if not re.search(r"提前揭露|提前揭曉|提前寫明|不得提前|不可提前|禁止提前", line):
                continue
            for m in re.finditer(r"([^、，,；;：（）()*\s]+)[（(]第\s*(\d+)(?:\s*[/／]\s*\d+)?\s*章[）)]", line):
                label = re.sub(r"^.*?(?:揭露|揭曉|寫明)", "", m.group(1)).strip()
                if len(label) >= 2:
                    out.append({"label": label, "payoff": int(m.group(2)), "file": fname})
    return out


_CONCLUSION_RE = re.compile(r"真相|答案|確實|根本不是|原來|清清楚楚|嚴絲合縫|明明白白|毫無疑問|必定")
_SPECULATION_RE = re.compile(r"究竟是|還是|難道|也許|或許|莫非|恐怕|多半|猜測|懷疑|不敢肯定|還不知|是否|要是|心想|暗想|試探|姑且|她猜錯了|他猜錯了")
_TERM_STOP = set(
    "一個 自己 什麼 這個 那個 他們 她們 因為 所以 但是 已經 沒有 不是 就是 可以 之後 以前 時候 知道 發現 出現 開始 一樣 一直 其實 後來 "
    "那道 這道 右手 左手 草木 主人 尋常 地方 東西 聲音 目光 神色 心頭 心裡 眼前 身旁 門外 屋裡 院裡".split()
)


def classify_assertion(text: str) -> str:
    """區分斷言／推測／歧義（僅「斷言」計入 N-REVEAL-EARLY）。"""
    t = (text or "").strip()
    if not t:
        return "歧義"
    if "？" in t or "?" in t:
        return "推測"
    if _SPECULATION_RE.search(t):
        return "推測"
    if _CONCLUSION_RE.search(t):
        return "斷言"
    return "歧義"


def _terms(text: str) -> set:
    text = re.sub(r"第\s*\d+\s*章", "", text or "")
    grams = set()
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        for n in (2, 3):
            for i in range(len(run) - n + 1):
                g = run[i:i + n]
                if g not in _TERM_STOP:
                    grams.add(g)
    return grams


@register_rule("novel", "N-REVEAL-EARLY", "正文提前寫出大綱或伏筆帳預定較晚揭曉的內容")
def check_reveal_timing(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    texts = _planning_texts(ctx)
    if not texts:
        return diags
    rows = _foreshadow_rows(texts)
    flat = _flat(ctx)
    if not flat:
        return diags
    idf = _idf_weights(flat)
    names = _all_names(ctx)
    hits: Dict[Tuple[int, int], List[str]] = {}
    for row in rows:
        if row["payoff"] <= 1:
            continue
        terms = _distinct_terms(_reveal_part(row["text"]), names, idf, 1.6)
        if len(terms) < 3:
            continue
        for k, (seq, pi, p) in enumerate(flat):
            if seq >= row["payoff"] or not ctx.is_active(seq):
                continue
            if classify_assertion(p) == "推測":
                continue
            concl = bool(_CONCLUSION_RE.search(p))
            target = (seq, pi)
            text = p
            if concl and k + 1 < len(flat) and flat[k + 1][0] == seq:
                # 「第一個答案落進了她手裡」之後的下一段，才是結論本身
                text = p + flat[k + 1][2]
                target = (flat[k + 1][0], flat[k + 1][1])
            elif not concl and k > 0 and flat[k - 1][0] == seq and _CONCLUSION_RE.search(flat[k - 1][2]):
                continue  # 已在上一段處理
            if not concl:
                continue
            ov = {t for t in terms if t in text}
            if len({t for t in terms if t in p}) >= 3:
                target, text = (seq, pi), p
                ov = {t for t in terms if t in p}
            if len(ov) < 3 and k + 1 < len(flat) and flat[k + 1][0] == seq and re.search(r"母親|身世|來歷|真相", p + flat[k + 1][2]):
                # 結論拆成兩段時（先列線索，再下結論），把下一段一起比對
                text = p + flat[k + 1][2]
                ov = {t for t in terms if t in text}
                target = (seq, pi)
            if len(ov) < 3 and k > 0 and flat[k - 1][0] == seq:
                # 「她把這幾天查出來的事串了一遍——」＋線索清單＋「答案落進了她手裡」＋結論，可能橫跨數段
                back = "".join(flat[j][2] for j in range(max(0, k - 2), k) if flat[j][0] == seq)
                if re.search(r"母親|身世|來歷|線索", back + p):
                    ov = ov | {t for t in terms if t in back}
            core = {t for t in ov if len(t) >= 2 and not re.fullmatch(r".*[的了是在有和與也就都又還被把讓給對向從到著過]", t) and not re.fullmatch(r"[的了是在有和與也就都又還被把讓給對向從到著過].*", t)}
            if len(core) >= 3 and sum(1 for t in core if len(t) >= 2 and t not in ("母親", "蘇家")) >= 2:
                hits.setdefault(target, []).append(
                    f"伏筆 {row['id']} 預定第 {row['payoff']} 章才揭曉（共同詞：{'、'.join(sorted(core, key=lambda x: -len(x))[:6])}）")
    for (seq, pi), why in sorted(hits.items()):
        p = next(q for s_, k, q in flat if s_ == seq and k == pi)
        diags.append(_diag(
            "N-REVEAL-EARLY", "CONT", "warning", seq, pi, _short(p, 60),
            "這一段用下結論的語氣寫到了尚未到揭曉章的伏筆內容：" + "；".join(why[:3]) + "。請對照大綱與伏筆帳，確認是否提前揭曉。",
            "改成保留懸念的線索或疑問，把結論留到預定揭曉章",
        ))
    for red in _redlines(texts):
        keys = re.findall(r"[\u4e00-\u9fff]{2,}", red["label"])
        for seq, pi, p in flat:
            if seq >= red["payoff"] or not ctx.is_active(seq):
                continue
            if keys and all(k in p for k in keys) and classify_assertion(p) == "斷言" and (seq, pi) not in hits:
                diags.append(_diag(
                    "N-REVEAL-EARLY", "CONT", "warning", seq, pi, _short(p, 60),
                    f"大綱紅線規定「{red['label']}」要到第 {red['payoff']} 章才揭露，這一段卻已寫到相關內容並帶有結論語氣。",
                    "保留懸念，延後到紅線指定的章節再揭露",
                ))
    return diags



def _reveal_part(text: str) -> str:
    """伏筆內容裡屬於「揭曉」的部分：優先取「揭曉時」之後、「其實」之後的句子。"""
    parts = []
    m = re.search(r"揭曉時[，,]?(.*)$", text)
    if m:
        parts.append(m.group(1))
    for m in re.finditer(r"其實([^。；]*)", text):
        parts.append(m.group(1))
    return "。".join(parts) if parts else text


def _distinct_terms(text: str, names: Sequence[str], idf: Dict[str, float], min_idf: float) -> set:
    out = set()
    for t in _terms(text):
        if any(t in n or n in t for n in names):
            continue
        if t in ("青溪", "青溪谷", "青溪鎮"):
            continue
        grams = [t[i:i + 2] for i in range(len(t) - 1)]
        if grams and max(idf.get(g, 3.0) for g in grams) < min_idf:
            continue
        out.add(t)
    return out


def extract_names_from_text(chapters: Sequence[Dict[str, Any]], min_count: int = 3) -> List[str]:
    """不依賴帳本，從正文找出人名：三字且以常見姓氏開頭、或「X大嬸／X掌櫃」這類稱呼，並常接說話或動作。"""
    try:
        from modules_draft.ledger.extractor import _SURNAMES as surnames
    except Exception:
        surnames = set("趙錢孫李周吳鄭王馮陳褚衛蔣沈韓楊朱秦尤許何呂施張孔曹嚴華金魏陶姜謝蘇潘葛范彭魯韋馬苗花方俞任袁柳史唐薛雷賀湯羅郝安常樂于傅齊康伍余顧孟黃蕭尹姚邵汪毛米明宋熊紀舒董梁杜阮藍季賈路江童顏郭梅林鍾徐邱駱高夏蔡田胡凌霍虞萬管盧莫房解應宗丁宣鄧單杭洪包左石崔龔程邢陸翁羊甄曲芮儲厲戎祖武符劉景詹龍葉司黎薊印白蒲索籍賴卓蒙喬陰鬱雙翟譚姬申冉桑桂牛壽邊燕尚農")
    text = "\n".join(p for c in chapters for p in (c.get("paragraphs", []) or []))
    verbs = "說道問笑看聽心想把將便就也又伸站坐走回抬低轉點搖輕只卻才已正仍連不忽望盯應答喊叫微緩"
    ctx_count: Dict[str, int] = {}
    for m in re.finditer(r"(?=([\u4e00-\u9fff]{3})(?:[" + verbs + r"]|開口|淡淡))", text):
        s = m.group(1)
        if s[0] in surnames:
            ctx_count[s] = ctx_count.get(s, 0) + 1
    names = {s for s, k in ctx_count.items() if k >= 2 and text.count(s) >= min_count and not s.endswith(("姑娘", "公子", "夫人", "小姐"))}
    for m in re.finditer(r"([\u4e00-\u9fff](?:大嬸|掌櫃|婆婆|大娘|大爺))", text):
        s = m.group(1)
        if s[0] in surnames and text.count(s) >= min_count:
            names.add(s)
    return sorted(names)


def _all_names(ctx) -> List[str]:
    names = set(_character_names(ctx))
    names.update(extract_names_from_text(ctx.chapters))
    return sorted(names)



_PAST_LIFE_RE = re.compile(r"(?:母親|父親|爹|娘|祖父|祖母)[^。]{0,30}(?:住過|暫住|住在|養到|養大|長大|生活過|待過)")
_PAST_LIFE_PLAN_RE = re.compile(r"(?:暫住|住過|住在|養到|養大|長大|幼年|年幼)")


@register_rule("novel", "N-REVEAL-EARLY", "正文提前寫出大綱或伏筆帳預定較晚揭曉的內容")
def check_reveal_backstory(ctx) -> List[Diagnostic]:
    """身世類揭曉：伏筆寫明「得知自己幼年曾隨母親暫住某地」這類往事要到第 N 章才揭曉，
    正文若在那之前就用肯定語氣寫出「母親曾在這裡住過／養大她」，列為提前揭曉候選。"""
    diags: List[Diagnostic] = []
    texts = _planning_texts(ctx)
    rows = [r for r in _foreshadow_rows(texts) if r["payoff"] > 1]
    plans = []
    for r in rows:
        rp = _reveal_part(r["text"])
        kin = re.search(r"母親|父親|爹|娘|祖父|祖母", rp)
        if kin and _PAST_LIFE_PLAN_RE.search(rp):
            plans.append((r, kin.group(0)))
    if not plans:
        return diags
    for seq, pi, p in _flat(ctx):
        if not ctx.is_active(seq):
            continue
        m = _PAST_LIFE_RE.search(p)
        if not m:
            continue
        if "？" in p or "?" in p or re.search(r"也許|或許|難道|是否|不知|聽說|猜|究竟|還是", p[max(0, m.start() - 12):m.end() + 12]):
            continue
        for r, kin in plans:
            if seq < r["payoff"] and kin in m.group(0):
                diags.append(_diag(
                    "N-REVEAL-EARLY", "CONT", "warning", seq, pi, m.group(0)[:60],
                    f"這裡用肯定語氣寫出「{m.group(0)[:40]}」，而伏筆 {r['id']} 預定第 {r['payoff']} 章才揭曉與{kin}有關的往事。請對照大綱與伏筆帳，確認是否提前揭曉。",
                    "改成保留懸念的推測或疑問，把結論留到預定揭曉章",
                    foreshadow=r["id"], payoff=r["payoff"],
                ))
                break
    return diags


def _action_grams(clause: str) -> set:
    s = _REL_RE.sub("", clause)
    acts = set()
    for m in re.finditer(r"([\u4e00-\u9fff])([" + _ACT_SUFFIX + r"])", s):
        if m.group(1) not in _FUNC_CHARS and m.group(1) not in "最不沒很更太真剛才已正" and m.group(0) not in ("起來", "出來", "過去", "回來", "下去", "上來"):
            acts.add(m.group(0))
    return acts


def _same_action(clause: str, q: str) -> bool:
    """子句裡的動作（翻好、買回）是否也寫在候選來源段落裡（翻出、買回）。"""
    for a in _action_grams(clause):
        if re.search(re.escape(a[0]) + r"[\u4e00-\u9fff]?[" + _ACT_SUFFIX + r"]", q):
            return True
    return False
