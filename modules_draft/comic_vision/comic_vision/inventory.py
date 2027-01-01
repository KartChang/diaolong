"""穿戴物、攜帶物與設定圖對照的題目資料。

第六輪盲考顯示，原本的固定特徵題目有三個缺口：
- 設定文字沒寫、但設定圖上一直都有的穿戴物（例如周硯的圍巾）完全沒有題目；
- 武器只問材質和樣式，沒有問整件是否從頭到尾完整；
- 花色、條紋、疤痕樣式、石頭顏色、齒輪樣式這類題目，只附整張設定圖，判讀不容易逐處比對。

這個檔案負責：
1. 從固定特徵文字抽出穿戴物和攜帶物，並讀入 traits.json 另外列出的項目（items）；
2. 替每個角色或道具找出對應的設定圖，必要時依 traits.json 的 references 裁出局部；
3. 判斷哪些特徵屬於花色、條紋、樣式、顏色，需要和設定圖並排比對。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

# 穿戴物與攜帶物的名稱。順序有意義：長的詞先比對，避免「長戟」又被算成「戟」。
ITEM_WORDS = [
    ("圍巾", "worn"), ("披風", "worn"), ("斗篷", "worn"), ("交叉帶", "worn"), ("交叉的布帶", "worn"),
    ("布帶", "worn"), ("皮帶", "worn"), ("背帶", "worn"), ("圍裙", "worn"), ("灰袍", "worn"),
    ("外套", "worn"), ("護目鏡", "worn"), ("目鏡", "worn"), ("手套", "worn"), ("帽", "worn"),
    ("長戟", "carried"), ("短弓", "carried"), ("弓", "carried"), ("箭袋", "carried"),
    ("長劍", "carried"), ("劍", "carried"), ("刀", "carried"), ("杖", "carried"), ("盾", "carried"),
    ("蒲扇", "carried"), ("湯勺", "carried"),
]
WEAPON_WORDS = {"長戟", "短弓", "弓", "長劍", "劍", "刀", "杖", "盾"}
# 同一個部位的不同寫法合併成一項
ITEM_ALIAS = {"弓": "短弓", "戟": "長戟", "交叉的布帶": "交叉帶", "布帶": "交叉帶", "皮帶": "交叉帶", "背帶": "交叉帶", "目鏡": "護目鏡"}

ABSENCE_RE = re.compile(r"(沒有|不帶|不戴|不可|不得|禁止)")

# 角色或道具名稱對應設定圖檔名的關鍵字
SUBJECT_REF_HINTS = {
    "阿灶": ["ref-cat", "cat"],
    "林昭陽": ["ref-outfit", "ref-face", "linzhaoyang"],
    "老砂鍋": ["ref-pot", "pot"],
    "方形紅磚炭爐": ["ref-stove", "stove"],
    "周硯": ["zhouyan-full", "zhouyan"],
    "老七": ["laoqi"],
    "舊齒輪": ["gear-four-spoke", "belt-master", "gear"],
}
TRAIT_REF_HINTS = [
    (["疤", "舊傷", "殘端"], {"林昭陽": ["ref-scar"], "阿灶": ["ref-cat"]}),
    (["臉", "花色", "三花", "虎斑"], {"林昭陽": ["ref-face"]}),
    (["握", "扇"], {"林昭陽": ["ref-grip"]}),
]

PATTERN_WORDS = ["三花", "虎斑", "條紋", "花色", "色塊", "斑", "疤", "舊傷", "殘端", "縫線", "針腳",
                 "樣式", "造型", "質感", "顏色", "風化石頭", "齒輪核心", "設計", "紋路"]


def _sentences(text: str) -> List[str]:
    # 逗號也切開：「弓是生鏽的木製短弓，……弓身上沒有金屬圓片」裡，否定只屬於後半句
    return [s for s in re.split(r"[。；;，,]", text) if s.strip()]


def derive_items(traits: Dict[str, Any]) -> List[Dict[str, Any]]:
    """從固定特徵文字抽出穿戴物與攜帶物，再加上 traits.json 的 items。"""
    items: List[Dict[str, Any]] = []
    seen = set()

    def add(subject: str, name: str, kind: str, source: str, **extra: Any) -> None:
        name = ITEM_ALIAS.get(name, name)
        key = (subject, name)
        if key in seen:
            return
        seen.add(key)
        items.append(dict(subject=subject, item=name, kind=kind, source=source,
                          weapon=name in WEAPON_WORDS, **extra))

    for subject, rows in traits.get("subjects", {}).items():
        for t in rows:
            for sent in _sentences(t["text"]):
                if ABSENCE_RE.search(sent):
                    continue  # 「不帶箭袋」「沒有外套」是要求不出現，原本的特徵題已經涵蓋
                rest = sent
                for word, kind in ITEM_WORDS:
                    if word in rest:
                        add(subject, word, kind, "trait:" + t["trait_id"])
                        rest = rest.replace(word, "")
    for row in traits.get("items", []) or []:
        subject = row["subject"]
        name = row["item"]
        key = (subject, ITEM_ALIAS.get(name, name))
        if key in seen:
            # 已由文字抽出，補上人工指定的設定圖
            for it in items:
                if (it["subject"], it["item"]) == key:
                    it.update({k: v for k, v in row.items() if k not in {"subject", "item"}})
            continue
        seen.add(key)
        items.append(dict(subject=subject, item=ITEM_ALIAS.get(name, name),
                          kind=row.get("kind", "worn"), source=row.get("source", "items"),
                          weapon=bool(row.get("weapon", ITEM_ALIAS.get(name, name) in WEAPON_WORDS)),
                          **{k: v for k, v in row.items() if k not in {"subject", "item", "kind", "source", "weapon"}}))
    return items


def _find_ref(refs: List[str], hints: List[str]) -> Optional[str]:
    for h in hints:
        for r in refs:
            if h in Path(r).stem:
                return r
    return None


def reference_for(subject: str, trait_text: str, refs: List[str], traits: Dict[str, Any],
                  model_sheet_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """找出某個特徵要比對的設定圖。回傳 {image, crop?, label}。"""
    spec = (traits.get("references") or {}).get(subject)
    if isinstance(spec, dict) and spec.get("image"):
        img = Path(spec["image"])
        if not img.is_absolute() and model_sheet_dir:
            img = Path(model_sheet_dir) / img
        if img.exists():
            return dict(image=str(img), crop=spec.get("crop"), label=img.stem)
    hints: List[str] = []
    for words, mapping in TRAIT_REF_HINTS:
        if any(w in trait_text for w in words) and subject in mapping:
            hints += mapping[subject]
    hints += SUBJECT_REF_HINTS.get(subject, [])
    hints.append(subject)
    found = _find_ref(refs, hints)
    if not found:
        found = _find_ref(refs, ["model-sheet"]) or (refs[0] if refs else None)
    if not found:
        return None
    return dict(image=found, crop=None, label=Path(found).stem)


def is_pattern_trait(trait: Dict[str, Any]) -> bool:
    if trait.get("compare_reference"):
        return True
    text = trait.get("text", "")
    return any(w in text for w in PATTERN_WORDS)
