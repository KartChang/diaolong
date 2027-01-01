"""漫畫／動畫的作品設定集接入：把每個角色與道具的定稿圖（model sheet）整理成視覺模組可用的比對基準。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}

# 檔名前綴對應的角色或道具名稱（用於把既有定稿圖資料夾自動登記進設定集）
FILENAME_SUBJECTS = [
    ("zhouyan", "周硯", "character"),
    ("laoqi", "老七", "character"),
    ("gear", "舊齒輪", "prop"),
    ("suwan", "蘇晚", "character"),
    ("shenmo", "沈墨", "character"),
    ("victim", "死者", "character"),
    ("oil_lamp", "油燈", "prop"),
    ("probe", "驗骨針", "prop"),
    ("dish", "白瓷盤", "prop"),
    ("inkstone", "硯台", "prop"),
    ("linzy", "林昭陽", "character"),
    ("linzhaoyang", "林昭陽", "character"),
    ("ref-cat", "阿灶", "character"),
    ("ref-face", "林昭陽", "character"),
    ("ref-outfit", "林昭陽", "character"),
    ("ref-scar", "林昭陽", "character"),
    ("ref-grip", "蒲扇", "prop"),
    ("ref-pot", "深褐老砂鍋", "prop"),
    ("ref-stove", "炭火老灶", "prop"),
    ("azao", "阿灶", "character"),
    ("xubo", "許伯", "character"),
]


def classify_model_sheet_file(name: str) -> Dict[str, str]:
    stem = Path(name).stem.lower()
    if stem in ("model-sheet", "model_sheet", "modelsheet"):
        return {"subject": "全體", "kind": "composite", "view": "總覽"}
    for prefix, subject, kind in FILENAME_SUBJECTS:
        if stem.startswith(prefix):
            view = stem[len(prefix):].strip("_-")
            return {"subject": subject, "kind": kind, "view": view}
    return {"subject": Path(name).stem, "kind": "unknown", "view": ""}


def collect_model_sheets(bible: Dict[str, Any], extra_dir: Optional[Path | str] = None) -> List[Dict[str, Any]]:
    """Return model-sheet references declared in the bible plus any images found in extra_dir."""
    base = Path(bible.get("_base_dir") or ".")
    refs: List[Dict[str, Any]] = []
    seen = set()
    for ms in bible.get("model_sheets", []) or []:
        p = Path(ms["path"])
        if not p.is_absolute():
            cands = [base / p, Path.cwd() / p]
            cands += [anc / p for anc in base.parents]
            p = next((c for c in cands if c.exists()), base / p)
        key = str(p.resolve()) if p.exists() else str(p)
        if key in seen:
            continue
        seen.add(key)
        refs.append({**ms, "path": str(p), "exists": p.exists()})
    if extra_dir:
        d = Path(extra_dir)
        if d.is_dir():
            for p in sorted(d.iterdir()):
                if p.suffix.lower() not in IMAGE_EXT:
                    continue
                key = str(p.resolve())
                if key in seen:
                    continue
                seen.add(key)
                refs.append({**classify_model_sheet_file(p.name), "path": str(p), "exists": True})
    return refs


def build_visual_reference(bible: Dict[str, Any], extra_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    """Interface for the comic vision module: per-subject model sheets and fixed visual traits."""
    refs = collect_model_sheets(bible, extra_dir)
    subjects: Dict[str, Dict[str, Any]] = {}
    for c in bible.get("characters", []) or []:
        subjects[c["name"]] = {
            "kind": "character",
            "aliases": c.get("aliases", []),
            "appearance": c.get("appearance", ""),
            "fixed_traits": c.get("appearance_traits", []),
            "negative": c.get("negative", ""),
            "model_sheets": [],
        }
    for it in bible.get("items", []) or []:
        subjects.setdefault(it["name"], {
            "kind": "prop", "aliases": it.get("aliases", []), "appearance": it.get("description", ""),
            "fixed_traits": it.get("traits", []), "negative": "", "model_sheets": [],
        })
    unassigned = []
    for r in refs:
        subj = r.get("subject", "")
        if subj == "驗骨針" and "玄鐵驗骨針" in subjects:
            subj = "玄鐵驗骨針"
        if subj == "舊齒輪" and "彎曲黃銅齒輪" in subjects:
            subj = "彎曲黃銅齒輪"
        if subj in subjects:
            subjects[subj]["model_sheets"].append(r["path"])
        else:
            unassigned.append(r)
    return {
        "schema_version": "diaolong-visual-reference-v1",
        "work": bible.get("work", {}),
        "subjects": subjects,
        "composite_or_unassigned": unassigned,
        "all_model_sheets": refs,
        "missing_files": [r["path"] for r in refs if not r.get("exists", True)],
        "visual_rules": bible.get("visual", {}),
    }


def handoff_to_vision_module(visual_reference: Dict[str, Any], panels_dir: Optional[Path | str] = None) -> Dict[str, Any]:
    """Call modules_draft/comic_vision if it exists and exposes compare_with_model_sheets; otherwise report plumbing only."""
    root = Path(__file__).resolve().parent.parent
    mod_dir = root / "modules_draft" / "comic_vision"
    if not mod_dir.exists():
        return {"status": "interface_only", "reason": "modules_draft/comic_vision 尚未建立，已輸出定稿圖比對基準供其讀取"}
    try:
        import sys
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        import importlib
        mod = importlib.import_module("modules_draft.comic_vision")
        fn = getattr(mod, "compare_with_model_sheets", None)
        if fn is None:
            return {"status": "interface_only", "reason": "comic_vision 尚未提供 compare_with_model_sheets 介面"}
        return {"status": "ran", "result": fn(visual_reference, str(panels_dir) if panels_dir else None)}
    except Exception as exc:  # pragma: no cover
        return {"status": "error", "reason": str(exc)}


def write_visual_reference(ref: Dict[str, Any], out_path: Path | str) -> None:
    Path(out_path).write_text(json.dumps(ref, ensure_ascii=False, indent=2) + "\n", "utf-8")
