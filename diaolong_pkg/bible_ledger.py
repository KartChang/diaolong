"""Bible-seeded ledger: abilities and limits, object locations, secrets and knowers, timeline.

Reads the author's outline.md and foreshadowing.md (or a directory / bible path given to --bible).
Only lines that state a rule, a location, a secret or a dated event become entries. Each entry keeps
its source file and line. Text extraction from chapters is only a supplement (see ability_ledger).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

ABILITY_CUE = re.compile(r"能力|天賦|聽見|聽得|感知|看見|能看|讀心|心聲|遺澤|問寂尺|只能|必須|不得|不能|限制|反噬|條件")
LIMIT_CUE = re.compile(r"只能|必須|不得|不能|須|才(?:能|聽|看)|限制|反噬|前提|條件|只要")
OBJECT_CUE = re.compile(r"收在|放在|存於|存進|交給|持有|帶在|藏在|鎖在|留在|保管|去向|位於|放進|收入")
SECRET_CUE = re.compile(r"其實|秘密|瞞|隱瞞|不知|不知道|只有.{0,8}知道|保密|真實身分|真正原因")
KNOWER_CUE = re.compile(r"知道|得知|知情|聽說|看見|告訴|透露")
TIME_CUE = re.compile(r"第\s*[\d一二三四五六七八九十百]+\s*[天日]|週[一二三四五六日]|第[一二三四五六七八九十]+日|時間軸|日程")
CHAPTER_RE = re.compile(r"第\s*(\d+)\s*章")


def bible_files(path: Path | str) -> List[Path]:
    p = Path(path)
    if p.is_dir():
        return [p / n for n in ("outline.md", "foreshadowing.md", "bible.md") if (p / n).exists()]
    if p.is_file():
        out = [p]
        for n in ("outline.md", "foreshadowing.md"):
            q = p.parent / n
            if q.exists() and q not in out:
                out.append(q)
        return out
    return []


def _kind(line: str) -> Optional[str]:
    if TIME_CUE.search(line):
        return "timeline"
    if SECRET_CUE.search(line):
        return "secret"
    if OBJECT_CUE.search(line):
        return "object"
    if ABILITY_CUE.search(line) and LIMIT_CUE.search(line):
        return "ability_limit"
    if ABILITY_CUE.search(line):
        return "ability"
    return None


def build_bible_ledger(path: Path | str) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for f in bible_files(path):
        for ln, raw in enumerate(f.read_text("utf-8").splitlines(), 1):
            line = raw.strip()
            if len(line) < 8 or line.startswith("#") or set(line) <= set("|-: "):
                continue
            kind = _kind(line)
            if not kind:
                continue
            chapters = sorted({int(x) for x in CHAPTER_RE.findall(line)})
            entries.append({"kind": kind, "text": line[:600], "source": f.name, "line": ln, "chapters": chapters,
                            "has_limit": bool(LIMIT_CUE.search(line))})
    return entries


def summary(entries: List[Dict[str, Any]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for e in entries:
        out[e["kind"]] = out.get(e["kind"], 0) + 1
    out["total"] = len(entries)
    return out
