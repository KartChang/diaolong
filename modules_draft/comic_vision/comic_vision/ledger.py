"""腳本 ↔ 畫面的視覺帳本。

從漫畫腳本（characters 的 appearance／signature_items、每格 composition／characters）
與 README 的逐格故事節拍整理出每部作品的視覺帳本：角色固定特徵、招牌道具、鍋具、爐灶、服裝。
每一格依腳本列出的出場角色與構圖，挑出該格應該看得到的帳本條目，產生精簡判讀封包：
  {panel, image, raw_image, ledger_facts, questions}
視覺判讀器是可插拔的：analyze_comic(..., judge=callable)。沒有 judge 時，封包寫入
judge_packets.jsonl，由外部代理看圖回覆 judge_responses.jsonl。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

TRAIT_KEYS = [
    ("scar", ["疤"]),
    ("cookware", ["砂鍋", "鍋"]),
    ("stove", ["炭灶", "炭爐", "爐", "灶"]),
    ("weapon", ["長戟", "短弓", "弓", "針", "戟"]),
    ("outfit", ["圍裙", "外套", "布衣", "吏服", "長裙"]),
    ("animal_trait", ["缺損", "剪耳", "三花"]),
    ("prop", ["齒輪", "蒲扇", "銅勺", "木簪", "皮", "囊"]),
]


def _split_clauses(text: str) -> List[str]:
    return [c.strip() for c in re.split(r"[；;。]", text or "") if c.strip()]


def build_ledger(script: Optional[Dict[str, Any]], readme_text: str = "", bible: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ledger: Dict[str, Any] = {"characters": {}, "props": [], "panel_beats": {}, "sources": []}
    if script:
        ledger["sources"].append("script")
        for c in script.get("characters", []):
            name = (c.get("name") or "").split("（")[0]
            facts = []
            for clause in _split_clauses(c.get("appearance", "")):
                facts.append(clause)
            ledger["characters"][name] = dict(
                facts=facts,
                signature_items=list(c.get("signature_items", []) or []),
                outfits=[o.get("description", "") for o in c.get("outfits", []) or []],
                negative=list(c.get("negative", []) or []),
            )
        for p in script.get("panels", []):
            n = int(p.get("panel_no"))
            ledger["panel_beats"][n] = dict(
                characters=[(x or "").split("（")[0] for x in p.get("characters", []) or []],
                composition=p.get("composition", ""),
                balloons=[b.get("text", "") for b in p.get("balloons", []) or []],
                sfx=list(p.get("sfx", []) or []),
            )
    if readme_text:
        ledger["sources"].append("readme")
        for m in re.finditer(r"^-\s*p(\d{1,2})\s+(.+)$", readme_text, flags=re.M):
            n = int(m.group(1))
            ledger["panel_beats"].setdefault(n, {}).setdefault("readme_beat", m.group(2).strip())
    if bible:
        ledger["sources"].append("bible")
        for c in bible.get("characters", []) or []:
            name = (c.get("name") or "").split("（")[0]
            entry = ledger["characters"].setdefault(name, dict(facts=[], signature_items=[], outfits=[], negative=[]))
            for k in ("appearance", "外貌"):
                if c.get(k):
                    entry["facts"].extend(_split_clauses(c[k]))
    # 道具條目：從角色招牌物件與構圖中的關鍵道具整理
    props = {}
    for name, c in ledger["characters"].items():
        for s in c["signature_items"]:
            props.setdefault(s, dict(name=s, owner=name, kind=_kind(s)))
    for n, beat in ledger["panel_beats"].items():
        text = (beat.get("composition", "") or "") + (beat.get("readme_beat", "") or "")
        for kw, kind in [("砂鍋", "cookware"), ("炭灶", "stove"), ("炭爐", "stove"), ("長戟", "weapon"), ("短弓", "weapon"), ("齒輪", "prop")]:
            if kw in text:
                props.setdefault(kw, dict(name=kw, owner=None, kind=kind))
    ledger["props"] = list(props.values())
    return ledger


def _kind(s: str) -> str:
    for kind, keys in TRAIT_KEYS:
        if any(k in s for k in keys):
            return kind
    return "trait"


def panel_facts(ledger: Dict[str, Any], n: int) -> List[str]:
    beat = ledger["panel_beats"].get(n, {})
    facts: List[str] = []
    text = " ".join([beat.get("composition", "") or "", beat.get("readme_beat", "") or "",
                     " ".join(beat.get("balloons", []) or [])])
    chars = list(beat.get("characters", []) or [])
    for name in ledger["characters"]:
        if name and name in text and name not in chars:
            chars.append(name)
    for name in chars:
        c = ledger["characters"].get(name)
        if not c:
            continue
        for s in c["signature_items"]:
            facts.append(f"{name}的固定特徵：{s}")
        for o in c["outfits"][:1]:
            facts.append(f"{name}的服裝：{o}")
    for p in ledger["props"]:
        if p["name"] in text and not any(p["name"] in f for f in facts):
            facts.append(f"本格應出現的道具：{p['name']}")
    if beat.get("readme_beat"):
        facts.append(f"本格故事節拍：{beat['readme_beat']}")
    elif beat.get("composition"):
        facts.append(f"本格構圖說明：{beat['composition'][:120]}")
    if beat.get("balloons"):
        facts.append("本格台詞：" + "／".join(beat["balloons"]))
    return facts


QUESTIONS = [
    "畫面中的角色固定特徵（疤的左右側、服裝、動物特徵）是否與帳本一致？",
    "畫面中的道具（鍋、爐灶、武器、齒輪等）造型是否與帳本及其他格一致？有沒有憑空出現或消失的東西？",
    "畫面中的人數、手腳數量是否合理？有沒有多出來的人物、殘影看起來像另一個人，或缺少招牌武器？",
    "人物表情與動作是否符合本格台詞與故事節拍？",
]


def build_packets(ledger: Dict[str, Any], panels: List[Dict[str, Any]], flagged: Optional[Dict[str, List[str]]] = None,
                  mode: str = "all") -> List[Dict[str, Any]]:
    """mode='all'：每格一包；mode='flagged'：只送有程式線索的格子。"""
    packets = []
    for p in panels:
        n = p["panel_no"]
        hints = (flagged or {}).get(p["panel"], [])
        if mode == "flagged" and not hints:
            continue
        facts = panel_facts(ledger, n)
        packets.append(dict(
            packet_id=f"ledger-{p['panel']}",
            kind="script_image_ledger",
            panel=p["panel"],
            panel_no=n,
            image=p["path"],
            raw_image=p.get("raw_path"),
            ledger_facts=facts,
            code_hints=hints,
            questions=QUESTIONS,
        ))
    return packets
