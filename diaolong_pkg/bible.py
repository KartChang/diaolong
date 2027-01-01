"""作品設定集（Story Bible）— schema、載入、Markdown 轉換與人讀渲染。

設定集是作品的「第 0 章」權威設定。每一筆條目都可以帶 valid_from／valid_to（生效章節區間）
與 versions（版本歷史），讓設定在故事中途變更時仍能追溯。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "diaolong-bible-v1"

SECTIONS = (
    "characters",
    "world_rules",
    "relationships",
    "timeline",
    "geography",
    "items",
    "foreshadowing",
    "power_system",
)

SECTION_LABELS = {
    "characters": "角色",
    "world_rules": "世界規則",
    "relationships": "人脈關係",
    "timeline": "時間軸",
    "geography": "地理與距離",
    "items": "重要道具",
    "foreshadowing": "伏筆與回收",
    "power_system": "力量體系",
}

_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9}


def cn_to_int(s: str) -> Optional[int]:
    s = (s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    section = 0
    num = 0
    units = {"十": 10, "百": 100, "千": 1000}
    for ch in s:
        if ch in _CN_DIGITS:
            num = _CN_DIGITS[ch]
        elif ch in units:
            section += (num if num else 1) * units[ch]
            num = 0
        elif ch == "萬":
            section = (section + num) * 10000
            total += section
            section = 0
            num = 0
        else:
            return None
    return total + section + num


def _strip_md(s: str) -> str:
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s or "")
    return s.replace(chr(96), "").strip()


def _first_chapter_no(s: str) -> Optional[int]:
    m = re.search(r"第\s*([0-9一二三四五六七八九十百千]+)\s*章", s or "")
    return cn_to_int(m.group(1)) if m else None


def _all_chapter_nos(s: str) -> List[int]:
    return [int(x) for x in re.findall(r"[0-9]+", s or "")]


def new_bible(title: str = "", slug: str = "") -> Dict[str, Any]:
    b: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "work": {"title": title, "slug": slug, "genre": "", "author": "", "planned_chapters": None,
                 "logline": "", "rating": ""},
    }
    for sec in SECTIONS:
        b[sec] = []
    b["visual"] = {"palette": [], "aspect_ratio": "", "spoiler_boundary": "", "forbidden": [], "notes": []}
    b["model_sheets"] = []
    b["sources"] = []
    return b


def make_entry(entry_id: str, **fields: Any) -> Dict[str, Any]:
    e: Dict[str, Any] = {"id": entry_id}
    e.update(fields)
    e.setdefault("valid_from", 0)
    e.setdefault("valid_to", None)
    if not e.get("versions"):
        e["versions"] = [{
            "version": 1,
            "valid_from": e["valid_from"],
            "valid_to": e["valid_to"],
            "changed_at_chapter": None,
            "note": "初版設定",
        }]
    return e


def validate_bible(bible: Dict[str, Any]) -> List[str]:
    problems: List[str] = []
    if not isinstance(bible, dict):
        return ["設定集根節點必須是物件"]
    if bible.get("schema_version") != SCHEMA_VERSION:
        problems.append("schema_version 應為 " + SCHEMA_VERSION)
    if not isinstance(bible.get("work"), dict):
        problems.append("缺少 work 物件")
    seen = set()
    for sec in SECTIONS:
        entries = bible.get(sec, [])
        if not isinstance(entries, list):
            problems.append(sec + " 必須是陣列")
            continue
        for i, e in enumerate(entries):
            if not isinstance(e, dict):
                problems.append(f"{sec}[{i}] 必須是物件")
                continue
            eid = e.get("id")
            if not eid:
                problems.append(f"{sec}[{i}] 缺少 id")
            elif eid in seen:
                problems.append(f"條目 id 重複：{eid}")
            seen.add(eid)
            vf, vt = e.get("valid_from", 0), e.get("valid_to")
            if vf is not None and not isinstance(vf, int):
                problems.append(f"{eid} 的 valid_from 必須是整數章號")
            if vt is not None and not isinstance(vt, int):
                problems.append(f"{eid} 的 valid_to 必須是整數章號或 null")
            if isinstance(vf, int) and isinstance(vt, int) and vt < vf:
                problems.append(f"{eid} 的 valid_to 早於 valid_from")
            if not isinstance(e.get("versions", []), list):
                problems.append(f"{eid} 的 versions 必須是陣列")
    for i, ms in enumerate(bible.get("model_sheets", []) or []):
        if not isinstance(ms, dict) or not ms.get("path"):
            problems.append(f"model_sheets[{i}] 缺少 path")
    return problems


def load_bible(path: Path | str) -> Dict[str, Any]:
    """Load bible.json, bible.md, or a directory containing either (plus sibling planning files)."""
    p = Path(path)
    if p.is_dir():
        for cand in ("bible.json", "bible.md", "outline.md"):
            if (p / cand).exists():
                p = p / cand
                break
        else:
            raise FileNotFoundError(f"{p} 裡找不到 bible.json、bible.md 或 outline.md")
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text("utf-8"))
        data.setdefault("schema_version", SCHEMA_VERSION)
    else:
        parent = p.parent
        extra = {}
        for name in ("foreshadowing.md", "outline.md", "ending.md", "state.md"):
            if (parent / name).exists():
                extra[name] = (parent / name).read_text("utf-8")
        data = convert_markdown_bible(p.read_text("utf-8"), foreshadowing_md=extra.get("foreshadowing.md"),
                                      outline_md=extra.get("outline.md"), ending_md=extra.get("ending.md"),
                                      state_md=extra.get("state.md"))
    data["_source_path"] = str(p)
    data["_base_dir"] = str(p.parent)
    return data


def save_bible(bible: Dict[str, Any], path: Path | str) -> None:
    clean = {k: v for k, v in bible.items() if not k.startswith("_")}
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", "utf-8")


def entry_active_at(entry: Dict[str, Any], chapter: int) -> bool:
    vf = entry.get("valid_from", 0) or 0
    vt = entry.get("valid_to")
    if chapter < vf:
        return False
    if vt is not None and chapter > vt:
        return False
    return True


def effective_entry(entry: Dict[str, Any], chapter: int) -> Optional[Dict[str, Any]]:
    """Entry as it stands at a chapter, honouring version history (a version may carry overriding 'fields')."""
    if not entry_active_at(entry, chapter):
        return None
    out = dict(entry)
    versions = sorted([v for v in entry.get("versions", []) if isinstance(v, dict)],
                      key=lambda v: (v.get("valid_from") or 0, v.get("version") or 0))
    chosen = None
    for v in versions:
        vf = v.get("valid_from") or 0
        vt = v.get("valid_to")
        if vf <= chapter and (vt is None or chapter <= vt):
            chosen = v
    if chosen and isinstance(chosen.get("fields"), dict):
        out.update(chosen["fields"])
        out["_version"] = chosen.get("version")
    return out


def _quoted_terms(s: str) -> List[str]:
    return [t for t in re.findall(r"[「『]([^」』]{2,12})[」』]", s or "")]


def iter_facts(bible: Dict[str, Any], chapter: Optional[int] = None) -> List[Dict[str, Any]]:
    """Flatten a bible into atomic authoritative chapter-0 facts (provenance=bible)."""
    facts: List[Dict[str, Any]] = []

    def add(entry, section, subject, attribute, value, text, aliases=None, keywords=None, suffix=""):
        if value in (None, "", [], {}):
            return
        facts.append({
            "fact_id": f"{entry.get('id')}:{attribute}{suffix}",
            "entry_id": entry.get("id"),
            "section": section,
            "subject": subject,
            "aliases": list(aliases or []),
            "attribute": attribute,
            "value": value,
            "text": text,
            "valid_from": entry.get("valid_from", 0) or 0,
            "valid_to": entry.get("valid_to"),
            "provenance": "bible",
            "chapter": 0,
            "keywords": list(dict.fromkeys([subject] + list(aliases or []) + list(keywords or []))),
        })

    for sec in SECTIONS:
        for raw in bible.get(sec, []) or []:
            e = effective_entry(raw, chapter) if chapter is not None else raw
            if e is None:
                continue
            if sec == "characters":
                name = e.get("name", "")
                al = list(e.get("aliases", []) or [])
                if e.get("age") is not None:
                    add(e, sec, name, "age", e["age"], f"{name}的年齡是 {e['age']} 歲", al)
                if e.get("gender"):
                    add(e, sec, name, "gender", e["gender"], f"{name}的性別是{e['gender']}", al)
                if e.get("appearance"):
                    add(e, sec, name, "appearance", e["appearance"], f"{name}的外貌：{e['appearance']}", al)
                for j, t in enumerate(e.get("appearance_traits", []) or []):
                    add(e, sec, name, "appearance_trait", t, f"{name}的固定外貌特徵：{t}", al, suffix=f"#{j}")
                if e.get("personality"):
                    add(e, sec, name, "personality", e["personality"], f"{name}的性格：{e['personality']}", al)
                for j, t in enumerate(e.get("speech_habits", []) or []):
                    add(e, sec, name, "speech_habit", t, f"{name}的說話習慣：{t}", al, suffix=f"#{j}")
                if e.get("ability_caps"):
                    add(e, sec, name, "ability_caps", e["ability_caps"], f"{name}的能力與上限：{e['ability_caps']}", al)
                if e.get("identity"):
                    add(e, sec, name, "identity", e["identity"], f"{name}的身分：{e['identity']}", al)
                for j, h in enumerate(e.get("habits", []) or []):
                    add(e, sec, name, "habit", h, f"{name}的習慣：{h}", al, suffix=f"#{j}")
                if e.get("habit_forbidden_scenes"):
                    add(e, sec, name, "habit_forbidden_scenes", e["habit_forbidden_scenes"],
                        f"{name}習慣禁用場景：{e['habit_forbidden_scenes']}", al)
                if e.get("speech_profile"):
                    add(e, sec, name, "speech_profile", e["speech_profile"], f"{name}的口吻設定：{e['speech_profile']}", al)
                if e.get("address_forms"):
                    add(e, sec, name, "address_forms", e["address_forms"], f"{name}對他人的稱呼：{e['address_forms']}", al)
            elif sec == "world_rules":
                rule = e.get("rule", "")
                details = e.get("details") or []
                full = rule + ("；" + "；".join(details) if details else "")
                extra_parts = []
                if e.get("trigger_scene"):
                    extra_parts.append(f"觸發場景：{e['trigger_scene']}")
                if e.get("forbidden_action"):
                    extra_parts.append(f"禁止動作：{e['forbidden_action']}")
                if e.get("allowed_alternative"):
                    extra_parts.append(f"合法替代：{e['allowed_alternative']}")
                full_ext = full + ("；" + "；".join(extra_parts) if extra_parts else "")
                add(e, sec, e.get("title") or e.get("id"), "rule", full_ext, f"世界規則「{e.get('title', '')}」：{full_ext}",
                    keywords=e.get("keywords"))
            elif sec == "power_system":
                add(e, sec, e.get("name") or e.get("id"), "power_stage", e.get("description"),
                    f"力量體系「{e.get('name', '')}」：{e.get('description', '')}", keywords=e.get("keywords"))
            elif sec == "relationships":
                a, b = e.get("from", ""), e.get("to", "")
                add(e, sec, a, "relationship", e.get("relation"), f"{a}的人物關係：{e.get('relation')}",
                    keywords=[b] if b else [])
            elif sec == "timeline":
                add(e, sec, (e.get("event", "") or e.get("id"))[:20], "timeline", e.get("date"),
                    f"時間軸：{e.get('date', '')}　{e.get('event', '')}", keywords=e.get("keywords"))
            elif sec == "geography":
                o, d = e.get("origin", ""), e.get("destination", "")
                desc = "、".join(x for x in [
                    f"距離{e['distance']}" if e.get("distance") else "",
                    f"路程{e['travel_time']}" if e.get("travel_time") else "",
                    e.get("notes", ""),
                ] if x)
                add(e, sec, o, "geography", desc, f"{o}到{d}：{desc}", keywords=[d] if d else [])
            elif sec == "items":
                name = e.get("name", "")
                al = list(e.get("aliases", []) or [])
                if e.get("owner"):
                    add(e, sec, name, "owner", e["owner"], f"{name}的持有人是{e['owner']}", al)
                if e.get("state"):
                    add(e, sec, name, "state", e["state"], f"{name}的狀態是{e['state']}", al)
                if e.get("description"):
                    add(e, sec, name, "description", e["description"], f"{name}：{e['description']}", al)
                for j, t in enumerate(e.get("traits", []) or []):
                    add(e, sec, name, "trait", t, f"{name}的固定特徵：{t}", al, suffix=f"#{j}")
            elif sec == "foreshadowing":
                add(e, sec, e.get("id"), "foreshadowing", e.get("text"),
                    f"伏筆 {e.get('id')}：{e.get('text')}（第 {e.get('planted_chapter')} 章埋設，預定第 {e.get('planned_payoff_chapter')} 章回收）",
                    keywords=e.get("keywords"))
    for idx_rk, rk in enumerate(bible.get("reader_known", []) or []):
        rk_ch = rk.get("chapter")
        if chapter is not None and isinstance(rk_ch, int) and rk_ch > chapter:
            continue
        fact_txt = rk.get("fact", "")
        if not fact_txt:
            continue
        facts.append({
            "fact_id": f"reader_known:{idx_rk}",
            "entry_id": rk.get("id", f"RK-{idx_rk+1}"),
            "section": "reader_known",
            "subject": rk.get("subject", "讀者已知"),
            "aliases": [],
            "attribute": "reader_known",
            "value": fact_txt,
            "text": f"讀者已知（Ch.{rk_ch} P.{rk.get('paragraph', '?')}）：{fact_txt}",
            "valid_from": rk_ch or 0,
            "valid_to": None,
            "provenance": "reader_known",
            "chapter": rk_ch or 0,
            "keywords": list(rk.get("keywords") or [rk.get("subject", "")]),
        })
    return facts


# ---------------------------------------------------------------- markdown conversion

def _parse_sections(md: str) -> Tuple[str, List[Tuple[str, List[str]]]]:
    title = ""
    sections: List[Tuple[str, List[str]]] = []
    cur: Optional[Tuple[str, List[str]]] = None
    for line in md.splitlines():
        if line.startswith("# ") and not title:
            title = line[2:].strip()
            continue
        if line.startswith("## "):
            cur = (line[3:].strip(), [])
            sections.append(cur)
            continue
        if cur is not None:
            cur[1].append(line)
    return title, sections


def _parse_foreshadowing_table(md: str) -> List[Dict[str, Any]]:
    out = []
    for line in md.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 5 or not re.match(r"^F\d+", cells[0]):
            continue
        out.append(make_entry(
            cells[0],
            text=cells[1],
            planted_chapter=_first_chapter_no(cells[2]),
            progress_chapters=_all_chapter_nos(cells[3]),
            planned_payoff_chapter=_first_chapter_no(cells[4]),
            payoff=cells[5] if len(cells) > 5 else "",
            keywords=_quoted_terms(cells[1]),
        ))
    return out


def _extract_age(text: str) -> Optional[int]:
    m = re.search(r"([0-9]+|[一二三四五六七八九十]+)\s*歲", text or "")
    return cn_to_int(m.group(1)) if m else None


def _aliases_from_name(name: str) -> Tuple[str, List[str]]:
    name = (name or "").strip()
    paren = re.findall(r"[（(]([^）)]+)[）)]", name)
    name_wo = re.sub(r"[（(][^）)]*[）)]", "", name).strip()
    parts = [p.strip() for p in re.split(r"[／/]", name_wo) if p.strip()]
    parts += [x.strip() for grp in paren for x in re.split(r"[／/、]", grp) if x.strip()]
    if not parts:
        return name, []
    aliases = []
    for p in parts[1:]:
        p = re.sub(r"^遊戲\s*ID\s*[:：]\s*", "", p).strip()
        if p:
            aliases.append(p)
    return parts[0], aliases


def _guess_gender(text: str) -> str:
    if re.search(r"女性|少女|女子|女主", text):
        return "女"
    if re.search(r"男性|少年|青年男|男主|長者|中年文官", text):
        return "男"
    return ""


_TRAIT_RE = re.compile(r"疤|缺|剪耳|手套|缺口|齒輪|目鏡|髮環|鳶盾|護目鏡|殘肢|斷")


def _appearance_traits(appearance: str, notes: List[str]) -> List[str]:
    traits = []
    for src in [appearance] + list(notes or []):
        for sent in re.split(r"[。；;]", src or ""):
            if _TRAIT_RE.search(sent):
                traits.append(sent.strip(" ，,"))
    return list(dict.fromkeys(t for t in traits if t))


def _rel_target(rel: str) -> str:
    m = re.match(r"^(.{1,8}?)的", rel)
    return m.group(1) if m else ""


def convert_markdown_bible(
    bible_md: str,
    foreshadowing_md: Optional[str] = None,
    outline_md: Optional[str] = None,
    ending_md: Optional[str] = None,
    state_md: Optional[str] = None,
) -> Dict[str, Any]:
    """Convert the project's markdown bible (plus foreshadowing/outline/ending/state) into bible.json."""
    title, sections = _parse_sections(bible_md)
    b = new_bible()
    m = re.search(r"《(.+?)》", title)
    b["work"]["title"] = m.group(1) if m else title
    b["sources"].append("bible.md")
    char_notes: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    fence = chr(96) * 3

    for head, lines in sections:
        # 「三、主要角色設定」這類帶編號的標題，去掉編號後再判斷
        head = re.sub(r"^[一二三四五六七八九十百\d]+\s*[、.．]\s*", "", head).strip()
        if head.startswith("基本資訊"):
            for ln in lines:
                mm = re.match(r"^\s*-\s*\*\*(.+?)\*\*\s*[:：]\s*(.+)$", ln)
                if not mm:
                    continue
                k, v = mm.group(1).strip(), _strip_md(mm.group(2))
                if k == "書名":
                    b["work"]["title"] = v
                elif k.lower() == "slug":
                    b["work"]["slug"] = v
                elif k == "類型":
                    b["work"]["genre"] = v
                elif k == "作者":
                    b["work"]["author"] = v
                elif k == "預計篇幅":
                    n = re.search(r"([0-9,]+)\s*章", v)
                    b["work"]["planned_chapters"] = int(n.group(1).replace(",", "")) if n else None
                    b["work"]["planned_chapters_note"] = v
                elif k == "一句話簡介":
                    b["work"]["logline"] = v
                elif k.startswith("分級"):
                    b["work"]["rating"] = v
        elif head.startswith("世界觀"):
            idx = 0
            current: Optional[Dict[str, Any]] = None
            for ln in lines:
                mm = re.match(r"^\s*(\d+)\.\s*(.+)$", ln)
                sub = re.match(r"^\s{2,}-\s*(.+)$", ln)
                if mm:
                    idx += 1
                    body = _strip_md(mm.group(2))
                    tm = re.match(r"^([^：:]{2,20})[：:](.+)$", body)
                    current = make_entry(f"WR{idx:02d}", title=tm.group(1) if tm else f"規則{idx}",
                                         rule=tm.group(2).strip() if tm else body, category="world", details=[])
                    b["world_rules"].append(current)
                elif sub and current is not None:
                    current["details"].append(_strip_md(sub.group(1)))
        elif head.startswith("力量體系") or head.startswith("職業與副本"):
            idx = 0
            for ln in lines:
                mm = re.match(r"^\s*(?:\d+\.|-)\s*(.+)$", ln)
                if not mm:
                    continue
                idx += 1
                body = _strip_md(mm.group(1))
                tm = re.match(r"^([^：:]{2,30})[：:](.+)$", body)
                b["power_system"].append(make_entry(f"PS{idx:02d}", name=tm.group(1) if tm else body[:20],
                                                    description=tm.group(2).strip() if tm else body))
        elif head.startswith("主要角色"):
            current = None
            for ln in lines:
                mm = re.match(r"^\s*\d+\.\s*\*\*(.+?)\*\*\s*[:：]?\s*(.*)$", ln)
                sub = re.match(r"^\s{2,}-\s*(.+)$", ln)
                if mm:
                    label = mm.group(1)
                    nm = re.match(r"^([^（(]+)", label)
                    raw_name = nm.group(1).strip() if nm else label
                    name, aliases = _aliases_from_name(raw_name)
                    meta = label[len(nm.group(1)):] if nm else ""
                    current = {"name": name, "aliases": aliases, "age": _extract_age(meta),
                               "role": meta.strip("（）() "), "personality": "", "identity": "",
                               "key_items": "", "notes": []}
                    if mm.group(2).strip():
                        current["notes"].append(_strip_md(mm.group(2)))
                    char_notes[name] = current
                    order.append(name)
                elif sub and current is not None:
                    body = _strip_md(sub.group(1))
                    km = re.match(r"^([^：:]{2,8})[：:](.+)$", body)
                    if km and km.group(1) == "性格":
                        current["personality"] = km.group(2).strip()
                    elif km and km.group(1) == "身分":
                        current["identity"] = km.group(2).strip()
                    elif km and km.group(1) == "關鍵物品":
                        current["key_items"] = km.group(2).strip()
                    else:
                        current["notes"].append(body)
        elif head.startswith("角色設定 JSON"):
            block = "\n".join(lines)
            jm = re.search(re.escape(fence) + r"json\s*(.+?)" + re.escape(fence), block, re.S)
            arr = []
            if jm:
                try:
                    arr = json.loads(jm.group(1))
                except Exception:
                    arr = []
            for c in arr:
                name, aliases = _aliases_from_name(c.get("name", ""))
                note = char_notes.get(name)
                if note is None:
                    for k in char_notes:
                        if k in name or name in k:
                            note = char_notes[k]
                            break
                appearance = c.get("外貌") or c.get("appearance") or ""
                b["characters"].append(make_entry(
                    f"CH{len(b['characters']) + 1:02d}",
                    name=name, aliases=aliases,
                    role=c.get("role") or (note or {}).get("role", ""),
                    age=(note or {}).get("age") or _extract_age(appearance),
                    gender=_guess_gender(appearance + (c.get("role") or "")),
                    appearance=appearance,
                    appearance_traits=_appearance_traits(appearance, (note or {}).get("notes", [])),
                    personality=(note or {}).get("personality", ""),
                    speech_habits=[], ability_caps="",
                    identity=(note or {}).get("identity", ""),
                    key_items=(note or {}).get("key_items", ""),
                    relationships_text=c.get("relationships", ""),
                    negative=c.get("negative", ""), visual_notes=c.get("ref_note", ""),
                    notes=(note or {}).get("notes", []), model_sheets=[],
                ))
                for rel in re.split(r"[；;]", c.get("relationships", "") or ""):
                    rel = rel.strip().rstrip("。")
                    if rel:
                        b["relationships"].append(make_entry(
                            f"REL{len(b['relationships']) + 1:02d}",
                            **{"from": name, "to": _rel_target(rel), "relation": rel}))
        elif head.startswith("畫風"):
            for ln in lines:
                mm = re.match(r"^\s*-\s*\*\*(.+?)\*\*\s*[:：]\s*(.+)$", ln)
                if not mm:
                    continue
                k, v = mm.group(1), _strip_md(mm.group(2))
                if k == "主色調":
                    b["visual"]["palette"] = re.findall(r"#[0-9A-Fa-f]{6}", v)
                    b["visual"]["palette_note"] = v
                elif k == "畫面比例":
                    b["visual"]["aspect_ratio"] = v
                elif k == "劇透邊界":
                    b["visual"]["spoiler_boundary"] = v
                elif k == "禁畫項":
                    b["visual"]["forbidden"] = [x.strip() for x in re.split(r"[、，,]", v) if x.strip()]
                else:
                    b["visual"]["notes"].append(f"{k}：{v}")

    known = {c["name"] for c in b["characters"]}
    for name in order:
        if name in known or any(name in k or k in name for k in known):
            continue
        note = char_notes[name]
        # 年齡常寫在冒號後的說明開頭（「二十歲，……」），不只寫在括號裡
        age = note["age"]
        if age is None and note["notes"]:
            am = re.match(r"^\s*(?:今年|年方|現年)?\s*([0-9]+|[一二三四五六七八九十百]+)\s*歲", note["notes"][0])
            if am:
                age = cn_to_int(am.group(1))
        b["characters"].append(make_entry(
            f"CH{len(b['characters']) + 1:02d}", name=name, aliases=note["aliases"], role=note["role"],
            age=age, gender="", appearance="", appearance_traits=[], personality=note["personality"],
            speech_habits=[], ability_caps="", identity=note["identity"], key_items=note["key_items"],
            relationships_text="", negative="", visual_notes="", notes=note["notes"], model_sheets=[],
        ))

    if foreshadowing_md:
        b["foreshadowing"] = _parse_foreshadowing_table(foreshadowing_md)
        b["sources"].append("foreshadowing.md")
    if outline_md:
        b["sources"].append("outline.md")
        for ln in outline_md.splitlines():
            mm = re.match(r"^\s*-\s*\*\*(第[^*]+卷[^*]*)\*\*\s*[—–-]+\s*(.+)$", ln)
            if mm:
                label = mm.group(1)
                rng = re.search(r"第\s*([0-9]+)\s*[–\-~]\s*([0-9]+)\s*章", label)
                b["timeline"].append(make_entry(
                    f"TL{len(b['timeline']) + 1:02d}",
                    date=(f"第 {rng.group(1)}–{rng.group(2)} 章" if rng else ""),
                    event=_strip_md(label) + "：" + _strip_md(mm.group(2)),
                    chapter=int(rng.group(1)) if rng else None,
                    kind="volume_arc",
                ))
    if ending_md:
        b["sources"].append("ending.md")
        b["ending_summary"] = "\n".join(l for l in ending_md.splitlines() if l.strip() and not l.startswith("#"))[:3000]
    if state_md:
        b["sources"].append("state.md")
    _derive_items_and_places(b)
    return b


_ITEM_SUFFIX = "砂鍋|銅勺|驗骨針|條例|齒輪|策劃本|筆記本|菜單|手錶|髮環|石棺|青竹杖|短弓|長戟|鳶盾|戰錘|靈石|手套"


def _derive_items_and_places(b: Dict[str, Any]) -> None:
    """Pull key items out of character key_items / foreshadowing text, conservatively."""
    seen = {i.get("name") for i in b["items"]}
    for c in b["characters"]:
        src = c.get("key_items") or ""
        for m in re.finditer(r"[「『]?([^「」，、；;]{1,10}?(?:" + _ITEM_SUFFIX + r"))[」』]?", src):
            nm = m.group(1).strip()
            nm = re.sub(r"^(?:師父老顧留下的|從老七身上獲得的|隨身記錄靈感的|帶髮絲裂紋的|磨得發亮的|藍?布封皮的)", "", nm)
            if nm.startswith("《") and nm.count("《") == 1 and not nm.endswith("》"):
                nm = nm + "》"
            if nm and nm not in seen:
                seen.add(nm)
                b["items"].append(make_entry(f"IT{len(b['items']) + 1:02d}", name=nm, aliases=[], owner=c["name"],
                                             state="", description=src, traits=[], model_sheets=[]))


# ---------------------------------------------------------------- render

def render_bible_md(bible: Dict[str, Any]) -> str:
    w = bible.get("work", {})
    L: List[str] = [f"# 《{w.get('title', '')}》作品設定集", ""]
    L.append("這份設定集由 bible.json 產生，內容以 bible.json 為準。每一筆設定都標出生效章節；設定若在故事中途改變，版本紀錄會寫明從第幾章開始生效。")
    L.append("")
    L.append("## 基本資訊")
    for k, label in (("title", "書名"), ("slug", "代稱"), ("genre", "類型"), ("author", "作者"),
                     ("planned_chapters", "預計篇幅（章）"), ("logline", "一句話簡介"), ("rating", "分級與提醒")):
        if w.get(k) not in (None, ""):
            L.append(f"- {label}：{w.get(k)}")
    L.append("")

    def validity(e: Dict[str, Any]) -> str:
        vf = e.get("valid_from", 0) or 0
        vt = e.get("valid_to")
        if vf == 0 and vt is None:
            base = "全書有效"
        elif vt is None:
            base = f"第 {vf} 章起有效"
        else:
            base = f"第 {vf} 章到第 {vt} 章有效"
        vs = e.get("versions") or []
        if len(vs) > 1:
            base += f"；共有 {len(vs)} 個版本"
        return base

    if bible.get("characters"):
        L.append("## 角色")
        for c in bible["characters"]:
            alias = f"（又稱{'、'.join(c.get('aliases', []))}）" if c.get("aliases") else ""
            L.append(f"### {c.get('name')}{alias}")
            for k, label in (("role", "角色定位"), ("age", "年齡"), ("gender", "性別"), ("identity", "身分"),
                             ("appearance", "外貌"), ("personality", "性格"), ("ability_caps", "能力與上限"),
                             ("key_items", "關鍵物品"), ("relationships_text", "人物關係"),
                             ("negative", "不可出現的畫法"), ("visual_notes", "視覺備註")):
                v = c.get(k)
                if v not in (None, "", []):
                    L.append(f"- {label}：{v}{' 歲' if k == 'age' else ''}")
            if c.get("appearance_traits"):
                L.append("- 固定外貌特徵：" + "；".join(c["appearance_traits"]))
            if c.get("speech_habits"):
                L.append("- 說話習慣：" + "；".join(c["speech_habits"]))
            if c.get("model_sheets"):
                L.append("- 定稿圖：" + "、".join(c["model_sheets"]))
            for n in c.get("notes", []) or []:
                L.append(f"- 補充：{n}")
            L.append(f"- 生效範圍：{validity(c)}")
            L.append("")
    for sec, fields in (
        ("world_rules", (("rule", "內容"), ("details", "細項"))),
        ("power_system", (("description", "說明"),)),
        ("relationships", (("from", "一方"), ("to", "另一方"), ("relation", "關係"))),
        ("timeline", (("date", "時間"), ("event", "事件"))),
        ("geography", (("origin", "起點"), ("destination", "終點"), ("distance", "距離"), ("travel_time", "所需時間"), ("notes", "備註"))),
        ("items", (("owner", "持有人"), ("state", "狀態"), ("description", "描述"), ("traits", "固定特徵"))),
        ("foreshadowing", (("text", "伏筆內容"), ("planted_chapter", "埋設章號"), ("progress_chapters", "階段推進章號"),
                           ("planned_payoff_chapter", "預定回收章號"), ("payoff", "回收方式與效果"))),
    ):
        entries = bible.get(sec) or []
        if not entries:
            continue
        L.append(f"## {SECTION_LABELS[sec]}")
        for e in entries:
            head = e.get("name") or e.get("title") or ""
            L.append(f"### {e.get('id')}" + (f"　{head}" if head else ""))
            for k, label in fields:
                v = e.get(k)
                if v in (None, "", []):
                    continue
                if isinstance(v, list):
                    v = "；".join(str(x) for x in v)
                L.append(f"- {label}：{v}")
            if e.get("model_sheets"):
                L.append("- 定稿圖：" + "、".join(e["model_sheets"]))
            L.append(f"- 生效範圍：{validity(e)}")
            L.append("")
    vis = bible.get("visual") or {}
    if any(vis.get(k) for k in ("palette", "aspect_ratio", "spoiler_boundary", "forbidden")):
        L.append("## 畫風與視覺規範")
        if vis.get("palette"):
            L.append("- 主色調：" + "、".join(vis["palette"]))
        if vis.get("aspect_ratio"):
            L.append(f"- 畫面比例：{vis['aspect_ratio']}")
        if vis.get("spoiler_boundary"):
            L.append(f"- 劇透邊界：{vis['spoiler_boundary']}")
        if vis.get("forbidden"):
            L.append("- 禁畫項：" + "、".join(vis["forbidden"]))
        L.append("")
    if bible.get("model_sheets"):
        L.append("## 角色與道具定稿圖")
        for ms in bible["model_sheets"]:
            exists = "" if ms.get("exists", True) else "（檔案不存在）"
            view = f"，{ms['view']}" if ms.get("view") else ""
            L.append(f"- {ms.get('subject', '')}（{ms.get('kind', '')}{view}）：{ms.get('path')}{exists}")
        L.append("")
    if bible.get("ending_summary"):
        L.append("## 結局設計摘要")
        L.append(bible["ending_summary"])
        L.append("")
    if bible.get("sources"):
        L.append("## 資料來源")
        L.append("- " + "、".join(bible["sources"]))
        L.append("")
    return "\n".join(L)


def template_bible() -> Dict[str, Any]:
    b = new_bible("範例作品", "example-work")
    b["work"].update({"genre": "類型", "planned_chapters": 2400, "logline": "一句話簡介", "rating": "普遍級"})
    b["characters"].append(make_entry(
        "CH01", name="角色姓名", aliases=["別名"], role="主角", age=24, gender="",
        appearance="外貌描述：髮型、臉型、膚色、固定穿著。",
        appearance_traits=["不可寫錯的固定特徵，例如右腕內側的月牙淺疤"],
        personality="性格描述", speech_habits=["口頭禪或說話習慣"],
        ability_caps="目前境界或等級，以及能力上限與代價", identity="身分", key_items="",
        relationships_text="", negative="", visual_notes="", notes=[], model_sheets=[],
    ))
    b["world_rules"].append(make_entry("WR01", title="規則名稱", rule="世界規則或物理限制的完整敘述", category="world", details=[]))
    b["power_system"].append(make_entry("PS01", name="第一境", description="這個境界的能力範圍"))
    b["relationships"].append(make_entry("REL01", **{"from": "角色姓名", "to": "另一角色", "relation": "兩人的關係"}))
    b["timeline"].append(make_entry("TL01", date="故事第一天晚上九點", event="開場事件", chapter=1, kind="story_event"))
    b["geography"].append(make_entry("GEO01", origin="地點甲", destination="地點乙", distance="十里", travel_time="步行約一個時辰", notes=""))
    b["items"].append(make_entry("IT01", name="道具名稱", aliases=[], owner="角色姓名", state="完好",
                                 description="外觀與用途", traits=[], model_sheets=[]))
    b["foreshadowing"].append(make_entry("F01", text="伏筆內容", planted_chapter=1, progress_chapters=[],
                                        planned_payoff_chapter=300, payoff="回收方式與效果", keywords=[]))
    b["model_sheets"].append({"subject": "角色姓名", "kind": "character", "view": "全身正面",
                              "path": "model-sheet/character-front.jpg"})
    return b


TEMPLATE_MD_NOTE = """# 作品設定集範本說明

1. 先填 bible.json，再用 diaolong bible render bible.json --out bible.md 產生人讀版。
2. 角色至少要寫外貌、性格、說話習慣與能力上限；漫畫與動畫另外在 model_sheets 登記每個角色與道具的定稿圖路徑。
3. 設定在故事中途改變時，不要直接覆蓋舊值。請把舊版本的 valid_to 設成改變前的最後一章，並在 versions 新增一筆，寫明從第幾章生效以及改變的原因。
4. 已經寫好的 Markdown 設定集，可以用 diaolong bible convert <作品目錄或 bible.md> --out-dir <輸出目錄> 轉成這個格式。
"""
