"""雕龍 Comic (條漫) Module — 10 deterministic + hybrid checks for webtoon specs & scripts."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .core import AIRequest, Diagnostic, register_rule

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def load_comic_spec(path: Path, novel_chapter_path: Optional[Path] = None) -> Dict[str, Any]:
    data = json.loads(path.read_text("utf-8"))
    if novel_chapter_path and novel_chapter_path.exists():
        if novel_chapter_path.suffix == ".json":
            rec = json.loads(novel_chapter_path.read_text("utf-8"))
            data["_novel_text"] = "\n".join(rec.get("paragraphs", [])) if isinstance(rec, dict) else ""
        else:
            data["_novel_text"] = novel_chapter_path.read_text("utf-8")
    return data


@register_rule("comic", "CM-CHAR", "角色設定檔完整度（外貌／negative／關係／服裝）")
def check_cm_char(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    chars = spec.get("characters", [])
    if not chars:
        diags.append(Diagnostic(
            code="CM-CHAR", checklist_code="設定檔", severity="error", source="rule", module="comic",
            location="characters", quote_anchor="characters: []",
            message="作品設定檔缺少角色清冊（characters）",
            suggestion="依主站設定檔規格補上主要角色之外貌、negative、relationships 與 outfits",
        ))
        return diags
    for ch in chars:
        name = ch.get("name") or ch.get("id") or "未命名角色"
        if not (ch.get("appearance") or ch.get("外貌")):
            diags.append(Diagnostic(
                code="CM-CHAR", checklist_code="設定檔", severity="error", source="rule", module="comic",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」缺少外貌描述（appearance／外貌）",
                suggestion="補齊固定臉型、髮型、體型與不可畫錯的標誌",
            ))
        if not ch.get("negative"):
            diags.append(Diagnostic(
                code="CM-CHAR", checklist_code="設定檔", severity="warning", source="rule", module="comic",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」缺少禁用外貌提示詞（negative）",
                suggestion="補上避免 AI 生圖漂移的 negative 詞（如錯誤髮色、多餘飾品）",
            ))
        if "relationships" not in ch:
            diags.append(Diagnostic(
                code="CM-CHAR", checklist_code="設定檔", severity="info", source="rule", module="comic",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」未填寫人物關係（relationships）",
                suggestion="補上與主角／其他角色關係，協助分鏡肢體語言與站位",
            ))
        outfits = ch.get("outfits", [])
        if not outfits or any("from_chapter" not in o for o in outfits):
            diags.append(Diagnostic(
                code="CM-CHAR", checklist_code="設定檔", severity="warning", source="rule", module="comic",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」服裝表（outfits）缺漏或未綁定 from_chapter",
                suggestion="每套服裝標註 from_chapter，方便跨章換裝追溯",
            ))
    return diags


@register_rule("comic", "CM-APP", "分鏡格角色外觀一致性與 negative 禁用詞檢查")
def check_cm_app(spec: Dict[str, Any]) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    char_map = {(c.get("id") or c.get("name")): c for c in spec.get("characters", [])}
    name_map = {c.get("name"): c for c in spec.get("characters", []) if c.get("name")}
    for idx, p in enumerate(spec.get("panels", []), start=1):
        prompt = (p.get("prompt", "") + " " + p.get("visual", "")).strip()
        present = p.get("characters", [])
        for cid in present:
            ch = char_map.get(cid) or name_map.get(cid)
            if not ch:
                diags.append(Diagnostic(
                    code="CM-APP", checklist_code="一致性", severity="warning", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor=cid,
                    message=f"分鏡格引用了未在設定檔登記的角色「{cid}」",
                    suggestion="將該角色加入 characters 設定檔",
                ))
                continue
            negs = ch.get("negative", [])
            if isinstance(negs, str):
                negs = [x.strip() for x in re.split(r"[,，、]", negs) if x.strip()]
            for neg in negs:
                if neg and neg.lower() in prompt.lower():
                    diags.append(Diagnostic(
                        code="CM-APP", checklist_code="一致性", severity="error", source="rule", module="comic",
                        location=f"Panel {idx}", quote_anchor=prompt[:30],
                        message=f"分鏡提示詞出現角色「{ch.get('name', cid)}」的禁用外貌詞「{neg}」",
                        suggestion="從本格提示詞移除該 negative 詞彙",
                    ))
    if len(spec.get("panels", [])) >= 3:
        reqs.append(AIRequest(
            request_id="AI-CM-DRIFT-1", check_code="AI-CM-DRIFT", checklist_code="條漫美學",
            module="comic", priority="low", location="全話分鏡",
            span=json.dumps(spec.get("panels", [])[:6], ensure_ascii=False)[:600],
            question="依社群共識（#159 無旁白可讀性、#523 刪格檢驗、#426 角色重畫漂移）：是否有格子刪掉完全無感（只替對白打工），或無旁白時看不懂情緒轉折？",
        ))
    return diags, reqs


@register_rule("comic", "CM-PAL", "主色調色碼格式與色盤一致性")
def check_cm_pal(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    pal = spec.get("style", {}).get("palette", [])
    valid_pal = set()
    if not pal:
        diags.append(Diagnostic(
            code="CM-PAL", checklist_code="色盤", severity="warning", source="rule", module="comic",
            location="style.palette", quote_anchor="palette: []",
            message="未設定作品主色調色碼（style.palette）",
            suggestion="至少提供 2–5 組 #RRGGBB 主色碼以鎖定畫風色調",
        ))
    for code in pal:
        if not isinstance(code, str) or not HEX_RE.match(code):
            diags.append(Diagnostic(
                code="CM-PAL", checklist_code="色盤", severity="error", source="rule", module="comic",
                location="style.palette", quote_anchor=str(code),
                message=f"無效色碼格式：「{code}」（須為 #RRGGBB）",
                suggestion="修正為六位十六進位色碼，例如 #1A2B3C",
            ))
        else:
            valid_pal.add(code.upper())
    for idx, p in enumerate(spec.get("panels", []), start=1):
        for col in p.get("palette", []):
            if not HEX_RE.match(str(col)):
                diags.append(Diagnostic(
                    code="CM-PAL", checklist_code="色盤", severity="error", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor=str(col),
                    message=f"分鏡格色碼格式無效：「{col}」",
                    suggestion="改為合法 #RRGGBB 格式",
                ))
            elif valid_pal and col.upper() not in valid_pal:
                diags.append(Diagnostic(
                    code="CM-PAL", checklist_code="色盤", severity="warning", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor=str(col),
                    message=f"分鏡格色碼 {col} 未列於作品主色盤（{', '.join(sorted(valid_pal))}）",
                    suggestion="對齊主色盤，或於風格表補登記場景特例色",
                ))
    return diags


@register_rule("comic", "CM-ASPECT", "畫面比例一致性檢查")
def check_cm_aspect(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    expected = spec.get("style", {}).get("aspect", {}).get("comic_panel")
    if not expected:
        diags.append(Diagnostic(
            code="CM-ASPECT", checklist_code="規格", severity="warning", source="rule", module="comic",
            location="style.aspect.comic_panel", quote_anchor="aspect: missing",
            message="未宣告條漫分鏡畫面比例（style.aspect.comic_panel）",
            suggestion="設定統一比例，如 9:16 或 4:5",
        ))
        return diags
    for idx, p in enumerate(spec.get("panels", []), start=1):
        ar = p.get("aspect")
        if ar and ar != expected:
            diags.append(Diagnostic(
                code="CM-ASPECT", checklist_code="規格", severity="error", source="rule", module="comic",
                location=f"Panel {idx}", quote_anchor=f"aspect={ar}",
                message=f"分鏡格比例 {ar} 與作品宣告比例 {expected} 不符",
                suggestion=f"統一改為 {expected}",
            ))
    return diags


@register_rule("comic", "CM-SPOILER", "劇透邊界（spoiler_gates）違規檢查")
def check_cm_spoiler(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    cur_ch = int(spec.get("chapter_no", 1))
    gates = spec.get("spoiler_gates", [])
    for idx, p in enumerate(spec.get("panels", []), start=1):
        text = " ".join([
            p.get("prompt", ""), p.get("visual", ""), p.get("narration", ""),
            " ".join(d.get("text", "") if isinstance(d, dict) else str(d) for d in p.get("dialogues", [])),
        ])
        for g in gates:
            until = int(g.get("until_chapter", 0))
            hidden = g.get("hidden", "")
            if hidden and cur_ch < until and hidden in text:
                diags.append(Diagnostic(
                    code="CM-SPOILER", checklist_code="劇透邊界", severity="error", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor=hidden,
                    message=f"違反 spoiler_gates：本話對應第 {cur_ch} 章，但第 {until} 章前禁止畫出／揭露「{hidden}」",
                    suggestion="移除該劇透元素或將本話章節進度推進至解鎖章之後",
                ))
    return diags


@register_rule("comic", "CM-FORBID", "禁用元素（forbidden）檢查")
def check_cm_forbid(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    forbids = spec.get("forbidden", [])
    for idx, p in enumerate(spec.get("panels", []), start=1):
        text = " ".join([p.get("prompt", ""), p.get("visual", ""), p.get("narration", "")])
        for fb in forbids:
            if fb and fb.lower() in text.lower():
                diags.append(Diagnostic(
                    code="CM-FORBID", checklist_code="禁用項", severity="error", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor=fb,
                    message=f"分鏡格出現作品禁用元素：「{fb}」",
                    suggestion="依設定檔 forbidden 清單移除該元素",
                ))
    return diags


@register_rule("comic", "CM-PACE", "條漫格數與鉤子節奏檢查")
def check_cm_pace(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    panels = spec.get("panels", [])
    n = len(panels)
    if n < 6:
        diags.append(Diagnostic(
            code="CM-PACE", checklist_code="節奏", severity="warning", source="rule", module="comic",
            location="全話", quote_anchor=f"總格數 {n}",
            message=f"單話格數偏少（{n} 格），建議條漫每話 10–25 格（參見 board #59）",
            suggestion="補齊情緒過渡或動作落點格",
        ))
    elif n > 35:
        diags.append(Diagnostic(
            code="CM-PACE", checklist_code="節奏", severity="info", source="rule", module="comic",
            location="全話", quote_anchor=f"總格數 {n}",
            message=f"單話格數偏多（{n} 格），手機直滑可能過長疲勞",
            suggestion="考慮拆分為上下話",
        ))
    # Consecutive hooks check (#483)
    hook_run = 0
    for idx, p in enumerate(panels, start=1):
        if p.get("is_hook"):
            hook_run += 1
            if hook_run >= 3:
                diags.append(Diagnostic(
                    code="CM-PACE", checklist_code="節奏", severity="info", source="rule", module="comic",
                    location=f"Panel {idx}", quote_anchor="連續 3+ 格大鉤子",
                    message="連續 3 格以上皆標記大鉤子，易造成讀者滑動疲勞（參見 board #483：建議每 3–5 格留一大鉤子）",
                    suggestion="拉開鉤子間距，留出情緒呼吸空間",
                ))
        else:
            hook_run = 0
    return diags


@register_rule("comic", "CM-BALLOON", "對話氣泡字數與單格氣泡數上限")
def check_cm_balloon(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    max_chars = int(spec.get("max_balloon_chars", 28))
    for idx, p in enumerate(spec.get("panels", []), start=1):
        dlgs = p.get("dialogues", [])
        if len(dlgs) > 2:
            diags.append(Diagnostic(
                code="CM-BALLOON", checklist_code="可讀性", severity="warning", source="rule", module="comic",
                location=f"Panel {idx}", quote_anchor=f"{len(dlgs)} 顆氣泡",
                message=f"單格對話氣泡過多（{len(dlgs)} 顆 > 2 顆），手機直滑畫面易擁擠",
                suggestion="將多輪對白拆到相鄰分鏡格",
            ))
        for di, d in enumerate(dlgs, start=1):
            txt = d.get("text", "") if isinstance(d, dict) else str(d)
            if len(txt) > max_chars:
                diags.append(Diagnostic(
                    code="CM-BALLOON", checklist_code="可讀性", severity="warning", source="rule", module="comic",
                    location=f"Panel {idx} Balloon {di}", quote_anchor=txt[:22] + "…",
                    message=f"對話氣泡過長（{len(txt)} 字 > 上限 {max_chars} 字）",
                    suggestion="精簡口語或拆為兩顆氣泡／兩格",
                ))
    return diags


@register_rule("comic", "CM-CONT", "相鄰分鏡格連戲檢查（地點／時間／服裝）")
def check_cm_cont(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    panels = spec.get("panels", [])
    for i in range(len(panels) - 1):
        p1, p2 = panels[i], panels[i + 1]
        if p2.get("scene_break"):
            continue
        for field_name, label in [("location", "地點"), ("time", "時間"), ("costume", "服裝")]:
            v1, v2 = p1.get(field_name), p2.get(field_name)
            if v1 and v2 and v1 != v2:
                diags.append(Diagnostic(
                    code="CM-CONT", checklist_code="連戲", severity="warning", source="rule", module="comic",
                    location=f"Panel {i+1}→{i+2}", quote_anchor=f"{label}: {v1} → {v2}",
                    message=f"同場景未標示換場（scene_break），但{label}從「{v1}」突變為「{v2}」",
                    suggestion="補標 scene_break: true 或修正連戲設定",
                ))
    return diags


@register_rule("comic", "CM-FIDELITY", "條漫腳本與原著小說章節忠實度比對")
def check_cm_fidelity(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    novel_text = spec.get("_novel_text", "")
    if not novel_text:
        return diags
    char_names = [c.get("name") for c in spec.get("characters", []) if c.get("name")]
    panels_text = " ".join(
        p.get("prompt", "") + " " + p.get("narration", "") + " " + " ".join(
            d.get("text", "") if isinstance(d, dict) else str(d) for d in p.get("dialogues", [])
        )
        for p in spec.get("panels", [])
    )
    for nm in char_names:
        if nm in panels_text and nm not in novel_text:
            diags.append(Diagnostic(
                code="CM-FIDELITY", checklist_code="原著忠實度", severity="warning", source="rule", module="comic",
                location="全話比對", quote_anchor=nm,
                message=f"條漫腳本出現角色「{nm}」，但對應原著小說章節正文未提及該角色",
                suggestion="確認是否為改編原創加戲，或對應錯原著章節",
            ))
    return diags

@register_rule("comic", "CM-FIXED-TRAIT", "條漫跨格固定屬性衝突檢查（材質／左右／數量上限，支援狀態變更事件取消）")
def check_cm_fixed_trait(spec: Dict[str, Any]) -> Tuple[List[Diagnostic], List[AIRequest]]:
    """V14: Reuse StoryLedger fixed-attribute extraction + state-change cancellation across comic panels."""
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    panels = spec.get("panels") or []
    if len(panels) < 2:
        return diags, reqs
    try:
        from modules_draft.ledger.extractor import extract_chapter
        from modules_draft.ledger.schema import StoryLedger
        from .novel import _has_state_change_between
    except Exception:
        return diags, reqs

    led = StoryLedger(work_id=str(spec.get("work_id") or spec.get("title") or "comic"))
    for idx, pnl in enumerate(panels, start=1):
        parts = [
            str(pnl.get("prompt") or ""),
            str(pnl.get("scene") or ""),
            str(pnl.get("dialogue") or ""),
            str(pnl.get("caption") or ""),
            str(pnl.get("narration") or ""),
        ]
        paras = [t.strip() for t in parts if t.strip()]
        if paras:
            extract_chapter(led, {"seq": idx, "paragraphs": paras})

    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for ft in led.fixed_traits:
        k = (str(ft.get("canonical") or ""), str(ft.get("trait_type") or ""))
        if k[0] and k[1] and ft.get("value"):
            grouped.setdefault(k, []).append(ft)

    for (canon, ttype) in sorted(grouped.keys()):
        items = sorted(grouped[(canon, ttype)], key=lambda x: (int(x.get("chapter", 0)), int(x.get("paragraph", 0))))
        if len(items) < 2:
            continue
        prev = items[0]
        for cur in items[1:]:
            p_idx = int(prev.get("chapter", 0))
            c_idx = int(cur.get("chapter", 0))
            if c_idx <= p_idx or str(cur.get("value")) == str(prev.get("value")):
                continue
            if _has_state_change_between(led.state_changes, canon, p_idx, c_idx, int(cur.get("paragraph", 1))):
                prev = cur
                continue
            span = (
                f"條漫固定屬性跨格衝突［{canon}｜{ttype}］：\n"
                f"Panel {p_idx}（值：{prev.get('value')}）：「{str(prev.get('quote', ''))[:140]}」\n"
                f"Panel {c_idx}（值：{cur.get('value')}）：「{str(cur.get('quote', ''))[:140]}」"
            )
            reqs.append(AIRequest(
                request_id=f"CM-FIXED-TRAIT-P{p_idx}-P{c_idx}-{canon}",
                check_code="CM-FIXED-TRAIT",
                checklist_code="畫面一致性",
                module="comic",
                priority="high",
                location=f"Panel {c_idx}",
                span=span,
                question=f"實體「{canon}」的固定屬性（{ttype}）在 Panel {p_idx} 為「{prev.get('value')}」，在 Panel {c_idx} 為「{cur.get('value')}」。請核對是否為同一物件／特徵且構成跨格矛盾。",
                tool_context={"entity": canon, "trait_type": ttype, "prev_panel": p_idx, "cur_panel": c_idx},
                allowed_tools=[],
            ))
    return diags, reqs
