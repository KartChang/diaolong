"""雕龍 0.16.0-dev：精簡審稿封包（Review Packet）。

將規則層命中的問題（依信心度排序，僅附 ±1 句最小引文與單行理由）與逐章濃縮帳本
（時間軸、物件清單、明示規則、知識帳本）壓成小體積檔案，讓人工或 LLM 審稿員
不必重讀全書即可複核邏輯與連續性。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .continuity_v15 import build_day_ledger
from .continuity_v16 import (
    build_knowledge_ledger,
    build_object_ledger,
    canonical_content_hash,
    extract_explicit_rules,
    extract_shichen_events,
)

_SEV_RANK = {"error": 3, "warning": 2, "info": 1}
_LOC_RE = re.compile(r"Ch\.(\d+)(?:\s*P\.(\d+))?")
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？])")


def _parse_loc(loc: str) -> Tuple[int, int]:
    m = _LOC_RE.search(loc or "")
    if not m:
        return (0, 0)
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else 0)


def _minimal_span(para: str, anchor: str, max_chars: int = 160) -> str:
    """從段落中擷取包含 anchor 的目標句與前後至多 ±1 句。"""
    para = (para or "").strip()
    if not para:
        return (anchor or "").strip()[:max_chars]
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(para) if s.strip()]
    if not sents:
        return para[:max_chars]
    anchor_clean = (anchor or "").strip()
    hit_idx = 0
    if anchor_clean:
        probe = anchor_clean[:12]
        for i, s in enumerate(sents):
            if probe in s or anchor_clean in s:
                hit_idx = i
                break
    lo = max(0, hit_idx - 1)
    hi = min(len(sents), hit_idx + 2)
    span = "".join(sents[lo:hi])
    if len(span) > max_chars:
        span = span[:max_chars].rstrip() + "…"
    return span


def _one_line_reason(msg: str, max_chars: int = 110) -> str:
    s = re.sub(r"\s+", " ", (msg or "").strip())
    first = s.split("。")[0]
    if len(first) <= max_chars:
        return first + ("。" if "。" in s else "")
    return s[:max_chars].rstrip() + "…"


def build_review_packet(ctx, reported_issues: Sequence[Dict[str, Any]], work_title: str = "") -> Dict[str, Any]:
    """組裝精簡審稿封包（dict），可直接寫出 JSON 與 Markdown。"""
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    ch_map = {c["seq"]: c.get("paragraphs", []) or [] for c in chapters}
    full_text_chars = sum(len(p) for paras in ch_map.values() for p in paras)

    ranked_issues: List[Dict[str, Any]] = []
    for d in reported_issues:
        seq, pi = _parse_loc(d.get("location", ""))
        paras = ch_map.get(seq, [])
        para_text = paras[pi - 1] if (1 <= pi <= len(paras)) else ""
        span = _minimal_span(para_text, d.get("quote_anchor", ""))
        conf = float(d.get("confidence", 0.8))
        sev = d.get("severity", "warning")
        ranked_issues.append({
            "chapter": seq,
            "paragraph": pi,
            "code": d.get("code", ""),
            "severity": sev,
            "confidence": round(conf, 2),
            "reason": _one_line_reason(d.get("message", "")),
            "span": span,
        })
    ranked_issues.sort(
        key=lambda x: (-x["confidence"], -_SEV_RANK.get(x["severity"], 0), x["chapter"], x["paragraph"], x["code"])
    )

    day_ledger = build_day_ledger(chapters)
    shichen_events = extract_shichen_events(chapters)
    shichen_by_ch: Dict[int, List[str]] = {}
    for ev in shichen_events:
        lbls = [a["label"] for a in ev["anchors"]]
        if lbls:
            shichen_by_ch.setdefault(ev["chapter"], []).extend(lbls)

    obj_by_ch = {o["chapter"]: o for o in build_object_ledger(chapters)}
    rules = extract_explicit_rules(chapters)
    know = build_knowledge_ledger(ctx)

    chapter_ledgers: List[Dict[str, Any]] = []
    for c in chapters:
        seq = c["seq"]
        days = sorted({
            v["day"] for (s, _), v in day_ledger.items() if s == seq and v.get("day") is not None
        })
        sc_seq = list(dict.fromkeys(shichen_by_ch.get(seq, [])))[:8]
        obj = obj_by_ch.get(seq, {})
        chapter_ledgers.append({
            "chapter": seq,
            "days": days,
            "shichen": sc_seq,
            "lights": obj.get("lights", []),
            "carried": obj.get("carried", [])[:5],
            "dropped": obj.get("dropped", [])[:4],
        })

    packet: Dict[str, Any] = {
        "work_title": work_title,
        "chapter_count": len(chapters),
        "full_text_chars": full_text_chars,
        "issue_count": len(ranked_issues),
        "issues": ranked_issues,
        "ledgers": {
            "chapters": chapter_ledgers,
            "rules": [{"chapter": r["chapter"], "kind": r["kind"], "text": r["text"][:80]} for r in rules],
            "knowledge": know[:20],
        },
    }
    packet["content_hash"] = canonical_content_hash(packet)
    return packet


def render_review_packet_md(packet: Dict[str, Any]) -> str:
    """渲染為極簡 Markdown 審稿封包（省 token 設計）。"""
    chash = packet.get("content_hash", "")[:16]
    lines: List[str] = [
        f"# 雕龍審稿封包：{packet.get('work_title') or '未命名作品'}",
        f"- 章數：{packet.get('chapter_count', 0)}｜正文：{packet.get('full_text_chars', 0)} 字｜旗標：{packet.get('issue_count', 0)} 筆｜雜湊：`{chash}`",
        "",
        "## 1. 旗標問題（依信心度排序）",
    ]
    issues = packet.get("issues", [])
    if not issues:
        lines.append("- （無規則層旗標）")
    else:
        for i, iss in enumerate(issues, start=1):
            lines.append(
                f"{i}. **[{iss['code']}] Ch.{iss['chapter']} P.{iss['paragraph']}** (conf={iss['confidence']}, {iss['severity']}) — {iss['reason']}"
            )
            if iss.get("span"):
                lines.append(f"   > {iss['span']}")

    lines += ["", "## 2. 逐章濃縮帳本"]
    lines.append("| 章 | 故事日 | 時辰錨點 | 光源 | 攜帶／遺落物件 |")
    lines.append("|---:|---|---|---|---|")
    for ch in (packet.get("ledgers") or {}).get("chapters", []):
        days_s = ",".join(f"D{d}" for d in ch.get("days", [])) or "-"
        sc_s = "→".join(ch.get("shichen", [])) or "-"
        lt_s = "／".join(ch.get("lights", [])) or "-"
        items = ch.get("carried", []) + [f"棄:{x}" for x in ch.get("dropped", [])]
        it_s = "、".join(items[:5]) or "-"
        lines.append(f"| {ch['chapter']} | {days_s} | {sc_s} | {lt_s} | {it_s} |")

    rules = (packet.get("ledgers") or {}).get("rules", [])
    if rules:
        lines += ["", "### 明示規則"]
        for r in rules:
            lines.append(f"- Ch.{r['chapter']} ({r['kind']}): {r['text']}")

    know = (packet.get("ledgers") or {}).get("knowledge", [])
    if know:
        lines += ["", "### 專詞知識帳本"]
        for k in know:
            lines.append(f"- Ch.{k['first_chapter']} P.{k['first_para']}「{k['item']}」({k['source_type']})")

    return "\n".join(lines) + "\n"


def write_review_packet(ctx, reported_issues: Sequence[Dict[str, Any]], out_dir: Path, work_title: str = "") -> Dict[str, Any]:
    """寫出 review_packet.md 與 review_packet.json 並回傳壓縮率統計。"""
    packet = build_review_packet(ctx, reported_issues, work_title=work_title)
    md = render_review_packet_md(packet)
    md_path = out_dir / "review_packet.md"
    json_path = out_dir / "review_packet.json"
    md_path.write_text(md, "utf-8")
    packet["packet_md_chars"] = len(md)
    full_chars = max(1, packet.get("full_text_chars", 0))
    packet["compression_ratio"] = round(len(md) / full_chars, 4)
    json_path.write_text(json.dumps(packet, ensure_ascii=False, indent=2), "utf-8")
    return {
        "md_file": str(md_path),
        "json_file": str(json_path),
        "packet_md_chars": len(md),
        "full_text_chars": packet.get("full_text_chars", 0),
        "compression_ratio": packet["compression_ratio"],
        "issue_count": packet["issue_count"],
    }
