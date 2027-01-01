"""Round 5 §3.1: Pass 1 selects sentence ids and relation codes from a visible whitelist.

The model never writes quotes. The program checks every id against the whitelist that was
shown in that request and back-fills the verbatim sentence from the same manuscript version.
Ids outside the whitelist are dropped and counted; nothing is fuzzy-matched.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from .r5_sentences import split_sentences

RELATIONS = [
    "inscription_name",
    "information_source",
    "naming_order",
    "visual_access",
    "coverage_contact",
    "concealment_scale",
    "ability_rule",
    "other",
]

PASS1_ID_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "current_sid": {"type": "string"},
                    "prior_sid": {"type": "string"},
                    "relation": {"type": "string", "enum": RELATIONS},
                },
                "required": ["current_sid", "prior_sid", "relation"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["issues"],
    "additionalProperties": False,
}

PASS1_ID_SYSTEM = (
    "你是小說連續性初篩員。下面列出帶編號的句子。請找出本章中疑似與較早句子矛盾的句子，"
    "每筆只輸出三個欄位：current_sid（本章疑點句的編號）、prior_sid（較早依據句的編號）、"
    "relation（關係碼：inscription_name 名稱或碑文、information_source 知情來源、naming_order 命名順序、"
    "visual_access 視線與照明、coverage_contact 包覆與接觸、concealment_scale 遮蔽尺度、ability_rule 能力限制、other 其他）。"
    "編號只能從清單中挑選，不要抄寫句子，不要輸出其他文字。最多列 3 筆；沒有疑點就回 {\"issues\": []}。"
)


def chapter_sentences(chapters: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from .r5_sentences import split_chapters
    return split_chapters(chapters)


def build_request(sentences: List[Dict[str, Any]], chapter: int, mode: str,
                 upto_sid: Optional[str] = None, prior_limit: int = 160) -> Tuple[str, Dict[str, Dict[str, Any]]]:
    """Return the user prompt and the whitelist {sid: sentence}.

    manuscript: every sentence of chapters <= chapter is visible.
    writing: only sentences up to upto_sid (inclusive) are visible, so later sentences,
    including the next sentence of the same paragraph, cannot influence the nomination.
    """
    pos = {s["sid"]: i for i, s in enumerate(sentences)}
    if mode == "writing":
        if upto_sid is None:
            idx = max(i for i, s in enumerate(sentences) if s["chapter"] == chapter)
        else:
            idx = pos[upto_sid]
        visible = sentences[: idx + 1]
    else:
        visible = [s for s in sentences if s["chapter"] <= chapter]
    cur = [s for s in visible if s["chapter"] == chapter]
    prior = [s for s in visible if s["chapter"] < chapter][-prior_limit:]
    lines = ["【較早句子】"] + [f"{s['sid']} {s['text']}" for s in prior]
    lines += ["", f"【本章句子（第 {chapter} 章）】"] + [f"{s['sid']} {s['text']}" for s in cur]
    lines += ["", "請只輸出 JSON。"]
    whitelist = {s["sid"]: s for s in prior + cur}
    return "\n".join(lines), whitelist


def resolve(issues: List[Dict[str, Any]], whitelist: Dict[str, Dict[str, Any]], chapter: int,
             mode: str, upto_sid: Optional[str] = None, order: Optional[Dict[str, int]] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Validate ids and back-fill verbatim text. Returns (kept, counts)."""
    counts = {"raw": 0, "kept": 0, "dropped_not_whitelisted": 0, "dropped_current_not_in_chapter": 0,
              "dropped_prior_not_earlier": 0, "dropped_self": 0, "dropped_after_upto": 0}
    kept = []
    for iss in issues or []:
        counts["raw"] += 1
        cs, ps = (iss.get("current_sid") or "").strip(), (iss.get("prior_sid") or "").strip()
        if cs not in whitelist or ps not in whitelist:
            counts["dropped_not_whitelisted"] += 1
            continue
        if whitelist[cs]["chapter"] != chapter:
            counts["dropped_current_not_in_chapter"] += 1
            continue
        if cs == ps:
            counts["dropped_self"] += 1
            continue
        if order is not None and order[ps] >= order[cs]:
            counts["dropped_prior_not_earlier"] += 1
            continue
        if mode == "writing" and upto_sid is not None and order is not None and order[cs] > order[upto_sid]:
            counts["dropped_after_upto"] += 1
            continue
        counts["kept"] += 1
        kept.append({
            "current_sid": cs, "prior_sid": ps, "relation": iss.get("relation") or "other",
            "current_quote": whitelist[cs]["text"], "prior_quote": whitelist[ps]["text"],
            "verbatim": True,
        })
    return kept, counts
