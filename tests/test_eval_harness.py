"""雕龍 v17 M1：植入錯誤答案卷產生器與分層評測框架單元測試。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from diaolong_pkg.eval_harness import evaluate_suite, render_eval_md
from diaolong_pkg.injector import CATEGORIES, generate_synthetic_suite, inject_into_chapters


class InjectorAndEvalHarnessTests(unittest.TestCase):
    def test_synthetic_suite_deterministic_and_balanced(self):
        s1 = generate_synthetic_suite(per_category=3, seed=7)
        s2 = generate_synthetic_suite(per_category=3, seed=7)
        self.assertEqual(s1["content_hash"], s2["content_hash"])
        self.assertEqual(len(s1["cases"]), len(CATEGORIES) * 3 * 2)
        pos = [c for c in s1["cases"] if c["is_positive"]]
        neg = [c for c in s1["cases"] if not c["is_positive"]]
        self.assertEqual(len(pos), len(neg))
        for c in pos:
            self.assertTrue(c["answer_key"]["expected_codes"])
            self.assertTrue(c["answer_key"]["error_loc"])

    def test_eval_harness_synthetic_suite_scores(self):
        suite = generate_synthetic_suite(per_category=4, seed=42)
        rep = evaluate_suite(suite)
        self.assertEqual(rep["total_cases"], len(CATEGORIES) * 4 * 2)
        self.assertGreaterEqual(rep["overall"]["recall"], 0.9)
        self.assertGreaterEqual(rep["overall"]["precision"], 0.9)
        self.assertEqual(rep["overall"]["clean_fp_rate"], 0.0)
        self.assertEqual(rep["clean_fp_ledger"], [])
        md = render_eval_md(rep)
        self.assertIn("分類別結果", md)
        for cat in CATEGORIES:
            self.assertIn(cat, rep["by_category"])

    def test_eval_harness_records_clean_fp_separately(self):
        suite = generate_synthetic_suite(per_category=1, seed=1, categories=("time_shichen",))
        def noisy_runner(chapters, bible=None):
            return [{"code": "N-SHICHEN-ARITH", "location": "Ch.1 P.3", "message": "Ch.1 P.2 mismatch"}]
        rep = evaluate_suite(suite, runner=noisy_runner)
        self.assertEqual(rep["counts"]["tp"], 1)
        self.assertEqual(rep["counts"]["fp"], 1)
        self.assertEqual(len(rep["clean_fp_ledger"]), 1)
        self.assertEqual(rep["overall"]["clean_fp_rate"], 1.0)

    def test_manuscript_perturbation_injector_non_mutating(self):
        chapters = [
            {
                "seq": 1,
                "title": "第1章",
                "paragraphs": [
                    "第一日入夜，她點亮油燈看帳。",
                    "看完後她吹熄油燈睡下。",
                    "次日午正出門，走了近兩個時辰，申正時分回到山谷。",
                    "夜裡星光微弱，照得院外只剩一片灰黑輪廓，分不清顏色。",
                    "兩道黑影翻進院子。",
                ],
            }
        ]
        orig = json.dumps(chapters, ensure_ascii=False)
        suite = inject_into_chapters(chapters, seed=42)
        self.assertEqual(json.dumps(chapters, ensure_ascii=False), orig)
        # 1 clean baseline + 3 perturbations (oil lamp, shichen, perception)
        self.assertEqual(len(suite["cases"]), 4)
        rep = evaluate_suite(suite)
        self.assertEqual(rep["counts"]["tp"], 3)
        self.assertEqual(rep["counts"]["fp"], 0)
        self.assertEqual(rep["overall"]["recall"], 1.0)

    def test_cli_eval_synthetic_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            out_md = Path(td) / "eval.md"
            proc = subprocess.run(
                [sys.executable, "-m", "diaolong_pkg.cli", "eval", "--synthetic", "--per-category", "2", "--out", str(out_md)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["total_cases"], len(CATEGORIES) * 2 * 2)
            self.assertTrue(out_md.exists())


if __name__ == "__main__":
    unittest.main()
