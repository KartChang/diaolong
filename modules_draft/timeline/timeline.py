"""Cross-chapter timeline consistency candidate generator (draft module).

Standalone, stdlib only. Given ordered chapters of one work, it extracts time
expressions, builds a per-work timeline with confidence, and emits compact
*candidate* packets (<= 400 chars) for an AI judge. It never issues verdicts.

See README.md for the API.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

PACKET_LIMIT = 400

# --------------------------------------------------------------------------
# Numbers
# --------------------------------------------------------------------------

_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "两": 2, "三": 3, "四": 4,
             "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_NUM = r"[0-9０-９零〇一二兩两三四五六七八九十廿卅]+"


def cn2int(s: str) -> Optional[int]:
    """Parse Arabic or Chinese numerals up to 9999 (十一, 二十三, 兩百, 廿三...)."""
    if s is None:
        return None
    s = s.strip().translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if s[0] in "廿卅":
        base = 20 if s[0] == "廿" else 30
        rest = s[1:]
        if not rest:
            return base
        if rest in _CN_DIGIT:
            return base + _CN_DIGIT[rest]
        return None
    total, section, num = 0, 0, None
    units = {"十": 10, "百": 100, "千": 1000}
    for ch in s:
        if ch in _CN_DIGIT:
            num = _CN_DIGIT[ch]
        elif ch in units:
            section += (num if num is not None else 1) * units[ch]
            num = None
        else:
            return None
    total = section + (num or 0)
    return total


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------

@dataclass
class Paragraph:
    pid: str            # e.g. "P12"
    index: int          # 1-based order within chapter
    text: str


@dataclass
class Chapter:
    seq: int            # reading order / display position
    title: str
    paragraphs: List[Paragraph]
    work_id: str = ""


@dataclass
class Mention:
    kind: str           # abs_date | tod | clock | relative | countdown | remaining | duration | weekday
    text: str
    seq: int
    pid: str
    para_index: int
    start: int
    end: int
    order: int = 0      # global order in the work
    # normalized values
    month: Optional[int] = None
    day: Optional[int] = None
    lunar: bool = False
    year_label: str = ""
    minute: Optional[int] = None        # clock minute of day (exact)
    tod_lo: Optional[int] = None        # time-of-day window, minutes
    tod_hi: Optional[int] = None
    tod_label: str = ""
    rel_days: Optional[int] = None      # relative day offset from "now"
    rel_kind: str = ""                  # past_ref | transition | same_day | future_ref
    seconds: Optional[int] = None       # countdown remaining / duration / remaining
    unit: str = ""
    role: str = "scene"                 # scene | reference | scheduled | habitual | flashback | dream | quoted_doc | frozen | duration
    confidence: float = 0.5
    notes: List[str] = field(default_factory=list)

    def loc(self) -> str:
        return f"{self.seq} {self.pid}"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TimelinePoint:
    order: int
    seq: int
    pid: str
    day_lo: int
    day_hi: int
    minute_lo: Optional[int]
    minute_hi: Optional[int]
    label: str
    confidence: float
    source: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Candidate:
    cid: str
    kind: str           # countdown_vs_clock | time_backwards | date_backwards | relative_date | remaining_vs_elapsed
    confidence: float
    location: str
    related: List[str]
    packet: str
    question: str
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class WorkTimeline:
    work_id: str
    chapters: List[int]
    mentions: List[Mention]
    timeline: List[TimelinePoint]
    candidates: List[Candidate]
    stats: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "work_id": self.work_id,
            "chapters": self.chapters,
            "mentions": [m.to_dict() for m in self.mentions],
            "timeline": [t.to_dict() for t in self.timeline],
            "candidates": [c.to_dict() for c in self.candidates],
            "stats": self.stats,
        }


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

_P_MARK = re.compile(r"^\s*\[(P\d+)\]\s?(.*)$")
_META_LINE = re.compile(r"^\s*(?:-\s*)?(?:slug|manifest seq|chapter_no|分級|內容提醒|meta|來源)[：:]")


def _paragraphs_from_text(text: str) -> List[Paragraph]:
    paras: List[Paragraph] = []
    lines = text.splitlines()
    marked = any(_P_MARK.match(l) for l in lines)
    if marked:
        for l in lines:
            m = _P_MARK.match(l)
            if m:
                paras.append(Paragraph(m.group(1), len(paras) + 1, m.group(2).strip()))
        return paras
    # plain text: drop markdown title / metadata header lines, split on blank lines
    blocks = re.split(r"\n\s*\n", text)
    for b in blocks:
        b = b.strip()
        if not b or b.startswith("#") or _META_LINE.match(b):
            continue
        paras.append(Paragraph(f"P{len(paras) + 1}", len(paras) + 1, b))
    return paras


def normalize_chapters(chapters: Sequence[Any], work_id: str = "") -> List[Chapter]:
    """Accept dicts (diaolong raw JSON: seq/chapter_title/paragraphs), strings, or (seq, text)."""
    out: List[Chapter] = []
    for i, c in enumerate(chapters, start=1):
        if isinstance(c, Chapter):
            out.append(c)
            continue
        if isinstance(c, str):
            out.append(Chapter(i, "", _paragraphs_from_text(c), work_id))
            continue
        if isinstance(c, (tuple, list)) and len(c) == 2:
            out.append(Chapter(int(c[0]), "", _paragraphs_from_text(str(c[1])), work_id))
            continue
        if isinstance(c, dict):
            seq = c.get("seq", c.get("chapter_no", i))
            try:
                seq = int(seq)
            except (TypeError, ValueError):
                seq = i
            title = str(c.get("chapter_title", c.get("title", "")))
            if "paragraphs" in c and isinstance(c["paragraphs"], list):
                paras = []
                for p in c["paragraphs"]:
                    p = str(p)
                    m = _P_MARK.match(p)
                    if m:
                        paras.append(Paragraph(m.group(1), len(paras) + 1, m.group(2).strip()))
                    elif p.strip():
                        paras.append(Paragraph(f"P{len(paras) + 1}", len(paras) + 1, p.strip()))
            else:
                paras = _paragraphs_from_text(str(c.get("text", c.get("content", ""))))
            out.append(Chapter(seq, title, paras, work_id or str(c.get("slug", ""))))
            continue
        raise TypeError(f"unsupported chapter type: {type(c)!r}")
    return out


_FNAME = re.compile(r"^(?P<slug>.+?)_(?P<num>\d+)\.(?:txt|md)$")


def load_chapter_files(paths: Sequence[Union[str, Path]], work_id: str = "") -> List[Chapter]:
    """Load chapter text files; order by the trailing number in the filename when present."""
    items = []
    for p in paths:
        p = Path(p)
        m = _FNAME.match(p.name)
        num = int(m.group("num")) if m else len(items) + 1
        items.append((num, p))
    items.sort(key=lambda x: x[0])
    chapters = []
    for num, p in items:
        text = p.read_text("utf-8")
        title = ""
        for l in text.splitlines():
            if l.startswith("#"):
                title = l.lstrip("# ").strip()
                break
        chapters.append(Chapter(num, title, _paragraphs_from_text(text), work_id))
    return chapters


def group_chapter_dir(directory: Union[str, Path]) -> Dict[str, List[Path]]:
    """Group <slug>_<nn>.txt|md files in a directory by slug."""
    groups: Dict[str, List[Path]] = {}
    for p in sorted(Path(directory).iterdir()):
        m = _FNAME.match(p.name)
        if m:
            groups.setdefault(m.group("slug"), []).append(p)
    return groups


# --------------------------------------------------------------------------
# Lexicons
# --------------------------------------------------------------------------

# time-of-day windows in minutes of day; values >1440 mean after midnight
TOD_WINDOWS: List[Tuple[str, int, int]] = [
    ("天剛亮", 300, 390), ("天還沒亮", 240, 360), ("天色漸漸泛白", 270, 360),
    ("破曉", 270, 360), ("拂曉", 240, 360), ("黎明", 270, 390), ("清晨", 300, 480),
    ("一大早", 330, 510), ("一早", 330, 510), ("早晨", 360, 540), ("早上", 360, 600),
    ("上午", 480, 720), ("正午", 690, 780), ("中午", 660, 810), ("下午", 780, 1080),
    ("日頭偏西", 900, 1050), ("黃昏", 1020, 1140), ("傍晚", 1020, 1140),
    ("入夜", 1110, 1260), ("晚上", 1080, 1410), ("夜裡", 1140, 1440), ("夜幕", 1080, 1260),
    ("深夜", 1320, 1560), ("半夜", 1380, 1620), ("凌晨", 0, 300), ("今晚", 1080, 1410),
    ("今夜", 1080, 1410),
]
SHICHEN = {
    "子時": (1380, 60), "丑時": (60, 180), "寅時": (180, 300), "卯時": (300, 420),
    "辰時": (420, 540), "巳時": (540, 660), "午時": (660, 780), "未時": (780, 900),
    "申時": (900, 1020), "酉時": (1020, 1140), "戌時": (1140, 1260), "亥時": (1260, 1380),
}
NIGHT_WORDS = {"晚上", "夜裡", "深夜", "半夜", "入夜", "夜幕", "今晚", "今夜", "子夜"}
MORNING_WORDS = {"天剛亮", "清晨", "一早", "一大早", "早晨", "早上", "上午", "黎明", "拂曉", "破曉"}

LUNAR_MONTHS = {"正月": 1, "冬月": 11, "臘月": 12, "腊月": 12}

FLASHBACK_RE = re.compile(r"回憶|回想|想起|記得|想起了|腦海|夢裡|夢中|夢見|做夢|當年|那年|從前|以前|多年前|[一二三四五六七八九十百千0-9]+年前|往事|那時候|那時")
DREAM_RE = re.compile(r"夢裡|夢中|夢見|做夢|夢到")
HABITUAL_RE = re.compile(r"每天|每年|每日|每晚|照例|向來|總是|從來|平常|平時|習慣")
FROZEN_RE = re.compile(r"停擺|停住|永遠停|不跳|停止|停在[^，。]{0,6}(?:分|點)")
PAST_AGO_RE = re.compile(r"[一二三四五六七八九十百千0-9]+(?:年|個月|天|日)前")

# --------------------------------------------------------------------------
# Extraction patterns
# --------------------------------------------------------------------------

_MONTH = r"(?:正月|臘月|腊月|冬月|" + _NUM + r"月)"
RE_ABS_DATE = re.compile(
    r"(?:(?P<year>民國" + _NUM + r"年|[0-9]{4}年)\s*)?"
    r"(?P<lunar>農曆|陰曆|舊曆)?"
    r"(?P<month>" + _MONTH + r")"
    r"(?P<chu>初)?(?P<day>" + _NUM + r")[日號]"
)
# lunar-style dates may omit 日 (臘月二十八); require the day numeral to follow immediately.
RE_LUNAR_NODAY = re.compile(r"(?P<month>正月|臘月|腊月|冬月)(?P<chu>初)?(?P<day>" + _NUM + r")(?![日號個次回年月日天])")
RE_WEEKDAY = re.compile(r"(?:星期|禮拜|週|周)(?P<wd>[一二三四五六日天])")

_PERIOD = r"(?:凌晨|清晨|早上|早晨|上午|中午|正午|下午|傍晚|晚上|夜裡|深夜|半夜|子夜|今晚|今夜)"
RE_CLOCK_CN = re.compile(
    r"(?P<period>" + _PERIOD + r")?\s*"
    r"(?P<hour>" + _NUM + r")點"
    r"(?:(?P<half>半)|(?P<zheng>整)|零(?P<ling>" + _NUM + r")分?|(?P<min>" + _NUM + r")分)?"
)
RE_CLOCK_HM = re.compile(r"(?<![0-9:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?::(?P<s>[0-5]\d))?(?![0-9:])")
RE_CLOCK_SHI = re.compile(r"(?P<hour>" + _NUM + r")時(?!辰|間|候|限|刻|光|髦|尚|常|而|有|分之)(?:(?P<half>半)|(?P<min>" + _NUM + r")分)?")

RE_TOD = re.compile("|".join(sorted([re.escape(w) for w, _, _ in TOD_WINDOWS] + list(SHICHEN), key=len, reverse=True)))

RE_REL = re.compile(
    r"(?P<rel>大前天|前天|前日|昨天|昨日|昨晚|昨夜|明天|明日|後天|隔天|隔日|翌日|次日|第二天|當晚|當天|當日|同日|今夜|今晚"
    r"|(?P<n>" + _NUM + r")(?:天|日)(?P<dir>後|之后|之後|前))"
)

# countdowns
RE_CD_DHMS = re.compile(
    r"(?P<d>[0-9]+)\s*日\s*(?P<h>[0-9]+)\s*時\s*(?P<m>[0-9]+)\s*分(?:\s*(?P<s>[0-9]+)\s*秒)?"
)
RE_CD_COLON = re.compile(
    r"(?:倒數(?:計時)?|剩餘時間|剩下時間)\s*[：:]?\s*(?:已經)?(?:跳成了?)?\s*(?P<a>[0-9]{1,3}):(?P<b>[0-5][0-9])(?::(?P<c>[0-5][0-9]))?"
)
RE_CD_BARE = re.compile(r"(?:倒數(?:計時)?(?:，|,)?(?:已經)?(?:開始跑)?[：:]?\s*)(?P<a>[0-9]{1,3}):(?P<b>[0-5][0-9])(?:、|，|,)")
RE_REMAIN = re.compile(
    r"(?:剩下|還剩|只剩|還有|剩餘|尚餘|餘下)\s*(?P<n>" + _NUM + r")\s*(?:個)?(?P<u>分鐘|小時|鐘頭|天|日|秒|時辰)"
)
RE_LIMIT = re.compile(r"(?:時限|期限)[：:]\s*(?P<n>" + _NUM + r")\s*(?P<u>分鐘|小時|日|天)")
RE_DURATION = re.compile(
    r"(?:過了|經過|花了|用了|等了|走了|持續)\s*(?P<n>" + _NUM + r")\s*(?:個)?(?P<u>分鐘|小時|鐘頭|天|日|秒|時辰)"
    r"|(?P<n2>" + _NUM + r")\s*(?:個)?(?P<u2>分鐘|小時|天|日)(?P<dir>後|之後|以后|以後)"
)
RE_COUNTDOWN_CUE = re.compile(r"倒數|剩餘時間|時限|期限")


def _month_num(s: str) -> Tuple[Optional[int], bool]:
    if s in LUNAR_MONTHS:
        return LUNAR_MONTHS[s], True
    if s.endswith("月"):
        return cn2int(s[:-1]), False
    return None, False


def _overlaps(a: Tuple[int, int], spans: List[Tuple[int, int]]) -> bool:
    return any(not (a[1] <= s or a[0] >= e) for s, e in spans)


def _quote_depth_map(text: str) -> List[int]:
    depth = 0
    out = []
    for ch in text:
        if ch in "「『【":
            out.append(depth)
            depth += 1
        elif ch in "」』】":
            depth = max(0, depth - 1)
            out.append(depth)
        else:
            out.append(depth)
    return out


def _period_base(period: Optional[str], hour: int) -> Tuple[int, bool]:
    """Return (hour24, certain)."""
    if period in ("晚上", "夜裡", "深夜", "今晚", "今夜", "傍晚"):
        return (hour + 12 if hour < 12 else hour), True
    if period in ("半夜", "子夜"):
        if hour == 12:
            return 0, True
        return (hour if hour <= 6 else hour + 12 if hour < 12 else hour), True
    if period == "凌晨":
        return (0 if hour == 12 else hour), True
    if period in ("下午",):
        return (hour + 12 if hour < 12 else hour), True
    if period in ("早上", "早晨", "上午", "清晨"):
        return hour, True
    if period in ("中午", "正午"):
        return (hour + 12 if hour < 12 else hour), True
    return hour, False


def extract_paragraph(p: Paragraph, seq: int) -> List[Mention]:
    text = p.text
    out: List[Mention] = []
    taken: List[Tuple[int, int]] = []

    def add(m: Mention, span: Tuple[int, int]) -> None:
        out.append(m)
        taken.append(span)

    # 1. countdown day-hour-minute-second displays
    for m in RE_CD_DHMS.finditer(text):
        d, h, mi, s = int(m.group("d")), int(m.group("h")), int(m.group("m")), int(m.group("s") or 0)
        add(Mention("countdown", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    seconds=d * 86400 + h * 3600 + mi * 60 + s, confidence=0.9), m.span())

    # 2. absolute dates
    for m in RE_ABS_DATE.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        month, lunar_name = _month_num(m.group("month"))
        day = cn2int(m.group("day"))
        if month is None or day is None or not (1 <= month <= 12) or not (1 <= day <= 31):
            continue
        add(Mention("abs_date", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    month=month, day=day, lunar=bool(m.group("lunar")) or lunar_name,
                    year_label=m.group("year") or "", confidence=0.85), m.span())

    for m in RE_LUNAR_NODAY.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        month, _ = _month_num(m.group("month"))
        day = cn2int(m.group("day"))
        if month is None or day is None or not (1 <= day <= 30):
            continue
        add(Mention("abs_date", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    month=month, day=day, lunar=True, confidence=0.8), m.span())

    # 3. weekday
    for m in RE_WEEKDAY.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        wd = "日" if m.group("wd") == "天" else m.group("wd")
        add(Mention("weekday", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    tod_label=wd, day="一二三四五六日".index(wd), confidence=0.7), m.span())

    # 4. colon countdowns (before plain clocks)
    for rx in (RE_CD_COLON, RE_CD_BARE):
        for m in rx.finditer(text):
            if _overlaps(m.span(), taken):
                continue
            a, b, c = int(m.group("a")), int(m.group("b")), m.groupdict().get("c")
            if c is not None:
                secs = a * 3600 + b * 60 + int(c)
            else:
                # MM:SS if a < 60 and no hour part; ambiguous otherwise
                secs = a * 60 + b
            add(Mention("countdown", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                        seconds=secs, confidence=0.8 if c is not None else 0.6), m.span())

    # 5. Chinese clocks
    for m in RE_CLOCK_CN.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        hour = cn2int(m.group("hour"))
        if hour is None or hour > 24:
            continue
        minute = 0
        if m.group("half"):
            minute = 30
        elif m.group("ling"):
            minute = cn2int(m.group("ling")) or 0
        elif m.group("min"):
            minute = cn2int(m.group("min")) or 0
        period = m.group("period")
        has_min = bool(m.group("half") or m.group("zheng") or m.group("ling") or m.group("min"))
        if m.group("ling") and "分" not in m.group(0) and len(m.group("ling")) > 1:
            continue  # decimal number such as 零點零零七
        if not period and not has_min and re.search(r"[單點數值積分]|靈息", text[max(0, m.start() - 6):m.start()] + text[m.end():m.end() + 4]):
            continue  # 三單，三點 = points, not a clock
        after = text[m.end():m.end() + 1]
        before = text[max(0, m.start() - 1):m.start()]
        if not period and not has_min:
            # bare "X點": reject "一點" (=a bit), "有點", "晚一點", "三點靈息" (points), degree uses
            if before in ("有", "晚", "早", "慢", "快", "多", "少") or after in ("一", "兒", "灵", "靈", "半"):
                continue
            if m.group("hour") in ("一", "1", "１") :
                continue
            if after in ("。", "，", ",", "！", "!", "") or text[m.end():m.end() + 2] in ("鐘，",):
                pass
            # a bare hour is only a clock when it stands as a time phrase
            tail = text[m.end():m.end() + 3]
            head = text[max(0, m.start() - 4):m.start()]
            if not (re.match(r"^[，。、！？,.]|$", tail) or re.search(r"(時間|手機|現在|已經|剛好|是|到|在|約|整)$", head) or tail.startswith("鐘")):
                continue
        h24, certain = _period_base(period, hour)
        span = (m.start(), m.end())
        men = Mention("clock", text[m.start():m.end()].strip(), seq, p.pid, p.index, m.start(), m.end(),
                      minute=h24 * 60 + minute, confidence=0.85 if certain else 0.55)
        if not certain:
            men.notes.append("ampm_ambiguous")
            if hour <= 12:
                men.tod_lo = hour * 60 + minute  # alternative +12 stored in tod_hi
        add(men, span)

    # 6. 時 clocks (二十一時四十分)
    for m in RE_CLOCK_SHI.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        hour = cn2int(m.group("hour"))
        if hour is None or hour > 24:
            continue
        minute = 30 if m.group("half") else (cn2int(m.group("min")) or 0 if m.group("min") else 0)
        men = Mention("clock", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                      minute=(hour % 24) * 60 + minute, confidence=0.85 if hour > 12 or hour == 0 else 0.6)
        if hour <= 12:
            men.notes.append("ampm_ambiguous")
        add(men, m.span())

    # 7. HH:MM clocks
    for m in RE_CLOCK_HM.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        h, mi = int(m.group("h")), int(m.group("m"))
        men = Mention("clock", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                      minute=h * 60 + mi, confidence=0.85 if h > 12 or h == 0 else 0.6)
        if h <= 12:
            men.notes.append("ampm_ambiguous")
        add(men, m.span())

    # 8. remaining durations ("還有四十個小時")
    for m in RE_REMAIN.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        n = cn2int(m.group("n"))
        if n is None:
            continue
        u = m.group("u")
        mult = {"分鐘": 60, "小時": 3600, "鐘頭": 3600, "天": 86400, "日": 86400, "秒": 1, "時辰": 7200}[u]
        add(Mention("remaining", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    seconds=n * mult, unit=u, confidence=0.6), m.span())

    # 9. durations / elapsed
    for m in RE_DURATION.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        n = cn2int(m.group("n") or m.group("n2"))
        u = m.group("u") or m.group("u2")
        if n is None:
            continue
        mult = {"分鐘": 60, "小時": 3600, "鐘頭": 3600, "天": 86400, "日": 86400, "秒": 1, "時辰": 7200}[u]
        add(Mention("duration", m.group(0), seq, p.pid, p.index, m.start(), m.end(),
                    seconds=n * mult, unit=u, confidence=0.6), m.span())

    # 10. relative expressions
    for m in RE_REL.finditer(text):
        if _overlaps(m.span(), taken):
            # "三天後" may already be captured as a duration; still record it as a transition
            if not (m.group("n") and m.group("dir") != "前"):
                continue
            if any(x.kind == "relative" and x.start == m.start() for x in out):
                continue
        word = m.group("rel")
        rel_days, rel_kind = None, ""
        if m.group("n"):
            n = cn2int(m.group("n"))
            if n is None:
                continue
            if m.group("dir") == "前":
                rel_days, rel_kind = -n, "past_ref"
            else:
                rel_days, rel_kind = n, "transition"
        else:
            table = {
                "大前天": (-3, "past_ref"), "前天": (-2, "past_ref"), "前日": (-2, "past_ref"),
                "昨天": (-1, "past_ref"), "昨日": (-1, "past_ref"), "昨晚": (-1, "past_ref"), "昨夜": (-1, "past_ref"),
                "明天": (1, "future_ref"), "明日": (1, "future_ref"), "後天": (2, "future_ref"),
                "隔天": (1, "transition"), "隔日": (1, "transition"), "翌日": (1, "transition"),
                "次日": (1, "transition"), "第二天": (1, "transition"),
                "當晚": (0, "same_day"), "當天": (0, "same_day"), "當日": (0, "same_day"), "同日": (0, "same_day"),
                "今夜": (0, "same_day"), "今晚": (0, "same_day"),
            }
            rel_days, rel_kind = table[word]
        # "開服第二天" / "事情傳開的第二天": ordinal relative to an event, still a transition of +1 from that event
        men = Mention("relative", word, seq, p.pid, p.index, m.start(), m.end(),
                      rel_days=rel_days, rel_kind=rel_kind, confidence=0.7)
        pre = text[max(0, m.start() - 1):m.start()]
        if word in ("第二天", "次日") and pre == "的":
            men.notes.append("event_relative")
        add(men, m.span())

    # 11. time-of-day words
    for m in RE_TOD.finditer(text):
        if _overlaps(m.span(), taken):
            continue
        w = m.group(0)
        if w in SHICHEN:
            lo, hi = SHICHEN[w]
            if hi < lo:
                hi += 1440
        else:
            lo, hi = next((a, b) for x, a, b in TOD_WINDOWS if x == w)
        # "一早" inside "第二天一早" ok; avoid "早上" in "每天早上" handled by role later
        add(Mention("tod", w, seq, p.pid, p.index, m.start(), m.end(), tod_lo=lo, tod_hi=hi,
                    tod_label=w, confidence=0.7), m.span())

    out.sort(key=lambda x: x.start)
    return out



# --------------------------------------------------------------------------
# Roles and timeline construction
# --------------------------------------------------------------------------

MONTH_LEN = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
PAST_CUE_RE = re.compile(r"[一二三四五六七八九十百千0-9]+年前|多年前|當年|從前|那年")
DOC_CUE_RE = re.compile(r"紀錄|記錄|簿|日誌|第一頁|那一頁|寫著")
NIGHT_END_RE = re.compile(r"雞鳴|天亮|天快亮|東方(?:發|泛)白")
SENT_SPLIT = re.compile(r"[。！？!?]")


def _md_index(month: int, day: int) -> int:
    return sum(MONTH_LEN[:month - 1]) + day


def _advance_md(month: int, day: int, delta: int) -> Tuple[int, int]:
    """Advance (month, day) by delta days using MONTH_LEN (non-leap year wrap)."""
    total = sum(MONTH_LEN)
    idx = (_md_index(month, day) - 1 + delta) % total
    for m_idx, m_len in enumerate(MONTH_LEN, start=1):
        if idx < m_len:
            return (m_idx, idx + 1)
        idx -= m_len
    return (month, day)


def _sentence_around(text: str, pos: int) -> str:
    s = 0
    for m in SENT_SPLIT.finditer(text):
        if m.start() >= pos:
            return text[s:m.end()]
        s = m.end()
    return text[s:]


def _is_quoted(text: str, pos: int) -> bool:
    return _quote_depth_map(text)[pos] > 0 if pos < len(text) else False


def assign_roles(chapters: List[Chapter]) -> Tuple[List[Mention], Dict[Tuple[int, int], Paragraph]]:
    mentions: List[Mention] = []
    pmap: Dict[Tuple[int, int], Paragraph] = {}
    order = 0
    for ci, ch in enumerate(chapters):
        for pi_, p in enumerate(ch.paragraphs):
            prev_text = ch.paragraphs[pi_ - 1].text if pi_ > 0 else ""
            pmap[(ch.seq, p.index)] = p
            ms = extract_paragraph(p, ch.seq)
            text = p.text
            stripped = text.lstrip("「『【 ")
            for m in ms:
                m.order = order
                order += 1
                sent = _sentence_around(text, m.start)
                before = text[max(0, m.start - 12):m.start]
                role = "scene"
                # habitual
                if HABITUAL_RE.search(before) or (HABITUAL_RE.search(sent) and m.kind in ("clock", "tod", "abs_date")):
                    role = "habitual"
                # frozen clock faces and clock-tower readings (object time, not scene time)
                if m.kind == "clock" and FROZEN_RE.search(sent) and not re.search(r"手機|手錶|腕錶", sent):
                    role = "frozen"
                if m.kind == "clock" and re.search(r"鐘樓|掛鐘|時鐘|指針|長針|短針", sent + text[max(0, m.start-30):m.start]):
                    role = "frozen"
                # definitions: 子時，就是半夜十二點
                if m.kind in ("clock", "tod") and re.search(r"就是|即是|也就是", text[max(0, m.start - 8):m.start]):
                    role = "reference"
                # deadlines: 子時前送達 / 辰時前
                if m.kind in ("clock", "tod") and text[m.end:m.end + 1] in ("前", "後") and text[m.end:m.end + 2] not in ("後來", "前後"):
                    role = "scheduled"
                # past-night references: 昨天晚上 / 昨晚 / 前天晚上
                if m.kind in ("clock", "tod") and re.search(r"(昨天|昨日|昨晚|前天|那天|當年|三十年前|[一二三四五六七八九十0-9]+年前)[^，。]{0,4}$", text[:m.start]):
                    role = "reference"
                # scheduled alarms / announcements: 00:00 開服
                if m.kind == "clock" and re.search(r"開服|提醒|鬧鐘|預定|預計", sent):
                    role = "scheduled"
                # future dates / deadlines: 離五月一日開工 / 距離 / 五月一日開工 / 期限
                if m.kind == "abs_date" and (
                    re.search(r"(?:離|距離|距|到|直到|預計|預定|將於|定於|訂於)\s*$", text[:m.start])
                    or re.match(r"^(?:一到|到了|就會|才會|就得|就要|動工|開工|開張|截止|到期|期限|前(?:要|必須|得|送達|完成|繳交)|以前|之前|開始|舉行|舉辦|出發)", text[m.end:m.end + 8])
                    or (role == "scene" and not stripped.startswith(m.text) and re.search(r"動工|開工|截止|到期|期限|預定|預計|距離|只剩|還剩|剩下", sent))
                ):
                    role = "scheduled"
                # quoted dialogue dates are references unless explicitly declaring today's date
                if m.kind == "abs_date" and role == "scene" and _is_quoted(text, m.start):
                    if not re.search(r"(?:今天是|現在是|今天已經是|今日是)\s*$", text[:m.start]):
                        role = "reference"
                # past dates mentioned as labels / memories / records: 六月十日他在… / 十月二號的紀錄
                if m.kind == "abs_date" and role == "scene" and not stripped.startswith(m.text) and re.search(r"簽|寫|那晚|那天|那夜|那一晚|頁|回憶|回想|想起|記得|失火|火災|停電|住院|內測|封測|紀錄|記錄|日誌|巡邏簿|名單|公文|報紙|先前|之前|曾經|上一次", sent):
                    role = "reference"
                # short standalone opening date immediately explained as a past event in the same paragraph (e.g. 二月六號。農曆初一。那天晚上… / 十一月十四號，凌晨三點。那是三年前…)
                if m.kind == "abs_date" and role == "scene" and stripped.startswith(m.text):
                    if re.search(r"(?:那是|那天晚上|那一晚|那晚|當年|[一二三四五六七八九十0-9]+年前|多年前|最後一晚)", text[m.end:m.end + 45]):
                        role = "reference"
                # Round 13: recalled past event dates (e.g. 「那是五年前冬天留在抽屜裡的……」) are event dates, NOT scene dates
                if m.kind == "abs_date" and role == "scene":
                    if re.search(r"(?:那是|這是|是在|屬於|落在|來自|寄自|寄來|寄於|寫於|印著|標著|蓋著|記著|記錄於|發生在|出現於|出現在|始於|起於|停在|留在|收到於|在)\s*$", before):
                        role = "event_date"
                    elif re.search(r"(?:那是|這是|當時|那時)[^。！？]{0,24}(?:落在|出現|寄來|寄到|收到|拿到|取得|留下|寫下|發生|開始|貼上|送到|多了一封|掉進)", sent):
                        role = "event_date"
                    elif re.search(r"(?:落在|寄來|寄到|收到|拿到|取得|留下|寫下|印著|標著|蓋著|貼上|出現前後)", text[m.end:m.end + 18]):
                        role = "event_date"
                # mid-sentence bare dates without scene-setting cues or time-of-day anchors are usually references
                if m.kind == "abs_date" and role == "scene" and m.start > 8:
                    has_scene_lead = bool(re.search(r"(?:今天是|現在是|來到|到了|時間來到|轉眼到了|進入)\s*$", text[:m.start]))
                    has_tod_follow = bool(re.match(r"^[，、\s]*(?:早上|清晨|上午|中午|下午|傍晚|黃昏|晚上|夜裡|深夜|凌晨)", text[m.end:m.end + 8]))
                    if not has_scene_lead and not has_tod_follow:
                        role = "reference"
                    elif p.index > 1 and not has_scene_lead and re.search(r"(?:的|了|裡|中|時|後|前)", text[m.end:m.end + 14]):
                        role = "event_date"
                # distant past
                if PAST_CUE_RE.search(sent) or (m.year_label and m.kind == "abs_date"):
                    role = "flashback"
                elif DREAM_RE.search(sent):
                    role = "dream"
                elif FLASHBACK_RE.search(before) and m.kind in ("clock", "tod", "abs_date"):
                    role = "flashback"
                # documents / records quoted
                if role == "scene" and m.kind == "abs_date" and DOC_CUE_RE.search(text[:m.start]) and not stripped.startswith(m.text):
                    role = "quoted_doc"
                # scheduled future dates inside notices
                if role == "scene" and m.kind == "abs_date" and text.lstrip().startswith("【") and re.search(r"定於|大典|舉行|前往", text):
                    role = "scheduled"
                if role == "scene" and m.kind == "abs_date" and re.search(r"不是|定於|訂於", before[-3:] + ""):
                    role = "reference"
                # negation "今天不是十月二日"
                if m.kind == "abs_date" and re.search(r"不是\s*$", text[:m.start]):
                    role = "reference"
                # dates that are labels of past pages: "十月三日那天傍晚"
                if role == "scene" and m.kind == "abs_date" and text[m.end:m.end + 2] == "那天":
                    role = "reference"
                # relative references
                if m.kind == "relative" and m.rel_kind in ("past_ref", "future_ref"):
                    role = "reference" if role == "scene" else role
                if m.kind in ("duration", "remaining"):
                    if role == "scene":
                        role = "duration"
                if m.kind == "countdown":
                    role = "scene" if role == "scene" else role
                # simile "像……曬了一整個早上"
                if m.kind == "tod" and re.search(r"[像如似]", sent[:max(0, sent.find(m.text))]) and "像" in sent:
                    if role == "scene":
                        role = "reference"
                        m.notes.append("simile_or_comparison")
                # an evening time stated while the scene is after midnight, narrated as a prior visit
                if m.kind in ("clock", "tod") and role == "scene" and m.start <= 4 and re.search(r"晚上|傍晚", m.text) and re.search(r"前", text[m.end:m.end + 12]):
                    role = "flashback"
                    m.notes.append("prior_evening")
                # quoted log records: clocks inside a quotation that also carries a (past) date
                if m.kind in ("clock", "tod") and role == "scene" and _is_quoted(text, m.start):
                    if any(x.kind == "abs_date" and x.role in ("flashback", "quoted_doc", "reference") for x in ms) or re.search(r"巡東街|日誌|紀錄", text):
                        role = "quoted_doc"
                # clock-face readings: a paragraph that only reports a clock position, right after a paragraph about the clock tower
                if m.kind == "clock" and role == "scene" and re.search(r"鐘樓|掛鐘|時鐘", prev_text + text):
                    role = "frozen"
                # "第二天" that labels a day ("開服第二天") or narrates the past ("第二天就來過") is not a scene transition
                if m.kind == "relative" and m.rel_kind == "transition" and m.text in ("第二天", "次日"):
                    before1 = text[m.start - 1] if m.start > 0 else ""
                    after = text[m.end:m.end + 1]
                    if (before1 and re.match(r"[\u4e00-\u9fff]", before1) and before1 not in "的了在到是於從") or after == "就":
                        role = "reference"
                        m.notes.append("ordinal_or_past")
                m.role = role
                mentions.append(m)
    return mentions, pmap


@dataclass
class _State:
    day_lo: int = 0
    day_hi: int = 0
    date: Optional[Tuple[int, int]] = None     # (month, day) anchor of current day
    date_day: Optional[int] = None             # day index at which date anchor holds
    minute_lo: Optional[int] = None
    minute_hi: Optional[int] = None
    tod_label: str = ""
    conf: float = 0.0
    last_night: bool = False


def _fmt_min(x: Optional[int]) -> str:
    if x is None:
        return "?"
    x = x % 1440
    return f"{x // 60:02d}:{x % 60:02d}"


def _is_narrative_anchor(m: Mention, p: Paragraph) -> bool:
    """A time expression sets the scene clock only when narrated as the current time:
    near the paragraph start, introduced by 現在/此時/這時, or a standalone timestamp paragraph."""
    text = p.text
    if m.start <= 4:
        return True
    lead = text[:m.start]
    if re.search(r"(現在|此時|這時|這時候|時間|手機|螢幕)[^。！？]{0,6}$", lead):
        return True
    if len(text.strip()) <= len(m.text) + 4:
        return True
    return False


def build_timeline(chapters: List[Chapter], mentions: List[Mention], pmap) -> Tuple[List[TimelinePoint], List[Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Walk mentions in order, maintain day/time state. Returns timeline points, raw backward-jump
    observations, and a snapshot of state at each mention order (state *before* the mention)."""
    points: List[TimelinePoint] = []
    jumps: List[Dict[str, Any]] = []
    snapshots: Dict[int, Dict[str, Any]] = {}
    para_end_rec: Dict[Tuple[int, int], Tuple[int, int, float]] = {}
    st = _State()
    by_para: Dict[Tuple[int, int], List[Mention]] = {}
    for m in mentions:
        by_para.setdefault((m.seq, m.para_index), []).append(m)

    prev_seq = None
    for ci, ch in enumerate(chapters):
        if ci > 0:
            first_scene = None
            for p0 in ch.paragraphs[:2]:
                for m0 in by_para.get((ch.seq, p0.index), []):
                    if m0.role == "scene" and m0.kind in ("tod", "clock", "abs_date", "relative"):
                        first_scene = m0
                        break
                if first_scene:
                    break
            if first_scene is not None and first_scene.kind in ("tod", "clock"):
                lab = first_scene.tod_label or ""
                morning = lab in MORNING_WORDS or (first_scene.kind == "clock" and first_scene.minute is not None and 300 <= first_scene.minute <= 660 and "晚上" not in first_scene.text)
                prev_late = st.minute_lo is not None and st.minute_lo >= 720
                if morning and (st.last_night or prev_late) and first_scene.start <= 6:
                    st.day_lo += 1
                    st.day_hi += 1
                    if st.date is not None:
                        st.date = _advance_md(st.date[0], st.date[1], 1)
                        st.date_day = st.day_lo
                        st.r9_date_seq = ch.seq
                    st.minute_lo = st.minute_hi = None
                    st.conf = min(st.conf or 0.5, 0.5)
                st.last_night = False
        for p in ch.paragraphs:
            ms = by_para.get((ch.seq, p.index), [])
            text = p.text
            # overnight cue: previous chapter ended at dawn-ish? handled via last_night
            para_scene = [m for m in ms if m.role == "scene"]
            # day transitions from relative transition words in this paragraph (scene role)
            trans = [m for m in para_scene if m.kind == "relative" and m.rel_kind == "transition"]
            same = [m for m in para_scene if m.kind == "relative" and m.rel_kind == "same_day"]
            dates = [m for m in para_scene if m.kind == "abs_date"]
            tods = [m for m in para_scene if m.kind in ("tod", "clock")]

            day_changed = False
            if trans and not dates:
                n = trans[0].rel_days or 1
                # "第二天" repeated as ordinal of a named day is ambiguous; still advance with lower confidence
                st.day_lo += n
                st.day_hi += n
                st.minute_lo = st.minute_hi = None
                st.tod_label = ""
                st.conf = min(st.conf, 0.6) if st.conf else 0.6
                day_changed = True
                if st.date is not None:
                    st.date = _advance_md(st.date[0], st.date[1], n)
                    st.date_day = st.day_lo
                    st.r9_date_seq = ch.seq
            if dates:
                d = dates[0]
                if st.date is not None:
                    delta = _md_index(d.month, d.day) - _md_index(*st.date)
                    if delta < 0 and delta > -300:
                        jumps.append({"kind": "date_backwards", "m": d, "prev_date": st.date,
                                      "prev_date_seq": getattr(st, "r9_date_seq", None)})
                    new_day = (st.date_day or 0) + delta
                    if not day_changed or delta != 0:
                        if delta != 0:
                            st.minute_lo = st.minute_hi = None
                        st.day_lo = st.day_hi = new_day
                    st.date = (d.month, d.day)
                    st.r9_date_seq = d.seq
                    st.date_day = st.day_lo
                    st.conf = 0.85
                    if any((x.kind == "clock" and x.minute is not None and 240 <= x.minute < 720 and "凌晨" not in x.text) or (x.kind == "tod" and x.tod_label in MORNING_WORDS) for x in para_scene):
                        st.last_night = False
                else:
                    st.date = (d.month, d.day)
                    st.r9_date_seq = d.seq
                    st.date_day = st.day_lo
                    st.conf = 0.8
            # overnight inference: morning after a night, without explicit transition
            if tods and not trans and not dates and not same:
                first = tods[0]
                lab = first.tod_label or ""
                is_morning = lab in MORNING_WORDS or (first.kind == "clock" and first.minute is not None and 240 <= first.minute <= 600 and "ampm_ambiguous" not in first.notes)
                at_start = first.start <= 6 or p.index <= 2
                already_morning = st.minute_lo is not None and 240 <= st.minute_lo < 720
                if st.last_night and is_morning and at_start and first.role == "scene" and not already_morning:
                    st.day_lo += 1
                    st.day_hi += 1
                    if st.date is not None:
                        st.date = _advance_md(st.date[0], st.date[1], 1)
                        st.date_day = st.day_lo
                        st.r9_date_seq = ch.seq
                    st.minute_lo = st.minute_hi = None
                    st.conf = min(st.conf or 0.5, 0.5)
                    st.last_night = False
                    day_changed = True
            for m in ms:
                snapshots[m.order] = {
                    "day_lo": st.day_lo, "day_hi": st.day_hi, "minute_lo": st.minute_lo, "minute_hi": st.minute_hi,
                    "date": st.date, "date_day": st.date_day, "label": st.tod_label, "conf": st.conf,
                }
            # midnight crossing: late evening (>= 20:00) -> 凌晨 (00:00..04:59) advances day & date
            if not dates and not trans and not day_changed and st.minute_lo is not None and st.minute_lo >= 20 * 60:
                for _tm in tods:
                    if _tm.kind == "clock" and _tm.minute is not None and 0 <= _tm.minute < 300 and ("凌晨" in _tm.text or "半夜" in _tm.text):
                        st.day_lo += 1
                        st.day_hi += 1
                        if st.date is not None:
                            st.date = _advance_md(st.date[0], st.date[1], 1)
                            st.date_day = st.day_lo
                            st.r9_date_seq = ch.seq
                        st.minute_lo = st.minute_hi = None
                        day_changed = True
                        break
            # update time of day from scene mentions
            for m in tods:
                if not _is_narrative_anchor(m, p):
                    m.notes.append("non_anchor")
                    continue
                if m.kind == "clock" and m.minute is not None:
                    lo = hi = m.minute
                    if "ampm_ambiguous" in m.notes:
                        # resolve by continuity with current state
                        alt = m.minute + 720 if m.minute < 720 else m.minute - 720
                        cands = [m.minute, alt]
                        if st.minute_lo is not None:
                            def fwd(c):
                                d = (c - st.minute_lo) % 1440
                                return d
                            # prefer the reading that is a forward move of less than 12h (midnight crossing allowed)
                            best = min(cands, key=lambda c: (fwd(c) > 12 * 60, fwd(c)))
                            lo = hi = best
                        elif st.minute_hi is not None:
                            lo = hi = min(cands, key=lambda c: abs(c - st.minute_hi))
                        else:
                            # night context?
                            if st.tod_label in NIGHT_WORDS and m.minute < 720:
                                lo = hi = m.minute + 720 if m.minute < 720 else m.minute
                            elif m.minute < 360:
                                lo, hi = m.minute, alt
                            else:
                                lo, hi = m.minute, alt
                    label = m.text
                else:
                    lo, hi, label = m.tod_lo, m.tod_hi, m.tod_label
                if lo is None:
                    continue
                # crossing midnight forward: late evening -> after midnight
                if st.minute_lo is not None and not day_changed and hi is not None and st.minute_lo >= 1200 and hi <= 360 and lo is not None and lo <= 360:
                    st.day_lo += 1
                    st.day_hi += 1
                    st.minute_lo = st.minute_hi = None
                    day_changed = True
                # backwards check within same day
                if st.minute_lo is not None and not day_changed and hi is not None:
                    if hi < st.minute_lo - 45 and not (st.minute_lo >= 1200 and hi <= 360):
                        jumps.append({"kind": "time_backwards", "m": m, "prev_lo": st.minute_lo, "prev_hi": st.minute_hi,
                                      "prev_label": st.tod_label, "day": (st.day_lo, st.day_hi),
                                      "prev_seq": getattr(st, "prev_seq", m.seq)})
                if st.minute_lo is not None and not day_changed and hi is not None and hi < st.minute_lo - 45 and not (st.minute_lo >= 1200 and hi <= 360):
                    # backward jump: keep the established scene clock; candidate recorded above
                    points.append(TimelinePoint(m.order, m.seq, m.pid, st.day_lo, st.day_hi, lo, hi, label, 0.3, "backward"))
                    continue
                if st.minute_lo is not None and not day_changed and lo < st.minute_lo and hi is not None and hi >= st.minute_lo:
                    lo = st.minute_lo  # overlap: time moves forward within window
                st.minute_lo, st.minute_hi = lo, hi
                st.tod_label = label
                st.prev_seq = m.seq  # type: ignore[attr-defined]
                st.last_night = (label in NIGHT_WORDS) or (lo is not None and lo >= 1140) or (hi is not None and hi >= 1380)
                points.append(TimelinePoint(m.order, m.seq, m.pid, st.day_lo, st.day_hi, lo, hi, label,
                                            round(min(m.confidence, st.conf or m.confidence), 2), m.kind))
            if NIGHT_END_RE.search(text):
                st.last_night = True
            para_end_rec[(ch.seq, p.index)] = (st.day_lo, st.day_hi, st.conf)
            if dates or trans:
                points.append(TimelinePoint(ms[0].order if ms else -1, ch.seq, p.pid, st.day_lo, st.day_hi,
                                            st.minute_lo, st.minute_hi,
                                            (dates[0].text if dates else trans[0].text), round(st.conf, 2),
                                            "abs_date" if dates else "transition"))
        prev_seq = ch.seq
    snapshots[-1] = {"para_end": para_end_rec}  # type: ignore[index]
    return points, jumps, snapshots



# --------------------------------------------------------------------------
# Candidates
# --------------------------------------------------------------------------

STOP_TERMS = set("""
昨天 昨日 昨晚 昨夜 前天 前日 時候 自己 一個 我們 你們 他們 什麼 沒有 不是 就是 已經 這個 那個 這裡 那裡
知道 看到 看見 因為 所以 但是 可是 然後 一樣 一直 一下 一起 起來 出來 回來 過去 現在 今天 這樣 那樣
怎麼 這麼 那麼 還是 只是 不過 如果 可以 不能 不會 不要 開始 時候 東西 事情 地方 聲音 眼睛 心裡
發現 前面 後面 一樣 一模 那一頁 這一次 第一次
""".split())
TIME_CHARS = set("點時分秒日天月年晨晚夜午清晨傍早")


def _terms(s: str) -> List[str]:
    s = re.sub(r"[「」『』【】，。！？、：；…\s]", " ", s)
    out = []
    for chunk in s.split():
        for n in (2, 3):
            for i in range(len(chunk) - n + 1):
                t = chunk[i:i + n]
                if t in STOP_TERMS or any(c in TIME_CHARS for c in t):
                    continue
                if re.search(r"[我你妳他她它們的了是在有和與也就都又還把被讓給到]", t):
                    continue
                out.append(t)
    return out


def _fmt_secs(s: int) -> str:
    sign = "-" if s < 0 else ""
    s = abs(int(s))
    d, r = divmod(s, 86400)
    h, r = divmod(r, 3600)
    m, sec = divmod(r, 60)
    parts = []
    if d:
        parts.append(f"{d}天")
    if h:
        parts.append(f"{h}小時")
    if m:
        parts.append(f"{m}分")
    if sec or not parts:
        parts.append(f"{sec}秒")
    return sign + "".join(parts)


def _clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _packet(lines: List[str]) -> str:
    txt = "\n".join(lines)
    if len(txt) > PACKET_LIMIT:
        txt = txt[:PACKET_LIMIT - 1] + "…"
    return txt


def _countdown_candidates(chapters, mentions, snapshots, pmap) -> List[Candidate]:
    out: List[Candidate] = []
    cds = [m for m in mentions if m.kind == "countdown" and m.role == "scene" and m.seconds is not None]
    # paragraph text lookup
    def ptext(m):
        return pmap[(m.seq, m.para_index)].text

    # scene anchors (date / tod / clock) in order, scene role only
    anchors = [m for m in mentions if m.role == "scene" and m.kind in ("abs_date", "tod", "clock")]

    def anchor_before(order: int, same_chapter_only_recent=True):
        best = None
        for a in anchors:
            if a.order <= order:
                best = a
            else:
                break
        return best

    for i in range(len(cds) - 1):
        a, b = cds[i], cds[i + 1]
        if b.seconds > a.seconds:
            continue  # reset or a different timer
        drop = a.seconds - b.seconds
        # same timer heuristic: both long (>= 1 day) or both short and close in magnitude
        if not ((a.seconds >= 86400 and b.seconds >= 3600) or (a.seconds < 86400 and b.seconds < 86400 and drop <= a.seconds)):
            continue
        sa, sb = snapshots.get(b.order), None
        # state at b includes anchors before b; state snapshot is before the mention itself, OK
        sta = snapshots[a.order]
        stb = snapshots[b.order]
        # find the time-of-day anchors that define the clock at a and b
        def tod_anchor(order):
            best = None
            for x in anchors:
                if x.order <= order and x.kind in ("tod", "clock"):
                    best = x
                elif x.order > order:
                    break
            return best
        ta, tb = tod_anchor(a.order), tod_anchor(b.order)
        if ta is None or tb is None or ta.order == tb.order:
            continue
        # absolute clock estimates
        def abs_range(state, anchor):
            if anchor.kind == "clock" and anchor.minute is not None:
                lo = hi = anchor.minute
                if "ampm_ambiguous" in anchor.notes:
                    # use state resolution if available
                    if state["minute_lo"] is not None and state["minute_lo"] == state["minute_hi"]:
                        lo = hi = state["minute_lo"]
                    else:
                        return None
            else:
                lo, hi = anchor.tod_lo, anchor.tod_hi
            if lo is None:
                return None
            return lo, hi
        ra, rb = abs_range(sta, ta), abs_range(stb, tb)
        if ra is None or rb is None:
            continue
        day_a = sta["day_lo"]
        day_b = stb["day_lo"]
        # day uncertainty
        day_diff_lo = stb["day_lo"] - sta["day_hi"]
        day_diff_hi = stb["day_hi"] - sta["day_lo"]
        elapsed_lo = day_diff_lo * 86400 + (rb[0] - ra[1]) * 60
        elapsed_hi = day_diff_hi * 86400 + (rb[1] - ra[0]) * 60
        if elapsed_hi < elapsed_lo:
            elapsed_lo, elapsed_hi = elapsed_hi, elapsed_lo
        # tolerance: 30 minutes
        tol = 60 * 60
        if elapsed_lo - tol <= drop <= elapsed_hi + tol:
            continue
        # also require a proportional mismatch so small drifts between fuzzy windows don't fire
        if elapsed_lo > 0 and drop >= 0.5 * elapsed_lo and drop <= 2 * max(elapsed_hi, 0) + tol:
            continue
        # if the clock says less time passed than the countdown, also interesting
        gap = (elapsed_lo - drop) if drop < elapsed_lo else (drop - elapsed_hi)
        conf = 0.55
        if gap >= 3600:
            conf = 0.7
        if a.seq != b.seq:
            conf += 0.05
        # date labels
        def date_label(state):
            if state["date"] is None:
                return ""
            mth, dd = state["date"]
            return f"{mth}月{dd}日"
        pa, pb = ptext(ta), ptext(tb)
        lines = [
            f"[時間線候選｜倒數與時鐘不符] {b.seq} {b.pid}",
            f"倒數前：{a.seq} {a.pid}「{_clip(a.text, 24)}」；當時場景時間：{ta.seq} {ta.pid}「{_clip(ta.text, 16)}」{('（' + date_label(sta) + '）') if date_label(sta) else ''}",
            f"倒數後：{b.seq} {b.pid}「{_clip(b.text, 24)}」；當時場景時間：{tb.seq} {tb.pid}「{_clip(tb.text, 16)}」{('（' + date_label(stb) + '）') if date_label(stb) else ''}",
            f"倒數減少 {_fmt_secs(drop)}；場景時間估計經過 {_fmt_secs(max(elapsed_lo, 0))}～{_fmt_secs(max(elapsed_hi, 0))}。",
            "請判斷：兩處是否同一個倒數、期間是否有未寫出的時間跳躍或倒數暫停；若無，即為時間線矛盾。",
        ]
        out.append(Candidate(
            cid="", kind="countdown_vs_clock", confidence=round(min(conf, 0.9), 2),
            location=f"{b.seq} {b.pid}",
            related=[f"{a.seq} {a.pid}", f"{ta.seq} {ta.pid}", f"{tb.seq} {tb.pid}"],
            packet=_packet(lines),
            question="倒數經過的時間與場景時鐘經過的時間是否一致？",
            detail={"countdown_elapsed_sec": drop, "clock_elapsed_lo_sec": elapsed_lo, "clock_elapsed_hi_sec": elapsed_hi,
                    "day_diff": [day_diff_lo, day_diff_hi]},
        ))
    return out


def _jump_candidates(jumps, pmap, chapters) -> List[Candidate]:
    out = []
    seen_date_back: set = set()
    for j in jumps:
        m: Mention = j["m"]
        if m.role != "scene" or "non_anchor" in m.notes:
            continue
        if j.get("prev_seq") is not None and j["prev_seq"] != m.seq:
            continue
        if j["kind"] == "date_backwards":
            # Round 10: avoid duplicated date-regression warnings for the same chapter/date event.
            dkey = (m.seq, m.month, m.day, j.get("prev_date"))
            if dkey in seen_date_back:
                continue
            seen_date_back.add(dkey)
        if j["kind"] == "time_backwards":
            lines = [
                f"[時間線候選｜時間倒退] {m.seq} {m.pid}",
                f"此處：「{_clip(m.text, 20)}」（約 {_fmt_min(m.minute if m.kind == 'clock' else m.tod_lo)}）",
                f"前文場景時間：「{_clip(j['prev_label'], 20)}」（約 {_fmt_min(j['prev_lo'])}～{_fmt_min(j['prev_hi'])}）",
                f"原文：{_clip(pmap[(m.seq, m.para_index)].text, 80)}",
                "請判斷：是否為回憶、夢境、倒敘或另一條時間線；若否，即為時間倒退。",
            ]
            out.append(Candidate("", "time_backwards", 0.5, f"{m.seq} {m.pid}", [], _packet(lines),
                                 "此處時間早於前文，是否有倒敘標記？", {}))
        elif j["kind"] == "date_backwards":
            pm, pd = j["prev_date"]
            lines = [
                f"[時間線候選｜日期倒退] {m.seq} {m.pid}",
                f"此處日期：「{_clip(m.text, 20)}」；前文場景日期：{pm}月{pd}日",
                f"原文：{_clip(pmap[(m.seq, m.para_index)].text, 80)}",
                "這是硬性錯誤，必須回報；只有引用正文中明確的倒敘或時間跳躍原句才能排除。",
            ]
            out.append(Candidate("", "date_backwards", 0.55, f"{m.seq} {m.pid}", [], _packet(lines),
                                 "此處日期早於前文，是否有倒敘標記？", {"prev_seq": j.get("prev_date_seq")}))
    return out


def _relative_candidates(chapters, mentions, snapshots, pmap) -> List[Candidate]:
    out: List[Candidate] = []
    # paragraph order index
    paras: List[Tuple[int, int, str]] = []
    for ch in chapters:
        for p in ch.paragraphs:
            paras.append((ch.seq, p.index, p.text))
    pos_of = {(s, i): k for k, (s, i, _) in enumerate(paras)}

    para_day: Dict[Tuple[int, int], Tuple[int, int, float]] = dict(snapshots[-1]["para_end"])  # type: ignore[index]

    for m in mentions:
        if m.kind != "relative" or m.rel_kind != "past_ref" or m.rel_days is None:
            continue
        if m.role in ("flashback", "dream", "habitual"):
            continue
        text = pmap[(m.seq, m.para_index)].text
        if re.search(r"比\s*$", text[:m.start]):
            continue
        sent = _sentence_around(text, m.start)
        # clause after the relative word
        clause = sent[sent.find(m.text) + len(m.text):] if m.text in sent else sent
        terms = _terms(clause)
        if not terms:
            continue
        cur = para_day[(m.seq, m.para_index)]
        if cur[2] < 0.45:
            continue
        here = pos_of[(m.seq, m.para_index)]
        # document frequency across chapters, to drop ubiquitous names (protagonists)
        term_chapters: Dict[str, set] = {}
        for s_, i_, tx in paras:
            for t_ in set(_terms(tx)):
                term_chapters.setdefault(t_, set()).add(s_)
        n_ch = max(1, len(chapters))
        clause_terms = set(terms)
        exp_lo = cur[0] + m.rel_days
        exp_hi = cur[1] + m.rel_days
        # Round 10: first verify if ANY earlier same-work paragraph on the expected day [exp_lo, exp_hi]
        # already shares >= 2 clause terms; if so, the relative date matches and is not a conflict.
        matched_any = False
        for k in range(here):
            s_, i_, tx = paras[k]
            if s_ == m.seq or tx.lstrip().startswith("【"):
                continue
            d_k = para_day[(s_, i_)]
            if d_k[2] >= 0.45 and d_k[1] >= exp_lo and d_k[0] <= exp_hi:
                if len(clause_terms & set(_terms(tx))) >= 2:
                    matched_any = True
                    break
        if matched_any:
            continue
        best = None
        for t in clause_terms:
            occ = []
            for k in range(here):
                s_, i_, tx = paras[k]
                if t in tx:
                    occ.append(k)
            if not occ or len(occ) > 12:
                continue
            # Round 10: check ALL earlier matching occurrences; if any matches the expected relative day,
            # this relative reference ("昨晚", "前天晚上", etc.) is consistent and not a false alarm.
            valid_matches = []
            for k in occ:
                s_, i_, tx = paras[k]
                if s_ == m.seq:
                    continue
                if tx.lstrip().startswith("【"):
                    continue
                if re.search(r"昨天|昨日|昨晚|前天|那天|年前|當年|從前", tx):
                    continue
                d = para_day[(s_, i_)]
                if d[2] < 0.45:
                    continue
                shared = [x for x in clause_terms & set(_terms(tx))
                          if len(term_chapters.get(x, ())) < n_ch or n_ch <= 2]
                if len(shared) < 2:
                    continue
                if d[1] >= exp_lo and d[0] <= exp_hi:
                    matched_any = True
                    break
                valid_matches.append((k, d))
            if matched_any:
                break
            if not valid_matches:
                continue
            # If none matched expected day, link to the most recent matching occurrence (not an ancient one).
            k, d = valid_matches[-1]
            score = (len(t), k)
            if best is None or score > best[0]:
                best = (score, t, k, d, len(occ))
        if matched_any or best is None:
            continue
        _, t, k, d, nocc = best
        s, i, tx = paras[k]
        # expected day already computed above
        if d[1] >= exp_lo - 0 and d[0] <= exp_hi:
            continue
        # difference in days
        if d[1] < exp_lo:
            diff = exp_lo - d[1]
        else:
            diff = d[0] - exp_hi
        if diff < 1:
            continue
        conf = 0.45 + (0.1 if len(t) >= 2 else 0) + (0.05 if nocc == 1 else 0)
        lines = [
            f"[時間線候選｜相對日期與前文錨點不符] {m.seq} {m.pid}",
            f"此處：「{_clip(sent, 60)}」",
            f"「{m.text}」指的是第 {exp_lo if exp_lo == exp_hi else str(exp_lo) + '~' + str(exp_hi)} 天（以目前場景日為 0 往前推）。",
            f"相關詞「{t}」前文出現於 {s} P{i}：「{_clip(tx, 60)}」，該處場景日約為第 {d[0]} 天。",
            f"目前場景日約為第 {cur[0]} 天。請判斷該事件實際發生在哪一天，相對日期是否用錯。",
        ]
        out.append(Candidate("", "relative_date", round(min(conf, 0.75), 2), f"{m.seq} {m.pid}", [f"{s} P{i}"],
                             _packet(lines), "相對日期所指的事件，與前文時間錨點是否一致？",
                             {"term": t, "expected_day": [exp_lo, exp_hi], "linked_day": [d[0], d[1]], "current_day": [cur[0], cur[1]]}))
    return out



_DEADLINE_DATE_RE = re.compile(
    r"(?:離|距離|距)([0-9一二三四五六七八九十]+月[0-9一二三四五六七八九十初廿]+[日號])"
    r"|(?:([0-9一二三四五六七八九十]+月[0-9一二三四五六七八九十初廿]+[日號])(?:動工|開工|截止|到期|期限))"
)
_REMAIN_DAYS_RE = re.compile(r"(?:只剩|還剩|剩下|還有|僅剩|剩)([0-9一二三四五六七八九十兩]+)天")


def _parse_md_str(s: str) -> Optional[Tuple[int, int]]:
    m = re.match(r"([0-9一二三四五六七八九十]+)月([0-9一二三四五六七八九十初廿]+)[日號]", s or "")
    if not m:
        return None
    mth = cn2int(m.group(1))
    d_raw = m.group(2).replace("初", "").replace("廿", "二十")
    dd = cn2int(d_raw)
    if mth is None or dd is None or not (1 <= mth <= 12 and 1 <= dd <= 31):
        return None
    return (mth, dd)


def _deadline_countdown_candidates(chapters, mentions, snapshots, pmap) -> List[Candidate]:
    """Verify remaining-day counts against the active scene date and target deadline date."""
    out: List[Candidate] = []
    # Map (seq, para_index) -> scene date from snapshots
    para_date: Dict[Tuple[int, int], Tuple[int, int]] = {}
    last_date: Optional[Tuple[int, int]] = None
    by_para: Dict[Tuple[int, int], List[Mention]] = {}
    for m in mentions:
        by_para.setdefault((m.seq, m.para_index), []).append(m)
    for ch in chapters:
        for p in ch.paragraphs:
            ms = by_para.get((ch.seq, p.index), [])
            for m in ms:
                snap = snapshots.get(m.order)
                if snap and snap.get("date"):
                    last_date = snap["date"]
            if last_date is not None:
                para_date[(ch.seq, p.index)] = last_date

    active_deadline: Optional[Tuple[int, int]] = None
    active_deadline_loc: str = ""
    # Track remaining-day claims by scene date: (sm, sd) -> list of (days, seq, pi, text)
    claims_by_date: Dict[Tuple[int, int], List[Tuple[int, int, int, str]]] = {}
    seen_locs: set = set()

    for ch in chapters:
        for p in ch.paragraphs:
            txt = p.text
            for dm in _DEADLINE_DATE_RE.finditer(txt):
                d_str = dm.group(1) or dm.group(2)
                parsed = _parse_md_str(d_str)
                if parsed:
                    active_deadline = parsed
                    active_deadline_loc = f"{ch.seq} {p.pid}"
            sdate = para_date.get((ch.seq, p.index))
            if sdate is None:
                continue
            for rm in _REMAIN_DAYS_RE.finditer(txt):
                # Skip unrelated durations like 剩下三天就痊癒 if no deadline context and small
                days = cn2int(rm.group(1))
                if days is None or days <= 0 or days > 365:
                    continue
                if active_deadline is not None:
                    diff = _md_index(active_deadline[0], active_deadline[1]) - _md_index(sdate[0], sdate[1])
                    if diff < -180:
                        diff += sum(MONTH_LEN)
                    # Check mismatch against deadline if within plausible window (0..90 days)
                    if 0 <= diff <= 90 and abs(days - diff) >= 1 and abs(days - diff) <= 15:
                        # Only flag if paragraph mentions deadline or same-date claim disagrees
                        prev_claims = claims_by_date.get(sdate, [])
                        loc = f"{ch.seq} {p.pid}"
                        if loc not in seen_locs and (
                            _DEADLINE_DATE_RE.search(txt)
                            or re.search(r"動工|開工|期限|截止|到期|只剩|還剩", txt)
                            or any(pc[0] != days for pc in prev_claims)
                        ):
                            seen_locs.add(loc)
                            dm_, dd_ = active_deadline
                            sm_, sd_ = sdate
                            lines = [
                                f"[時間線候選｜倒數天數與場景日期不符] {loc}",
                                f"目前場景日期：{sm_}月{sd_}日；目標期限日期：{dm_}月{dd_}日（見 {active_deadline_loc}），直接相減應剩 {diff} 天。",
                                f"此處原文卻寫「{rm.group(0)}」（剩 {days} 天）：{_clip(txt, 90)}",
                            ]
                            if prev_claims:
                                pc = prev_claims[-1]
                                lines.append(f"同日先前記載（{pc[1]} P{pc[2]}）寫剩 {pc[0]} 天：「{_clip(pc[3], 60)}」")
                            lines.append("請核對場景是否已換日，或倒數天數計算有誤。")
                            out.append(Candidate(
                                "", "countdown_date_mismatch", 0.72, loc,
                                [active_deadline_loc] + ([f"{prev_claims[-1][1]} P{prev_claims[-1][2]}"] if prev_claims else []),
                                _packet(lines),
                                "此處剩餘天數與場景日期及期限日期是否一致？",
                                {"scene_date": list(sdate), "deadline_date": list(active_deadline), "expected_days": diff, "stated_days": days},
                            ))
                claims_by_date.setdefault(sdate, []).append((days, ch.seq, p.index, txt))
    return out


def analyze_work(chapters: Sequence[Any], work_id: str = "") -> WorkTimeline:
    """Analyze one work given ordered chapters. Returns mentions, timeline and candidate packets."""
    chs = normalize_chapters(chapters, work_id)
    mentions, pmap = assign_roles(chs)
    points, jumps, snapshots = build_timeline(chs, mentions, pmap)
    cands: List[Candidate] = []
    cands += _countdown_candidates(chs, mentions, snapshots, pmap)
    cands += _jump_candidates(jumps, pmap, chs)
    cands += _relative_candidates(chs, mentions, snapshots, pmap)
    cands += _deadline_countdown_candidates(chs, mentions, snapshots, pmap)
    for n, c in enumerate(cands, start=1):
        c.cid = f"TL{n:03d}"
    stats = {
        "chapters": len(chs),
        "paragraphs": sum(len(c.paragraphs) for c in chs),
        "mentions": len(mentions),
        "by_kind": {},
        "by_role": {},
        "candidates": len(cands),
    }
    for m in mentions:
        stats["by_kind"][m.kind] = stats["by_kind"].get(m.kind, 0) + 1
        stats["by_role"][m.role] = stats["by_role"].get(m.role, 0) + 1
    return WorkTimeline(work_id or (chs[0].work_id if chs else ""), [c.seq for c in chs], mentions, points, cands, stats)


def analyze_directory(directory: Union[str, Path]) -> Dict[str, WorkTimeline]:
    """Group chapter files in a directory by slug and analyze each work."""
    res = {}
    for slug, paths in group_chapter_dir(directory).items():
        res[slug] = analyze_work(load_chapter_files(paths, slug), slug)
    return res


def candidates_to_ai_requests(result: WorkTimeline, module: str = "novel") -> List[Dict[str, Any]]:
    """Convert candidates to diaolong-style AIRequest dicts (check_code TL-*)."""
    reqs = []
    for c in result.candidates:
        reqs.append({
            "request_id": f"{result.work_id}:{c.cid}",
            "check_code": "TL-" + c.kind.upper(),
            "checklist_code": "H4",
            "module": module,
            "priority": "medium" if c.confidence >= 0.6 else "low",
            "location": c.location,
            "span": c.packet,
            "question": c.question,
            "tool_context": {"related": c.related, "detail": c.detail, "confidence": c.confidence},
            "allowed_tools": ["verify_quote", "find_mentions"],
        })
    return reqs

