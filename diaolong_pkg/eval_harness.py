"""雕龍 v17 M1：分層評測框架（Eval Harness）。

依據 #646 規範，嚴格區分：
- 植入正例（injected positives）與合法負例（hard negatives）的分類別精確率／召回率／F1
- 兩向定位率（同時命中錯誤位置與前文依據）
- 乾淨章誤報帳（clean_fp_ledger），不與正例混算
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .continuity_v16 import canonical_content_hash
from .core import run_hybrid_checks
from .novel import NovelContext

_LOC_RE = re.compile(r"Ch\.(\d+)(?:\s*P\.(\d+))?")


def _parse_loc(loc: Optional[str]) -> tuple:
    if not loc:
        return (0, 0)
    m = _LOC_RE.search(loc)
    return (int(m.group(1)), int(m.group(2)) if m.group(2) else 0) if m else (0, 0)


_STYLE_AND_FORMAT_CODES = {
    "N-R3-LEN", "N-SENSE", "N-DIALOG", "N-R2-TERM", "N-R2-MD", "N-H2-SEAM", "N-ARTIFACT", "N-H6-WARN",
}


def _default_runner(chapters: Sequence[Dict[str, Any]], bible: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    ctx = NovelContext(list(chapters), bible=bible)
    tb = ctx.make_toolbox()
    res = run_hybrid_checks("novel", ctx, toolbox=tb, token_budget=0)
    return [d for d in (res.get("reported_issues") or []) if d.get("code") not in _STYLE_AND_FORMAT_CODES]


def _matches_answer(diags: Sequence[Dict[str, Any]], key: Dict[str, Any]) -> tuple:
    """回傳 (matched: bool, two_way: bool, matched_diag: dict|None)。"""
    expected_codes = set(key.get("expected_codes") or [])
    exp_ch, exp_p = _parse_loc(key.get("error_loc"))
    prem_ch, prem_p = _parse_loc(key.get("premise_loc"))

    for d in diags:
        code = d.get("code", "")
        if expected_codes and code not in expected_codes:
            continue
        d_ch, d_p = _parse_loc(d.get("location"))
        if exp_ch and d_ch != exp_ch:
            continue
        if exp_p and d_p and abs(d_p - exp_p) > 1:
            continue
        # 檢查兩向定位：訊息或 meta 是否同時引用了前文依據位置
        two_way = False
        if not prem_ch:
            two_way = True
        else:
            msg = d.get("message", "") or ""
            meta_str = json.dumps(d.get("meta") or {}, ensure_ascii=False)
            if f"Ch.{prem_ch} P.{prem_p}" in msg or (prem_ch == d_ch and f"P.{prem_p}" in msg) or str(prem_p) in meta_str:
                two_way = True
            elif prem_ch == exp_ch and prem_p == exp_p:
                two_way = True
        return True, two_way, d
    return False, False, None


def evaluate_suite(
    suite: Dict[str, Any],
    runner: Optional[Callable[[Sequence[Dict[str, Any]], Optional[Dict[str, Any]]], List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """在植入錯誤基準組上執行評測，回傳分層指標與乾淨章誤報帳。"""
    t0 = time.perf_counter()
    run_fn = runner or _default_runner
    cases = suite.get("cases") or []

    per_cat: Dict[str, Dict[str, Any]] = {}
    clean_fp_ledger: List[Dict[str, Any]] = []
    case_results: List[Dict[str, Any]] = []

    tp = fp = fn = tn = 0
    two_way_hits = 0
    pos_total = 0
    neg_total = 0

    for case in cases:
        cat = case.get("category", "unknown")
        is_pos = bool(case.get("is_positive"))
        key = case.get("answer_key") or {}
        diags = run_fn(case.get("chapters") or [], case.get("bible"))

        bucket = per_cat.setdefault(cat, {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "two_way": 0, "pos": 0, "neg": 0})
        if is_pos:
            pos_total += 1
            bucket["pos"] += 1
            matched, two_way, mdiag = _matches_answer(diags, key)
            if matched:
                tp += 1
                bucket["tp"] += 1
                if two_way:
                    two_way_hits += 1
                    bucket["two_way"] += 1
                status = "TP"
            else:
                fn += 1
                bucket["fn"] += 1
                status = "FN"
            # 正例中若有超出預期以外的其他誤報也記錄
            extra_flags = [d for d in diags if d is not mdiag]
            case_results.append({
                "case_id": case.get("case_id"),
                "category": cat,
                "is_positive": True,
                "status": status,
                "two_way": two_way,
                "matched_code": mdiag.get("code") if mdiag else None,
                "extra_flag_count": len(extra_flags),
            })
        else:
            neg_total += 1
            bucket["neg"] += 1
            if diags:
                fp += 1
                bucket["fp"] += 1
                status = "FP"
                clean_fp_ledger.append({
                    "case_id": case.get("case_id"),
                    "category": cat,
                    "flags": [
                        {"code": d.get("code"), "location": d.get("location"), "message": (d.get("message") or "")[:100]}
                        for d in diags
                    ],
                })
            else:
                tn += 1
                bucket["tn"] += 1
                status = "TN"
            case_results.append({
                "case_id": case.get("case_id"),
                "category": cat,
                "is_positive": False,
                "status": status,
                "flag_count": len(diags),
            })

    def _prf(t_p: int, f_p: int, f_n: int) -> Dict[str, float]:
        prec = round(t_p / (t_p + f_p), 4) if (t_p + f_p) else 1.0
        rec = round(t_p / (t_p + f_n), 4) if (t_p + f_n) else 0.0
        f1 = round(2 * prec * rec / (prec + rec), 4) if (prec + rec) else 0.0
        return {"precision": prec, "recall": rec, "f1": f1}

    by_category: Dict[str, Any] = {}
    for cat, b in sorted(per_cat.items()):
        m = _prf(b["tp"], b["fp"], b["fn"])
        by_category[cat] = {
            **b,
            **m,
            "two_way_loc_rate": round(b["two_way"] / b["pos"], 4) if b["pos"] else 0.0,
        }

    overall = _prf(tp, fp, fn)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    report: Dict[str, Any] = {
        "suite_version": suite.get("suite_version", ""),
        "suite_mode": suite.get("mode", ""),
        "suite_hash": suite.get("content_hash") or canonical_content_hash(suite),
        "total_cases": len(cases),
        "positive_cases": pos_total,
        "negative_cases": neg_total,
        "counts": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "overall": {
            **overall,
            "two_way_loc_rate": round(two_way_hits / pos_total, 4) if pos_total else 0.0,
            "clean_fp_rate": round(len(clean_fp_ledger) / neg_total, 4) if neg_total else 0.0,
        },
        "by_category": by_category,
        "clean_fp_ledger": clean_fp_ledger,
        "case_results": case_results,
        "elapsed_ms": elapsed_ms,
    }
    return report


def render_eval_md(report: Dict[str, Any]) -> str:
    ov = report["overall"]
    cnt = report["counts"]
    lines = [
        f"# 雕龍分層評測報告（{report.get('suite_mode', '')}）",
        f"- 基準雜湊：`{report.get('suite_hash', '')[:16]}`｜總樣本：{report['total_cases']}（正例 {report['positive_cases']}／負例 {report['negative_cases']}）｜耗時：{report['elapsed_ms']} ms",
        f"- **總計**：TP={cnt['tp']} FP={cnt['fp']} FN={cnt['fn']} TN={cnt['tn']}｜Precision=**{ov['precision']*100:.1f}%**｜Recall=**{ov['recall']*100:.1f}%**｜F1=**{ov['f1']*100:.1f}%**｜兩向定位率={ov['two_way_loc_rate']*100:.1f}%｜乾淨章誤報率={ov['clean_fp_rate']*100:.1f}%",
        "",
        "## 分類別結果",
        "| 類別 | 正例 | 負例 | TP | FP | FN | Precision | Recall | F1 | 兩向定位率 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cat, b in sorted((report.get("by_category") or {}).items()):
        lines.append(
            f"| {cat} | {b['pos']} | {b['neg']} | {b['tp']} | {b['fp']} | {b['fn']} | "
            f"{b['precision']*100:.1f}% | {b['recall']*100:.1f}% | {b['f1']*100:.1f}% | {b['two_way_loc_rate']*100:.1f}% |"
        )
    if report.get("clean_fp_ledger"):
        lines += ["", "## 乾淨章誤報帳（Clean-Chapter FP Ledger）"]
        for item in report["clean_fp_ledger"]:
            codes = ", ".join(f"{f['code']}@{f['location']}" for f in item["flags"])
            lines.append(f"- **{item['case_id']}** ({item['category']}): {codes}")
    return "\n".join(lines) + "\n"
