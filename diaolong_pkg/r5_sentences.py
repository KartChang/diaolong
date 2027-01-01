"""Stable sentence ids C{chapter:02d}.S{n:02d} (split version r4-sent-v1).

Split after 。！？ and after a closing quote that follows them; quotes stay attached."""
from __future__ import annotations

import re
from typing import Any, Dict, List

SPLIT_VERSION = "r4-sent-v1"
_END = re.compile(r"(?<=[。！？][」』”’])|(?<=[。！？])(?![」』”’])")


def split_sentences(p: str) -> List[str]:
    return [s.strip() for s in _END.split(p or "") if s.strip()]


def split_chapters(chapters) -> List[Dict[str, Any]]:
    out = []
    for c in sorted(chapters, key=lambda x: x["seq"]):
        n = 0
        for pi, p in enumerate(c.get("paragraphs") or [], 1):
            for si, s in enumerate(split_sentences(p), 1):
                n += 1
                out.append({"sid": f"C{c['seq']:02d}.S{n:02d}", "chapter": c["seq"], "para": pi,
                            "sent_in_para": si, "text": s})
    return out
