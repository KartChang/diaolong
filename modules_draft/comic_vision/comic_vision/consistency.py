"""跨格一致性候選：整格向量找重複構圖，並列出定稿設定圖（model sheet）供比對。

這些都只產生候選與判讀封包，不直接判定，因為向量相似只能說明「畫面很像」，
道具走樣、多手、多一把弓這類細節要看圖才能確認。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from . import embed


def art_image(path: Path, panel_no: int, art_bottom: Optional[int] = None) -> Image.Image:
    im = Image.open(path).convert("RGB")
    top = 54 if panel_no == 1 else 0
    bottom = art_bottom if art_bottom else min(im.height, top + 1280)
    return im.crop((0, top, im.width, bottom))


def panel_embeddings(panels: List[Dict[str, Any]]) -> Optional[np.ndarray]:
    if not embed.available() or not panels:
        return None
    return embed.embed_images([p["art"] for p in panels])


def consistency_candidates(panels: List[Dict[str, Any]], E: Optional[np.ndarray],
                           dup_threshold: float = 0.93) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if E is None:
        return out
    S = E @ E.T
    n = len(panels)
    parent = list(range(n))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(n):
        for j in range(i + 1, n):
            if S[i, j] >= dup_threshold:
                parent[find(i)] = find(j)
    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    for members in groups.values():
        if len(members) < 2:
            continue
        labels = [panels[j]["panel"] for j in members]
        sim = max(float(S[a, b]) for a in members for b in members if a < b)
        out.append(dict(
            type="repeated_composition", panel=panels[members[0]]["panel"], panels=labels, severity="warning",
            source="candidate",
            similarity=round(sim, 3),
            message=f"{'、'.join(labels)} 的整格畫面向量相似度 ≥ {dup_threshold}，可能是重複構圖或同一姿勢反覆使用",
            question="這幾格是否幾乎是同一個構圖、姿勢與背景？若是推理或情緒的關鍵格，重複會削弱效果。",
        ))
    return out


def model_sheet_candidates(panels: List[Dict[str, Any]], sheet_dir: Optional[Path]) -> List[Dict[str, Any]]:
    """若有定稿設定圖，列出設定圖檔供判讀封包附上；比對本身交給視覺判讀。"""
    if not sheet_dir or not Path(sheet_dir).is_dir():
        return []
    refs = sorted(str(p) for p in Path(sheet_dir).iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
    if not refs:
        return []
    return [dict(type="model_sheet_reference", panel="*", severity="info", source="reference",
                 refs=refs, message=f"找到 {len(refs)} 張定稿設定圖，判讀封包會附上作為比對基準")]
