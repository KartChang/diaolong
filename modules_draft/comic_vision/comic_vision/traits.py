"""固定特徵清單的讀取。

來源可以是結構化的 traits.json，也可以是作品自己的設定說明 Markdown
（例如 MODEL-TRAITS.md、model-sheet/NOTES.md）。只讀「固定特徵」段落，
「每格狀態」段落不列入，因為表情、姿勢、光線本來就可以隨格子改變。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

IMAGE_EXT = {".jpg", ".jpeg", ".png"}

REGION_RULES = [
    ("head", ["耳", "臉", "眼", "護目鏡", "目鏡", "髮", "頭", "面具", "嘴"]),
    ("limb", ["腿", "腳", "腕", "疤", "手", "手套", "爪", "傷"]),
    ("held", ["弓", "戟", "武器", "箭袋", "扇", "勺", "握"]),
    ("torso", ["服裝", "衣", "圍裙", "袍", "胸口", "胸前", "布帶", "皮帶", "外套", "袖"]),
    ("prop", ["鍋", "爐", "灶", "齒輪", "裂紋", "輻條", "內環", "鍋蓋", "鐵圈"]),
    ("pattern", ["三花", "虎斑", "斑", "毛色", "條紋"]),
]

SIDE_RE = re.compile(r"(左耳|右耳|左後腿|右後腿|左手|右手|左腕|右腕|左側|右側|自己的左|自己的右)")
ABSENT_RE = re.compile(r"(沒有|不可|不是|不帶|不戴|不得|禁止)")


def _region(text: str) -> str:
    for name, keys in REGION_RULES:
        if any(k in text for k in keys):
            return name
    return "whole"


def _trait(subject: str, text: str, idx: int) -> Dict[str, Any]:
    text = text.strip().rstrip("。")
    return dict(
        trait_id=f"{subject}-{idx}",
        subject=subject,
        text=text,
        region=_region(text),
        sided=bool(SIDE_RE.search(text)),
        expects_absence=bool(ABSENT_RE.search(text)),
    )


def parse_traits_markdown(text: str) -> Dict[str, Any]:
    """解析設定說明。回傳 {subjects: {名稱: [trait...]}}。"""
    subjects: Dict[str, List[Dict[str, Any]]] = {}
    mode = None  # fixed / state / None
    current: Optional[str] = None
    counters: Dict[str, int] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            title = line.lstrip("#").strip()
            if "每格狀態" in title or "可以隨" in title:
                mode = "state"
                current = None
                continue
            if "固定特徵" in title:
                mode = "fixed"
                current = None
                continue
            if mode == "fixed" or mode is None:
                # 以角色或道具名稱為小標
                name = re.sub(r"^[\d.、\s]+", "", title)
                if mode is None and ("設定" in name or "說明" in name or "輪" in name):
                    continue
                current = name
                subjects.setdefault(current, [])
            continue
        if mode == "state":
            continue
        m = re.match(r"^[-*]\s*(.+)$", line)
        if m and current:
            body = m.group(1)
            counters[current] = counters.get(current, 0) + 1
            subjects[current].append(_trait(current, body, counters[current]))
            continue
        # 「周硯：……。老七：……。」同一段列出多個角色
        if "：" in line and not line.startswith("|"):
            parts = re.split(r"(?=(?:^|。)\s*[^：。]{1,8}：)", line)
            for part in parts:
                part = part.strip("。 ")
                if "：" not in part:
                    continue
                name, body = part.split("：", 1)
                name = name.strip()
                if not name or len(name) > 8:
                    continue
                for sent in [s for s in re.split(r"[。；]", body) if s.strip()]:
                    counters[name] = counters.get(name, 0) + 1
                    subjects.setdefault(name, []).append(_trait(name, sent, counters[name]))
    subjects = {k: v for k, v in subjects.items() if v}
    return {"subjects": subjects}


def load_traits(traits_path: Optional[Path] = None, model_sheet_dir: Optional[Path] = None) -> Dict[str, Any]:
    candidates: List[Path] = []
    if traits_path:
        candidates.append(Path(traits_path))
    if model_sheet_dir:
        d = Path(model_sheet_dir)
        candidates += [d / "traits.json", d / "NOTES.md", d.parent / "MODEL-TRAITS.md", d / "MODEL-TRAITS.md"]
    for c in candidates:
        if not c.exists():
            continue
        if c.suffix == ".json":
            data = json.loads(c.read_text("utf-8"))
            data.setdefault("source", str(c))
            return data
        data = parse_traits_markdown(c.read_text("utf-8"))
        data["source"] = str(c)
        if data["subjects"]:
            return data
    return {"subjects": {}, "source": None}


def model_sheet_images(model_sheet_dir: Optional[Path]) -> List[str]:
    if not model_sheet_dir or not Path(model_sheet_dir).is_dir():
        return []
    out = []
    for p in sorted(Path(model_sheet_dir).iterdir()):
        if p.suffix.lower() in IMAGE_EXT and "retired" not in p.parts and "gear-p10" not in p.name:
            out.append(str(p))
    return out
