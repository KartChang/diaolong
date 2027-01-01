"""Shared Diagnostic model, rule registry, ToolBox, and interleaved Code<->AI HybridRunner."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class Diagnostic:
    code: str
    checklist_code: str
    severity: str       # "error" | "warning" | "info"
    source: str         # "rule" | "ai"
    module: str         # "novel" | "comic" | "anim"
    location: str       # e.g. "Ch.12 P.4", "Panel 3", "Shot 5"
    quote_anchor: str
    message: str
    suggestion: str = ""
    confidence: float = 1.0
    verified: bool = True
    category: str = "issue"  # "issue" | "stat_note"
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def is_stat_note(d: Dict[str, Any]) -> bool:
    """Return True if a diagnostic dict is a statistical/informational note rather than a reported issue."""
    if d.get("category") == "stat_note":
        return True
    if d.get("severity") == "info" and d.get("source") == "rule":
        return True
    return False


def split_diagnostics(diags: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Separate reported issues from statistical/informational notes."""
    reported: List[Dict[str, Any]] = []
    notes: List[Dict[str, Any]] = []
    for d in diags:
        if is_stat_note(d):
            notes.append(d)
        else:
            reported.append(d)
    return reported, notes


@dataclass
class AIRequest:
    request_id: str
    check_code: str
    checklist_code: str
    module: str
    priority: str       # "high" | "medium" | "low" | "sweep"
    location: str
    span: str
    question: str
    tool_context: Dict[str, Any] = field(default_factory=dict)
    allowed_tools: List[str] = field(default_factory=list)
    content_hash: str = ""
    est_tokens: int = 0
    attempt: int = 1
    prior_contradiction: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


RuleFn = Callable[[Any], Tuple[List[Diagnostic], List[AIRequest]]]

_REGISTRY: Dict[str, List[Dict[str, Any]]] = {
    "novel": [],
    "comic": [],
    "anim": [],
}


def register_rule(module: str, code: str, description: str = ""):
    """Register a hybrid check (returns (diagnostics, ai_requests) or just diagnostics)."""
    def _wrap(fn: Callable[[Any], Any]):
        def _norm(ctx: Any) -> Tuple[List[Diagnostic], List[AIRequest]]:
            res = fn(ctx)
            if isinstance(res, tuple) and len(res) == 2:
                return res[0], res[1]
            return res, []
        _REGISTRY.setdefault(module, []).append({
            "code": code,
            "description": description,
            "fn": _norm,
        })
        return fn
    return _wrap


def list_rules(module: Optional[str] = None) -> Dict[str, List[str]]:
    if module:
        return {module: [r["code"] for r in _REGISTRY.get(module, [])]}
    return {m: [r["code"] for r in rs] for m, rs in _REGISTRY.items()}


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load_ai_cache(cache_path: Optional[Path]) -> Dict[str, List[Dict[str, Any]]]:
    if cache_path and cache_path.exists():
        try:
            return json.loads(cache_path.read_text("utf-8"))
        except Exception:
            return {}
    return {}


def save_ai_cache(cache_path: Optional[Path], cache: Dict[str, List[Dict[str, Any]]]) -> None:
    if not cache_path:
        return
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), "utf-8")


class ToolBox:
    """Deterministic code tools that AI checks (or external agents) can query at any time."""

    def __init__(self, chapters: Optional[List[Dict[str, Any]]] = None, state_timeline: Optional[Dict[int, Any]] = None):
        self.chapters = chapters or []
        self.chap_by_seq = {c["seq"]: c for c in self.chapters}
        self.state_timeline = state_timeline or {}

    def find_mentions(self, term: str, limit: int = 20) -> List[Dict[str, Any]]:
        hits = []
        for c in self.chapters:
            for pi, p in enumerate(c.get("paragraphs", []), start=1):
                if term in p:
                    idx = p.find(term)
                    snippet = p[max(0, idx - 20): idx + len(term) + 30]
                    hits.append({"chapter": c["seq"], "paragraph": pi, "snippet": snippet})
                    if len(hits) >= limit:
                        return hits
        return hits

    def chapter_stats(self, seq: int) -> Dict[str, Any]:
        c = self.chap_by_seq.get(seq)
        if not c:
            return {"error": f"chapter {seq} not found"}
        paras = c.get("paragraphs", [])
        return {
            "seq": seq,
            "title": c.get("chapter_title", ""),
            "paragraphs": len(paras),
            "chars": sum(len(p) for p in paras),
            "first_para": paras[0][:80] if paras else "",
            "last_para": paras[-1][:80] if paras else "",
        }

    def entity_state_at(self, seq: int) -> Dict[str, Any]:
        keys = [k for k in self.state_timeline.keys() if k <= seq]
        if not keys:
            return {}
        return self.state_timeline[max(keys)]

    def verify_quote(self, seq: int, quote: str) -> Tuple[bool, str]:
        c = self.chap_by_seq.get(seq)
        if not c:
            return False, f"引用章號 Ch.{seq} 不存在（範圍 1..{len(self.chapters)}）"
        q = (quote or "").strip()
        if not q:
            return False, "缺少短引錨（quote_anchor）"
        q_clean = q.strip("….").strip()
        if len(q_clean) < 3:
            return False, f"短引錨過短：{q!r}"
        full = "\n".join(c.get("paragraphs", []))
        if q_clean in full or q_clean[:10] in full:
            return True, "ok"
        return False, f"Ch.{seq} 正文中找不到引錨文字 {q_clean[:20]!r}"


def _diag_from_dict(d: Dict[str, Any]) -> Diagnostic:
    allowed = {
        "code", "checklist_code", "severity", "source", "module", "location",
        "quote_anchor", "message", "suggestion", "confidence", "verified",
        "category", "meta",
    }
    clean = {k: v for k, v in d.items() if k in allowed}
    return Diagnostic(**clean)


def run_hybrid_checks(
    module: str,
    context: Any,
    toolbox: Optional[ToolBox] = None,
    ai_callback: Optional[Callable[[AIRequest, Optional[ToolBox]], List[Dict[str, Any]]]] = None,
    cache_path: Optional[Path] = None,
    token_budget: Optional[int] = None,
    confidence_threshold: float = 0.75,
    packet_mode: Optional[str] = None,
    guarantee_coverage: bool = True,
) -> Dict[str, Any]:
    """Run all registered checks for a module in an interleaved Code <-> AI loop."""
    cache = load_ai_cache(cache_path)
    all_diags: List[Diagnostic] = []
    all_reqs: List[AIRequest] = []
    pending_requests: List[AIRequest] = []
    est_tokens = 0
    ai_chars_sent = 0
    cached_hits = 0
    skipped_budget = 0
    candidates_by_rule: Dict[str, int] = {}

    for entry in _REGISTRY.get(module, []):
        diags, reqs = entry["fn"](context)
        for d in diags:
            if d.confidence < confidence_threshold:
                reqs.append(AIRequest(
                    request_id=f"{d.code}-{d.location}-{len(reqs)+1}",
                    check_code=d.code,
                    checklist_code=d.checklist_code,
                    module=module,
                    priority="medium" if d.severity == "warning" else "low",
                    location=d.location,
                    span=d.quote_anchor,
                    question=f"程式規則 {d.code} 低信心觸發（{d.confidence:.2f}）：{d.message}。請結合上下文判定是否為真實問題並提供精確修正建議。",
                    allowed_tools=["find_mentions", "chapter_stats", "entity_state_at", "verify_quote"],
                ))
            else:
                all_diags.append(d)
        for r in reqs:
            candidates_by_rule[r.check_code] = candidates_by_rule.get(r.check_code, 0) + 1
        all_reqs.extend(reqs)

    eff_mode = packet_mode or getattr(context, "packet_mode", "legacy")
    raw_candidate_count = len(all_reqs)
    coverage_report: Dict[str, Any] = {
        "packet_mode": eff_mode,
        "evaluated_chapters": [],
        "covered_chapters": [],
        "uncovered_chapters": [],
        "uncovered_spans": [],
        "depth_mode": "full",
        "raw_candidates_before_dedupe": raw_candidate_count,
        "unified_packets_emitted": 0,
        "deduped_candidates": 0,
    }

    # Determine evaluated chapter seqs if context exposes chapters
    if hasattr(context, "chapters"):
        eval_seqs = [
            c["seq"] for c in context.chapters
            if not hasattr(context, "is_active") or context.is_active(c["seq"])
        ]
        coverage_report["evaluated_chapters"] = eval_seqs

    scheduled_reqs: List[AIRequest] = all_reqs
    if eff_mode == "unified" and hasattr(context, "build_unified_packets"):
        context._rule_diagnostics = list(all_diags)
        context._hard_source_requests = list(all_reqs)
        scheduled_reqs, u_cov = context.build_unified_packets(all_reqs, token_budget=token_budget)
        coverage_report.update(u_cov)
        coverage_report["packet_mode"] = "unified"
        coverage_report["raw_candidates_before_dedupe"] = raw_candidate_count
        coverage_report["unified_packets_emitted"] = len(scheduled_reqs)
        coverage_report["deduped_candidates"] = max(0, raw_candidate_count - len(scheduled_reqs))
        if isinstance(u_cov, dict) and "queue_stats" in u_cov:
            coverage_report["queue_stats"] = u_cov["queue_stats"]

    # Global priority ordering so targeted high/medium/low candidates always precede sweep batches
    prio_rank = {"high": 0, "medium": 1, "low": 2, "sweep": 3}
    covered_seq_set: set = set()
    import re as _re_cov

    def _req_seq(r: AIRequest) -> Optional[int]:
        if isinstance(r.tool_context, dict) and r.tool_context.get("chapter_seq") is not None:
            return int(r.tool_context["chapter_seq"])
        m = _re_cov.search(r"Ch\.(\d+)", r.location or "")
        return int(m.group(1)) if m else None

    for req in sorted(scheduled_reqs, key=lambda r: (prio_rank.get(r.priority, 1), _req_seq(r) or 0)):
        h = content_hash(json.dumps({"c": req.check_code, "q": req.question, "s": req.span}, ensure_ascii=False, sort_keys=True))
        req.content_hash = h
        rseq = _req_seq(req)
        if h in cache:
            cached_hits += 1
            if rseq is not None:
                covered_seq_set.add(rseq)
            for cd in cache[h]:
                all_diags.append(_diag_from_dict(cd))
            continue
        packet_chars = len(req.span) + len(req.question)
        cost = max(120, int(packet_chars / 1.4))
        # Coverage guarantee: in unified mode (or when guarantee_coverage and this chapter has 0 passes yet),
        # never silently drop the only judging pass for an evaluated chapter.
        must_cover = (
            guarantee_coverage
            and eff_mode == "unified"
            and rseq is not None
            and rseq not in covered_seq_set
        )
        if token_budget is not None and est_tokens + cost > token_budget and not must_cover:
            skipped_budget += 1
            if rseq is not None:
                coverage_report["uncovered_spans"].append(f"{req.location} ({req.check_code})")
            continue
        req.est_tokens = cost
        est_tokens += cost
        ai_chars_sent += packet_chars
        if rseq is not None:
            covered_seq_set.add(rseq)

        if ai_callback is not None:
            cur_req = req
            accepted: List[Dict[str, Any]] = []
            for attempt in range(1, 3):
                cur_req.attempt = attempt
                raw_res = ai_callback(cur_req, toolbox) or []
                contradictions = []
                valid_items = []
                for item in raw_res:
                    ok, reason = verify_ai_item(item, toolbox)
                    if ok:
                        item["source"] = "ai"
                        item["verified"] = True
                        item.setdefault("category", "issue")
                        valid_items.append(item)
                    else:
                        contradictions.append(reason)
                if not contradictions:
                    accepted = valid_items
                    break
                cur_req.prior_contradiction = "; ".join(contradictions)
                accepted = valid_items
            cache[h] = accepted
            for ad in accepted:
                all_diags.append(_diag_from_dict(ad))
        else:
            pending_requests.append(req)

    if ai_callback is not None:
        save_ai_cache(cache_path, cache)

    diag_dicts = [d.to_dict() for d in all_diags]
    reported_issues, statistical_notes = split_diagnostics(diag_dicts)

    counts = {"error": 0, "warning": 0, "info": 0}
    reported_counts = {"error": 0, "warning": 0, "info": 0}
    by_source = {"rule": 0, "ai": 0}
    for d in all_diags:
        counts[d.severity] = counts.get(d.severity, 0) + 1
        by_source[d.source] = by_source.get(d.source, 0) + 1
    for d in reported_issues:
        sev = d.get("severity", "warning")
        reported_counts[sev] = reported_counts.get(sev, 0) + 1

    return {
        "diagnostics": diag_dicts,
        "reported_issues": reported_issues,
        "statistical_notes": statistical_notes,
        "pending_ai_requests": [r.to_dict() for r in pending_requests],
        "severity_counts": counts,
        "reported_severity_counts": reported_counts,
        "statistical_note_count": len(statistical_notes),
        "source_counts": by_source,
        "hybrid_stats": {
            "packet_mode": eff_mode,
            "cached_hits": cached_hits,
            "est_tokens": est_tokens,
            "ai_chars_sent": ai_chars_sent,
            "token_budget": token_budget,
            "skipped_budget": skipped_budget,
            "pending_requests": len(pending_requests),
            "total_candidates": raw_candidate_count,
            "scheduled_packets": len(scheduled_reqs),
            "deduped_candidates": coverage_report["deduped_candidates"],
            "candidates_by_rule": candidates_by_rule,
            "coverage_report": {
                **coverage_report,
                "covered_chapters": sorted(covered_seq_set) if coverage_report["evaluated_chapters"] else [],
                "uncovered_chapters": [s for s in coverage_report["evaluated_chapters"] if s not in covered_seq_set],
            },
        },
    }


def verify_ai_item(item: Dict[str, Any], toolbox: Optional[ToolBox]) -> Tuple[bool, str]:
    """Code-side verification of an AI diagnostic claim against source data."""
    if not toolbox or not toolbox.chapters:
        return True, "ok"
    loc = str(item.get("location", ""))
    import re
    m = re.search(r"Ch\.(\d+)", loc)
    if m:
        seq = int(m.group(1))
        ok, reason = toolbox.verify_quote(seq, item.get("quote_anchor", ""))
        if not ok:
            return False, reason
    return True, "ok"


def verify_and_merge_ai_responses(
    lint_json_path: Path,
    ai_responses_path: Path,
    toolbox: Optional[ToolBox] = None,
    cache_path: Optional[Path] = None,
    out_path: Optional[Path] = None,
    refine_out_path: Optional[Path] = None,
    ai_requests_path: Optional[Path] = None,
    strict_exclusion_check: bool = False,
) -> Dict[str, Any]:
    """Verify headless AI responses with code; merge verified ones and emit refinement requests for contradicted or unchecked hard items."""
    report = json.loads(lint_json_path.read_text("utf-8"))
    cache = load_ai_cache(cache_path)
    existing = report.get("diagnostics", [])
    verified_added = 0
    ai_judged_positive = 0
    refine_requests: List[Dict[str, Any]] = []

    req_hard_map: Dict[str, List[Dict[str, Any]]] = {}
    eff_req_path = ai_requests_path
    if eff_req_path is None:
        cand_req = lint_json_path.parent / "ai_requests.jsonl"
        if cand_req.exists():
            eff_req_path = cand_req
    if eff_req_path is not None and eff_req_path.exists():
        for rline in eff_req_path.read_text("utf-8").splitlines():
            rline = rline.strip()
            if not rline:
                continue
            try:
                robj = json.loads(rline)
                rid = robj.get("request_id", "")
                tc = robj.get("tool_context") or {}
                rhc = tc.get("required_hard_checks") or []
                if rid and rhc:
                    req_hard_map[rid] = rhc
            except Exception:
                continue

    if ai_responses_path.exists():
        for line in ai_responses_path.read_text("utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            h = item.get("content_hash", "")
            diags = item.get("diagnostics", [])
            valid_diags = []
            contradictions = []
            for d in diags:
                ai_judged_positive += 1
                ok, reason = verify_ai_item(d, toolbox)
                if ok:
                    d["source"] = "ai"
                    d["verified"] = True
                    d.setdefault("category", "issue")
                    valid_diags.append(d)
                    existing.append(d)
                    verified_added += 1
                else:
                    contradictions.append({"diagnostic": d, "reason": reason})
            # V14 Exclusion-evidence check: if AI returned no diagnostics for a packet with required hard checks,
            # verify checked_items when strict_exclusion_check=True or when checked_items is supplied.
            rid = item.get("request_id", "refine")
            req_hards = req_hard_map.get(rid) or []
            unchecked_hards: List[Dict[str, Any]] = []
            if not diags and req_hards and (strict_exclusion_check or "checked_items" in item):
                checked_raw = item.get("checked_items") or []
                checked_ids = set()
                for ci_obj in checked_raw:
                    if isinstance(ci_obj, dict):
                        cid = str(ci_obj.get("id") or ci_obj.get("check_id") or "").strip()
                        ev = str(ci_obj.get("evidence") or ci_obj.get("ledger_cell") or ci_obj.get("sentence") or "").strip()
                        if cid and ev:
                            checked_ids.add(cid)
                    elif isinstance(ci_obj, str) and ci_obj.strip():
                        checked_ids.add(ci_obj.strip())
                for rh in req_hards:
                    if rh.get("id") not in checked_ids:
                        unchecked_hards.append(rh)

            if contradictions or unchecked_hards:
                reasons = [c["reason"] for c in contradictions]
                if unchecked_hards:
                    reasons.append(f"未提出排除舉證的硬帳候選：{', '.join(u['id'] for u in unchecked_hards)}")
                refine_requests.append({
                    "request_id": rid,
                    "content_hash": h,
                    "attempt": int(item.get("attempt", 1)) + 1,
                    "prior_contradiction": "; ".join(reasons),
                    "question": "程式核驗發現引文不符或硬帳候選未附逐項排除舉證，請補充核對並重新判讀。",
                    "contradicted_items": contradictions,
                    "unchecked_hard_checks": unchecked_hards,
                })
            elif h:
                cache[h] = valid_diags

    save_ai_cache(cache_path, cache)
    if refine_out_path and refine_requests:
        refine_out_path.parent.mkdir(parents=True, exist_ok=True)
        with refine_out_path.open("w", encoding="utf-8") as f:
            for r in refine_requests:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    reported_issues, statistical_notes = split_diagnostics(existing)
    report["diagnostics"] = existing
    report["reported_issues"] = reported_issues
    report["statistical_notes"] = statistical_notes
    counts = {"error": 0, "warning": 0, "info": 0}
    reported_counts = {"error": 0, "warning": 0, "info": 0}
    by_source = {"rule": 0, "ai": 0}
    for d in existing:
        counts[d.get("severity", "info")] = counts.get(d.get("severity", "info"), 0) + 1
        by_source[d.get("source", "rule")] = by_source.get(d.get("source", "rule"), 0) + 1
    for d in reported_issues:
        sev = d.get("severity", "warning")
        reported_counts[sev] = reported_counts.get(sev, 0) + 1
    report["severity_counts"] = counts
    report["reported_severity_counts"] = reported_counts
    report["statistical_note_count"] = len(statistical_notes)
    report["source_counts"] = by_source
    report.setdefault("hybrid_stats", {})["ai_judged_positive"] = ai_judged_positive
    report["hybrid_stats"]["verified_ai_merged"] = verified_added
    report["hybrid_stats"]["refinement_requests_emitted"] = len(refine_requests)

    dest = out_path or lint_json_path
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return report
