"""雕龍 Animation (動畫／漫劇) Module — 11 deterministic + hybrid checks for short animation specs & storyboards."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .core import AIRequest, Diagnostic, register_rule

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def load_anim_spec(path: Path, novel_chapter_path: Optional[Path] = None) -> Dict[str, Any]:
    data = json.loads(path.read_text("utf-8"))
    if novel_chapter_path and novel_chapter_path.exists():
        if novel_chapter_path.suffix == ".json":
            rec = json.loads(novel_chapter_path.read_text("utf-8"))
            data["_novel_text"] = "\n".join(rec.get("paragraphs", [])) if isinstance(rec, dict) else ""
        else:
            data["_novel_text"] = novel_chapter_path.read_text("utf-8")
    return data


@register_rule("anim", "AN-CHAR", "角色設定檔完整度（外貌／negative／聲音風格）")
def check_an_char(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for ch in spec.get("characters", []):
        name = ch.get("name") or ch.get("id") or "未命名角色"
        if not (ch.get("appearance") or ch.get("外貌")):
            diags.append(Diagnostic(
                code="AN-CHAR", checklist_code="設定檔", severity="error", source="rule", module="anim",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」缺少外貌描述（appearance）",
                suggestion="補齊固定臉型、髮型與服裝特徵",
            ))
        if not ch.get("negative"):
            diags.append(Diagnostic(
                code="AN-CHAR", checklist_code="設定檔", severity="warning", source="rule", module="anim",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」缺少 negative 禁用提示詞",
                suggestion="補上避免影片跨鏡臉型／畫風漂移的 negative 詞",
            ))
        if not ch.get("voice"):
            diags.append(Diagnostic(
                code="AN-CHAR", checklist_code="設定檔", severity="info", source="rule", module="anim",
                location=f"Character:{name}", quote_anchor=name,
                message=f"角色「{name}」缺少配音／說話風格設定（voice）",
                suggestion="補上音色、語速與口頭禪以鎖定 TTS 一致性",
            ))
    return diags


@register_rule("anim", "AN-APP", "鏡頭角色外觀與 negative 禁用詞檢查")
def check_an_app(spec: Dict[str, Any]) -> Tuple[List[Diagnostic], List[AIRequest]]:
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    char_map = {(c.get("id") or c.get("name")): c for c in spec.get("characters", [])}
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        prompt = sh.get("prompt", "")
        for cid in sh.get("characters", []):
            ch = char_map.get(cid)
            if not ch:
                continue
            negs = ch.get("negative", [])
            if isinstance(negs, str):
                negs = [x.strip() for x in re.split(r"[,，、]", negs) if x.strip()]
            for neg in negs:
                if neg and neg.lower() in prompt.lower():
                    diags.append(Diagnostic(
                        code="AN-APP", checklist_code="一致性", severity="error", source="rule", module="anim",
                        location=f"Shot {idx}", quote_anchor=prompt[:30],
                        message=f"鏡頭提示詞包含角色「{ch.get('name', cid)}」之禁用詞「{neg}」",
                        suggestion="移除衝突提示詞",
                    ))
    if spec.get("shots"):
        reqs.append(AIRequest(
            request_id="AI-AN-VISUAL-1", check_code="AI-AN-VISUAL", checklist_code="視覺一致性",
            module="anim", priority="low", location="全集分鏡",
            span=json.dumps(spec.get("shots", [])[:5], ensure_ascii=False)[:600],
            question="依社群共識（#459 特寫一致性、#559 時序一致性）：各鏡頭運鏡、景別切換與情緒節拍是否自然，有無特寫畫風跳變風險？",
        ))
    return diags, reqs


@register_rule("anim", "AN-PAL", "主色調色碼合法性與跨鏡一致")
def check_an_pal(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    pal = spec.get("style", {}).get("palette", [])
    valid_pal = set()
    for code in pal:
        if not HEX_RE.match(str(code)):
            diags.append(Diagnostic(
                code="AN-PAL", checklist_code="色盤", severity="error", source="rule", module="anim",
                location="style.palette", quote_anchor=str(code),
                message=f"無效色碼：「{code}」",
                suggestion="改為合法 #RRGGBB",
            ))
        else:
            valid_pal.add(code.upper())
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        for col in sh.get("palette", []):
            if valid_pal and str(col).upper() not in valid_pal:
                diags.append(Diagnostic(
                    code="AN-PAL", checklist_code="色盤", severity="warning", source="rule", module="anim",
                    location=f"Shot {idx}", quote_anchor=str(col),
                    message=f"鏡頭色碼 {col} 偏離作品主色盤",
                    suggestion="對齊主色盤避免跨鏡色溫跳變",
                ))
    return diags


@register_rule("anim", "AN-ASPECT", "影片畫面比例檢查")
def check_an_aspect(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    expected = spec.get("style", {}).get("aspect", {}).get("video")
    if not expected:
        return diags
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        ar = sh.get("aspect")
        if ar and ar != expected:
            diags.append(Diagnostic(
                code="AN-ASPECT", checklist_code="規格", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"aspect={ar}",
                message=f"鏡頭比例 {ar} 與宣告影片比例 {expected} 不符",
                suggestion=f"統一改為 {expected}",
            ))
    return diags


@register_rule("anim", "AN-SPOILER", "動畫劇透邊界檢查")
def check_an_spoiler(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    cur_ch = int(spec.get("chapter_no", 1))
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        text = " ".join([sh.get("prompt", ""), sh.get("dialogue", ""), sh.get("subtitle", "")])
        for g in spec.get("spoiler_gates", []):
            until = int(g.get("until_chapter", 0))
            hidden = g.get("hidden", "")
            if hidden and cur_ch < until and hidden in text:
                diags.append(Diagnostic(
                    code="AN-SPOILER", checklist_code="劇透邊界", severity="error", source="rule", module="anim",
                    location=f"Shot {idx}", quote_anchor=hidden,
                    message=f"違反 spoiler_gates：第 {cur_ch} 章前不可出現「{hidden}」（解鎖章：第 {until} 章）",
                    suggestion="移除劇透畫面或字幕",
                ))
    return diags


@register_rule("anim", "AN-FORBID", "動畫禁用項檢查")
def check_an_forbid(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        text = " ".join([sh.get("prompt", ""), sh.get("dialogue", ""), sh.get("subtitle", "")])
        for fb in spec.get("forbidden", []):
            if fb and fb.lower() in text.lower():
                diags.append(Diagnostic(
                    code="AN-FORBID", checklist_code="禁用項", severity="error", source="rule", module="anim",
                    location=f"Shot {idx}", quote_anchor=fb,
                    message=f"鏡頭出現禁用項：「{fb}」",
                    suggestion="移除該禁用元素",
                ))
    return diags


@register_rule("anim", "AN-SYNC", "口型與字幕量化判定線（board #459）")
def check_an_sync(spec: Dict[str, Any]) -> List[Diagnostic]:
    """Thresholds from @draws board #459:
    mouth_open_delay <= 0.2s, mouth_close_delay <= 0.3s,
    subtitle_early <= 0.05s, subtitle_tail <= 0.3s.
    """
    diags: List[Diagnostic] = []
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        t = sh.get("timing") or {}
        if not t:
            continue
        if "mouth_open_delay" in t and float(t["mouth_open_delay"]) > 0.2:
            diags.append(Diagnostic(
                code="AN-SYNC", checklist_code="口型字幕線", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"mouth_open_delay={t['mouth_open_delay']}s",
                message=f"口型張嘴延遲 {t['mouth_open_delay']}s 超標（判定線 ≤ 0.2s，參見 board #459）",
                suggestion="調整口型對齊音訊波形起音點",
            ))
        if "mouth_close_delay" in t and float(t["mouth_close_delay"]) > 0.3:
            diags.append(Diagnostic(
                code="AN-SYNC", checklist_code="口型字幕線", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"mouth_close_delay={t['mouth_close_delay']}s",
                message=f"句尾收口延遲 {t['mouth_close_delay']}s 超標（判定線 ≤ 0.3s）",
                suggestion="修正句尾閉嘴時間戳",
            ))
        if "subtitle_early" in t and float(t["subtitle_early"]) > 0.05:
            diags.append(Diagnostic(
                code="AN-SYNC", checklist_code="口型字幕線", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"subtitle_early={t['subtitle_early']}s",
                message=f"字幕搶拍提前 {t['subtitle_early']}s 超標（判定線 ≤ 0.05s）",
                suggestion="延後字幕進場時間以對齊人聲起音",
            ))
        if "pause_mouth_closed" in t and t["pause_mouth_closed"] is False:
            diags.append(Diagnostic(
                code="AN-SYNC", checklist_code="口型字幕線", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor="pause_mouth_closed=false",
                message="台詞停頓處未閉嘴（參見 board #459：停頓處必須閉嘴，不能整句嘴不動或長開）",
                suggestion="在音訊停頓區段插入閉嘴關鍵幀",
            ))
        if "subtitle_tail" in t and float(t["subtitle_tail"]) > 0.3:
            diags.append(Diagnostic(
                code="AN-SYNC", checklist_code="口型字幕線", severity="error", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"subtitle_tail={t['subtitle_tail']}s",
                message=f"字幕拖尾 {t['subtitle_tail']}s 超標（判定線 ≤ 0.3s）",
                suggestion="提早清除句尾字幕",
            ))
    return diags


@register_rule("anim", "AN-PACE", "畫面靜止時間與動作空檔量化線（board #459）")
def check_an_pace(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    for idx, sh in enumerate(spec.get("shots", []), start=1):
        if "static_sec" in sh and float(sh["static_sec"]) > 3.0:
            diags.append(Diagnostic(
                code="AN-PACE", checklist_code="節奏", severity="warning", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"static_sec={sh['static_sec']}s",
                message=f"靜止畫面 {sh['static_sec']}s 超標（判定線 ≤ 3.0s，參見 board #459）",
                suggestion="加入微運鏡（推／拉／搖）或切鏡",
            ))
        if "action_gap_sec" in sh and float(sh["action_gap_sec"]) > 2.0:
            diags.append(Diagnostic(
                code="AN-PACE", checklist_code="節奏", severity="warning", source="rule", module="anim",
                location=f"Shot {idx}", quote_anchor=f"action_gap_sec={sh['action_gap_sec']}s",
                message=f"動作空檔 {sh['action_gap_sec']}s 超標（判定線 ≤ 2.0s）",
                suggestion="縮短空檔或補入角色微表情／環境動態",
            ))
    return diags


@register_rule("anim", "AN-BRIDGE", "分段接縫橋接幀四欄對齊（board #549）")
def check_an_bridge(spec: Dict[str, Any]) -> List[Diagnostic]:
    """Four locked bridge-frame fields from @draws #549:
    orientation (角色朝向), prop_pos (道具位置), light_dir (光源方向), shot_size (鏡頭景別).
    """
    diags: List[Diagnostic] = []
    req_fields = [("orientation", "角色朝向"), ("prop_pos", "道具位置"), ("light_dir", "光源方向"), ("shot_size", "鏡頭景別")]
    shots = spec.get("shots", [])
    for i in range(len(shots) - 1):
        s1, s2 = shots[i], shots[i + 1]
        if s1.get("segment") and s2.get("segment") and s1["segment"] != s2["segment"] and not s2.get("scene_break"):
            b1 = s1.get("bridge_end") or {}
            b2 = s2.get("bridge_start") or {}
            for k, label in req_fields:
                if k not in b1 or k not in b2:
                    diags.append(Diagnostic(
                        code="AN-BRIDGE", checklist_code="橋接幀", severity="warning", source="rule", module="anim",
                        location=f"Shot {i+1}→{i+2}", quote_anchor=f"缺 {label}({k})",
                        message=f"跨分段接縫缺少橋接幀規格「{label}」（參見 board #549）",
                        suggestion="補齊段尾 bridge_end 與次段首 bridge_start 四欄規格",
                    ))
                elif b1[k] != b2[k]:
                    diags.append(Diagnostic(
                        code="AN-BRIDGE", checklist_code="橋接幀", severity="error", source="rule", module="anim",
                        location=f"Shot {i+1}→{i+2}", quote_anchor=f"{label}: {b1[k]} → {b2[k]}",
                        message=f"跨分段橋接幀「{label}」漂移：段尾「{b1[k]}」≠ 次段首「{b2[k]}」",
                        suggestion="先修正提示詞對齊橋接幀，切勿硬拼",
                    ))
    return diags


@register_rule("anim", "AN-CONT", "相鄰鏡頭連戲檢查（地點／時間／服裝／光源）")
def check_an_cont(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    shots = spec.get("shots", [])
    for i in range(len(shots) - 1):
        s1, s2 = shots[i], shots[i + 1]
        if s2.get("scene_break"):
            continue
        for k, label in [("location", "地點"), ("time", "時間"), ("costume", "服裝"), ("light_dir", "光源方向")]:
            v1, v2 = s1.get(k), s2.get(k)
            if v1 and v2 and v1 != v2:
                diags.append(Diagnostic(
                    code="AN-CONT", checklist_code="連戲", severity="warning", source="rule", module="anim",
                    location=f"Shot {i+1}→{i+2}", quote_anchor=f"{label}: {v1} → {v2}",
                    message=f"同場景未換場，但{label}從「{v1}」變為「{v2}」",
                    suggestion="標記 scene_break 或修正連戲欄位",
                ))
    return diags


@register_rule("anim", "AN-FIDELITY", "動畫腳本與原著小說章節忠實度比對")
def check_an_fidelity(spec: Dict[str, Any]) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    novel_text = spec.get("_novel_text", "")
    if not novel_text:
        return diags
    shots_text = " ".join(
        sh.get("prompt", "") + " " + sh.get("dialogue", "") + " " + sh.get("subtitle", "")
        for sh in spec.get("shots", [])
    )
    for c in spec.get("characters", []):
        nm = c.get("name")
        if nm and nm in shots_text and nm not in novel_text:
            diags.append(Diagnostic(
                code="AN-FIDELITY", checklist_code="原著忠實度", severity="warning", source="rule", module="anim",
                location="全集比對", quote_anchor=nm,
                message=f"動畫分鏡出現角色「{nm}」，但對應原著章節正文未見該角色",
                suggestion="確認改編原創加戲或章節對應是否正確",
            ))
    return diags

@register_rule("anim", "AN-FIXED-TRAIT", "動畫分鏡跨鏡固定屬性衝突檢查（材質／左右／數量上限，支援狀態變更事件取消）")
def check_an_fixed_trait(spec: Dict[str, Any]) -> Tuple[List[Diagnostic], List[AIRequest]]:
    """V14: Reuse StoryLedger fixed-attribute extraction + state-change cancellation across animation shots."""
    diags: List[Diagnostic] = []
    reqs: List[AIRequest] = []
    shots = spec.get("shots") or []
    if len(shots) < 2:
        return diags, reqs
    try:
        from modules_draft.ledger.extractor import extract_chapter
        from modules_draft.ledger.schema import StoryLedger
        from .novel import _has_state_change_between
    except Exception:
        return diags, reqs

    led = StoryLedger(work_id=str(spec.get("work_id") or spec.get("title") or "anim"))
    for idx, sh in enumerate(shots, start=1):
        parts = [
            str(sh.get("prompt") or ""),
            str(sh.get("scene") or ""),
            str(sh.get("dialogue") or ""),
            str(sh.get("subtitle") or ""),
            str(sh.get("action") or ""),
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
                f"動畫分鏡固定屬性跨鏡衝突［{canon}｜{ttype}］：\n"
                f"Shot {p_idx}（值：{prev.get('value')}）：「{str(prev.get('quote', ''))[:140]}」\n"
                f"Shot {c_idx}（值：{cur.get('value')}）：「{str(cur.get('quote', ''))[:140]}」"
            )
            reqs.append(AIRequest(
                request_id=f"AN-FIXED-TRAIT-S{p_idx}-S{c_idx}-{canon}",
                check_code="AN-FIXED-TRAIT",
                checklist_code="分鏡一致性",
                module="anim",
                priority="high",
                location=f"Shot {c_idx}",
                span=span,
                question=f"實體「{canon}」的固定屬性（{ttype}）在 Shot {p_idx} 為「{prev.get('value')}」，在 Shot {c_idx} 為「{cur.get('value')}」。請核對是否為同一物件／特徵且構成跨鏡矛盾。",
                tool_context={"entity": canon, "trait_type": ttype, "prev_shot": p_idx, "cur_shot": c_idx},
                allowed_tools=[],
            ))
    return diags, reqs
