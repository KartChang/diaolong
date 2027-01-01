"""AI Judge interface, JSONL I/O, and code-side quote verification / merge for the Ledger module."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

JudgeFn = Callable[[Dict[str, Any]], Dict[str, Any]]


def export_ai_requests(requests: Sequence[Dict[str, Any]], path: Path | str) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False) for r in requests]
    p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return p


def load_ai_responses(path: Path | str) -> Dict[str, Dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        key = obj.get("request_id") or obj.get("content_hash")
        if key:
            out[key] = obj
    return out


def verify_quote_in_chapters(
    chapters: Sequence[Dict[str, Any]],
    location: str,
    quote_anchor: str,
) -> Tuple[bool, str]:
    """Verify that an AI-confirmed diagnostic quote actually exists in the cited chapter."""
    m = re.search(r"Ch\.(\d+)", location or "")
    if not m:
        return True, "no_chapter_ref"
    seq = int(m.group(1))
    ch = next((c for c in chapters if int(c.get("seq", c.get("display_position", 0))) == seq), None)
    if ch is None:
        return False, f"chapter Ch.{seq} not found"
    qa = (quote_anchor or "").strip()
    if not qa or len(qa) < 3:
        return True, "empty_anchor_ok"
    joined = "\n".join(ch.get("paragraphs") or [])
    # Normalize whitespace/ellipsis for robust verification
    clean_qa = qa.rstrip("…").strip()
    if clean_qa in joined:
        return True, "exact_match"
    # Fallback: check 10-char substring
    if len(clean_qa) >= 10 and clean_qa[:10] in joined:
        return True, "prefix_match"
    return False, f"quote_anchor not found in Ch.{seq}"


def verify_and_merge(
    requests: Sequence[Dict[str, Any]],
    responses: Dict[str, Dict[str, Any]],
    chapters: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Verify AI judge decisions against source chapters and merge confirmed diagnostics."""
    verified_diags: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    unanswered: List[str] = []

    for req in requests:
        rid = req["request_id"]
        chash = req.get("content_hash", "")
        resp = responses.get(rid) or responses.get(chash)
        if resp is None:
            unanswered.append(rid)
            continue
        is_issue = bool(resp.get("is_issue", resp.get("verdict", False)))
        if not is_issue:
            continue
        loc = resp.get("location") or req["location"]
        anchor = resp.get("quote_anchor") or req.get("quote_anchor") or ""
        ok, reason = verify_quote_in_chapters(chapters, loc, anchor)
        if not ok:
            rejected.append({"request_id": rid, "location": loc, "reason": reason})
            continue
        verified_diags.append({
            "code": req["check_code"],
            "checklist_code": req["checklist_code"],
            "severity": resp.get("severity") or ("error" if req["priority"] == "high" else "warning"),
            "source": "ai",
            "module": "novel",
            "location": loc,
            "quote_anchor": anchor[:40],
            "message": resp.get("message") or f"[{req['check_code']}] 跨章設定／連貫性衝突",
            "suggestion": resp.get("suggestion") or "",
            "confidence": float(resp.get("confidence", 0.85)),
            "verified": True,
            "category": "issue",
            "meta": {**req.get("tool_context", {}), "request_id": rid},
        })

    return {
        "verified_diagnostics": verified_diags,
        "rejected": rejected,
        "unanswered": unanswered,
        "stats": {
            "total_requests": len(requests),
            "answered": len(requests) - len(unanswered),
            "unanswered": len(unanswered),
            "verified_merged": len(verified_diags),
            "verify_rejected": len(rejected),
        },
    }
