# -*- coding: utf-8 -*-
"""執行固定合成測試與單元測試，保存含 md5 的證據。"""
import hashlib
import io
import json
import platform
import sys
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from loader import load_resources


def evaluate(rows, mode):
    counts = {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    for row in rows:
        actual = row[mode]
        expected = row["expected_flag"]
        key = ("TP" if actual else "FN") if expected else ("FP" if actual else "TN")
        counts[key] += 1
    tp, fp, fn = counts["TP"], counts["FP"], counts["FN"]
    counts["precision"] = tp / (tp + fp) if tp + fp else None
    counts["recall"] = tp / (tp + fn) if tp + fn else None
    counts["false_positive_rate"] = fp / (fp + counts["TN"]) if fp + counts["TN"] else None
    return counts


def main():
    r = load_resources()
    dataset = ROOT / "selftest_cases.json"
    cases = json.loads(dataset.read_text(encoding="utf-8"))["cases"]
    rows = []
    for c in cases:
        hits = r.scan(c["input"])
        categories = sorted({h["category"] for h in hits})
        lexical = [h for h in hits if h["category"] != "reference_ambiguity"]
        rows.append({
            **c,
            "actual_all": bool(hits),
            "actual_without_references": bool(lexical),
            "actual_categories": categories,
            "actual_matches": [h["text"] for h in hits],
            "category_status": (
                "NOT_APPLICABLE" if not c["expected_flag"]
                else "PASS" if c["expected_category"] in categories else "FAIL"
            ),
            "status": "PASS" if bool(hits) == c["expected_flag"] else "FAIL",
        })
    suite = unittest.defaultTestLoader.discover(str(ROOT), pattern="test_loader.py")
    stream = io.StringIO()

    def visit(s):
        for t in s:
            if isinstance(t, unittest.TestSuite):
                yield from visit(t)
            else:
                yield t

    ids = [t.id() for t in visit(suite)]
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    failed = {t.id() for t, _ in result.failures + result.errors}
    skipped = {t.id() for t, _ in result.skipped}
    unit = [{"test": i, "status": "FAIL" if i in failed else "NOT_RUN" if i in skipped else "PASS"}
            for i in ids]

    files = sorted([p for p in ROOT.iterdir() if p.is_file() and
                    (p.suffix in {".py"} or p.name in {
                        "measure_words.json", "synonym_dup.json", "connective_misuse.json",
                        "reference_ambiguity.json", "common_typos.json", "selftest_cases.json"})])
    report = {
        "version": "1.0",
        "run_at": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "command": "python3 resources_draft/run_selftest.py",
        "dataset": "resources_draft/selftest_cases.json",
        "md5": {p.name: hashlib.md5(p.read_bytes()).hexdigest() for p in files},
        "counts": r.counts(),
        "metrics": {
            "all_candidates": evaluate(rows, "actual_all"),
            "without_references": evaluate(rows, "actual_without_references"),
        },
        "cases": rows,
        "unit_tests": {
            "status": "PASS" if result.wasSuccessful() else "FAIL",
            "run": result.testsRun,
            "results": unit,
            "output": stream.getvalue(),
        },
        "not_run": {
            "independent_blind_review": "NOT_RUN",
            "held_out_novel_evaluation": "NOT_RUN"
        }
    }
    (ROOT / "selftest_results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"metrics": report["metrics"], "unit_status": report["unit_tests"]["status"],
                      "unit_run": result.testsRun}, ensure_ascii=False, indent=2))
    for row in rows:
        if row["status"] == "FAIL" or row["category_status"] == "FAIL":
            print(json.dumps(row, ensure_ascii=False))
    if not result.wasSuccessful():
        print(stream.getvalue())
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
