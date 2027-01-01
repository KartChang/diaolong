"""Round 5 evaluation pipeline: deterministic relation nominations + guards + ledger checks.

Sources:
- feature_index: G1-type appellation vs inscription (round 4), kept as is.
- relation_paths: information_source, visual_access, coverage_contact, concealment_scale, naming_order.
- scout: the round-5 package prototype (kept for comparison).
- llm: Pass 1 nominations from a replay log (optional; mapped to sentence ids).

Guards (r5_evidence.Book): remove self, overlapping, duplicate, unknown and (writing mode) future sentences
before taking K; refill from later blocks when earlier ones are removed. Candidate kept in its own field.
Every nomination is logged with raw_ranked, removed, selected, seen, cited, pred, action.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional

from .r5_evidence import Book, fold_plans
from . import relation_paths
from .ability_ledger import build_ledger, judge_ability_use, shows_ability_use

MODE_MAP = {"writing": "live", "manuscript": "final", "live": "live", "final": "final"}


def feature_index_proposals(sentences: List[Dict[str, Any]], mode: str) -> List[Dict[str, Any]]:
    from .feature_index import extract_records, nominate_appellation_conflicts
    recs = extract_records(sentences)
    noms = nominate_appellation_conflicts(recs, "writing" if mode == "live" else "manuscript")
    out = []
    for n in noms:
        ranked = [[c["source_sid"]] for c in n["compared"] if c["same_family"] or c["same_raw"]]
        out.append({"sid": n["sid"], "slot": "inscription_name", "source": "feature_index", "focus": n.get("raw", ""),
                    "ranked": ranked, "detail": n})
    return out


def llm_proposals(replay_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for r in replay_rows:
        if "UNLOCATED" in r["sid"]:
            continue
        ranked = r.get("ranked") or []
        out.append({"sid": r["sid"], "slot": "llm_" + (r.get("slot") or "other"), "source": "llm_pass1",
                    "focus": "", "ranked": ranked, "llm": r})
    return out


OUTCOME = {"alert": "確定警報", "review": "複查", "quiet": "安靜", "skipped": "跳過"}


def three_fields(pred, action, notes):
    """Separate the text relation, the rule check, and what the author sees.

    A ledger "S" that only means the ability conditions are satisfied is a rule check, not textual support.
    A nomination that was never judged has text relation null, not U.
    """
    notes = notes or []
    rule = "不適用"
    text = pred
    if any(n.startswith("ledger:") for n in notes):
        reason = next(n for n in notes if n.startswith("ledger:"))[len("ledger:"):]
        if reason == "ability_conditions_supported" or reason == "candidate_does_not_perceive":
            rule = "相符"
            if pred == "S":
                text = None
        elif reason == "explicit_isolation_without_exception":
            rule = "違反"
        elif reason == "contact_required_but_no_contact_stated":
            rule = "條件未知"
        else:
            rule = "條件未知"
    elif action == "skipped":
        text = None
        rule = "不適用"
    elif action in ("review", "alert") and pred in (None, "U"):
        rule = "條件未知"
    return {"text_relation": text, "rule_check": rule, "author_outcome": OUTCOME.get(action, action)}


def run(book_rows: List[Dict[str, Any]], sentences: List[Dict[str, Any]], mode: str, sources: List[str],
        llm_rows: Optional[List[Dict[str, Any]]] = None, k: int = 5,
        bible_rules: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    m = MODE_MAP[mode]
    book = Book(book_rows)
    props: List[Dict[str, Any]] = []
    if "feature_index" in sources:
        props += feature_index_proposals(sentences, m)
    if "relation_paths" in sources:
        props += relation_paths.nominate(book_rows, m)
    if "scout" in sources:
        from .r5_scout import scout
        props += list(scout(book, m))
    if "object_state" in sources:
        from .object_state import object_proposals
        props += object_proposals(book_rows, m)
    if "time_relation" in sources:
        from .time_relation import time_proposals
        props += time_proposals(book_rows, m)
    if "bible_ledger" in sources and bible_rules:
        from .bible_checks import bible_contact_proposals
        props += bible_contact_proposals(book_rows, bible_rules, m)
    if "llm" in sources and llm_rows:
        props += llm_proposals(llm_rows)
    plans = list(fold_plans(book, props, mode=m, k=k))
    ledger = build_ledger(book_rows)
    pos = {r["sid"]: i for i, r in enumerate(book_rows)}
    trace = []
    stats = {"skipped_no_evidence": 0, "refilled": 0, "removed_self": 0, "removed_overlap": 0,
             "removed_future": 0, "removed_duplicate": 0, "removed_unknown": 0, "ledger_quiet": 0}
    for p in plans:
        for rem in p["removed"]:
            key = "removed_" + rem["reason"]
            stats[key] = stats.get(key, 0) + 1
        # refill: blocks removed before position k let later blocks move into the top k
        if p["removed"] and len(p["ranked"]) > len(p["selected"]) - 1 and len(p["selected"]) >= k:
            stats["refilled"] += 1
        row = {kk: v for kk, v in p.items() if kk != "payload"}
        row["sources"] = sorted(p.get("by_source", {}).keys())
        sid = p["sid"]
        if p["payload"] is None:
            stats["skipped_no_evidence"] += 1
            row.update(seen=[], cited=[], intact=True, pred=None, action="skipped", skip_reason="no_external_evidence")
            row.update(three_fields(None, "skipped", []))
            trace.append(row)
            continue
        selected = list(p["selected"])
        # the whole selected set is rendered together (no split across packs), so seen == selected
        seen = list(selected)
        slot = p["slot"]
        cited: List[str] = []
        pred: Optional[str] = "U"
        action = "quiet"
        notes: List[str] = []
        if slot == "inscription_name":
            action = "review"
            cited = list(seen)
            notes.append("appellation_differs_from_inscription_check_attribute")
        elif slot in ("information_source", "visual_access", "coverage_contact", "concealment_scale", "naming_order"):
            action = "review"
            cited = list(seen)
            notes.append("relation_needs_editor_check")
        elif slot == "object_state":
            action = "review"
            cited = list(seen)
            notes.append("object_state_interval_conflict")
        elif slot == "time_interval":
            action = "review"
            cited = list(seen)
            notes.append("time_intervals_do_not_overlap")
        elif slot == "bible_contact":
            action = "review"
            cited = list(seen)
            notes.append("bible_contact_rule_no_contact_stated")
            if not cited:
                # no visible prior sentence to cite; cite the candidate's own context is not allowed
                action = "quiet"
        elif slot.startswith("llm_"):
            llm = None
            for src_rows in p.get("by_source", {}).get("llm_pass1", []):
                pass
            # LLM nominations: consult the ability ledger before showing anything
            i = pos[sid]
            if shows_ability_use(book_rows, i):
                j = judge_ability_use(book_rows, i, ledger, m)
                pred = j["pred"]
                if j["reason"] == "ability_conditions_supported":
                    action = "quiet"
                    stats["ledger_quiet"] += 1
                elif j["action"] == "review":
                    action = "review"
                cited = [x for x in j["sources"] if x in seen]
                notes.append("ledger:" + j["reason"])
                if action == "review" and not cited:
                    action = "quiet"
                    notes.append("review_without_seen_citation_suppressed")
            else:
                action = "quiet"
                notes.append("llm_only_C_kept_in_background")
        if action in ("review", "alert") and not cited:
            action = "quiet"
        row.update(seen=seen, cited=cited, intact=True, pred=pred, action=action, notes=notes)
        row.update(three_fields(pred, action, notes))
        row["input_tag"] = hashlib.sha1(json.dumps([sid, seen], ensure_ascii=False).encode()).hexdigest()[:12]
        trace.append(row)
    # display merge: same sentence shown once, keep all sources
    shown = {}
    for row in trace:
        if row["action"] in ("review", "alert"):
            shown.setdefault(row["sid"], []).append(row["id"])
    stats["display_events"] = len(shown)
    stats["display_rows"] = sum(len(v) for v in shown.values())
    return {"mode": m, "k": k, "sources": sources, "stats": stats, "trace": trace, "ledger": ledger}


def book_rows_from_sentences(sentences: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"sid": s["sid"], "scene": f"ch{s['chapter']:02d}", "para": str(s["para"]), "text": s["text"]} for s in sentences]


def pack(book, plan: Dict[str, Any], budget_chars: int) -> Dict[str, Any]:
    """Render candidate + selected evidence within a character budget.

    The candidate is never truncated. If candidate + evidence exceeds the budget, evidence blocks are
    moved to further packs (re-pack) so every selected sentence is seen in some pack together with the
    full candidate. A block that must be seen together (several ids) is never split.
    If the candidate alone exceeds the budget, the nomination is skipped with a reason.
    """
    sid = plan["sid"]
    cand = book[sid]["text"]
    selected = list(plan["selected"])
    if len(cand) > budget_chars:
        return {"packs": [], "repacked": 0, "truncated_candidate": 0, "skip_reason": "candidate_exceeds_budget"}
    blocks = [b for b in plan["ranked"] if any(x in selected for x in b)]
    blocks = [[x for x in b if x in selected] for b in blocks]
    packs: List[List[str]] = []
    cur: List[str] = []
    size = len(cand)
    overflow_block = False
    for b in blocks:
        blen = sum(len(book[x]["text"]) for x in b)
        if len(cand) + blen > budget_chars:
            overflow_block = True
        if cur and size + blen > budget_chars:
            packs.append(cur)
            cur, size = [], len(cand)
        cur += b
        size += blen
    if cur:
        packs.append(cur)
    rendered = [book.render(plan, p) for p in packs]
    truncated = sum(1 for p in rendered if p["candidate"]["text"] != cand)
    return {"packs": packs, "rendered": rendered, "repacked": max(0, len(packs) - 1),
            "truncated_candidate": truncated, "block_over_budget": overflow_block, "skip_reason": None}
