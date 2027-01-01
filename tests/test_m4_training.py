"""雕龍 v17 M4：微調提示格式對齊、自動偵測微調模型、資料集零洩漏與評測腳本單元測試。"""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from diaolong_pkg.local_judge import (
    FINETUNED_JUDGE_SYSTEM,
    resolve_prompt_format,
    run_local_judge,
)
from diaolong_pkg.novel import NovelContext


class M4TrainingWiringTests(unittest.TestCase):
    def test_resolve_prompt_format_auto(self):
        # 舊版微調模型（檔名不含 csu）維持舊二分類格式
        self.assertEqual(resolve_prompt_format("auto", Path("/models/diaolong-judge-qwen3.5-4b-q4_k_m.gguf")), "finetuned-binary")
        # C/S/U 微調模型：auto 選 C/S/U 格式
        self.assertEqual(resolve_prompt_format("auto", Path("/models/finetuned/qwen35-2b-diaolong-csu-Q4_K_M.gguf")), "finetuned")
        self.assertEqual(resolve_prompt_format("auto", Path("/models/Qwen3.5-4B-Q4_K_M.gguf")), "default")
        self.assertEqual(resolve_prompt_format("finetuned", Path("/models/Qwen3.5-4B-Q4_K_M.gguf")), "finetuned")

    def test_finetuned_prompt_format_pipeline(self):
        chs = [
            {"seq": 1, "title": "第1章", "paragraphs": ["院角立著一塊「青嵐」古碑，碑文清晰可辨。"]},
            {"seq": 2, "title": "第2章", "paragraphs": ["他望向那塊「守嵐」古碑，心裡一沉。"]},
        ]
        ctx = NovelContext(chs)
        seen_sys = []

        def mock_chat(sys_p, user_p, schema, max_tok):
            if "issues" in schema.get("properties", {}):
                if "第 2 章" in user_p:
                    return {
                        "issues": [{
                            "category": "name_swap",
                            "current_quote": "「守嵐」古碑",
                            "prior_quote": "「青嵐」古碑",
                            "reason": "碑文名稱錯置",
                        }]
                    }, {"prompt_tokens": 100, "completion_tokens": 40}
                return {"issues": []}, {"prompt_tokens": 80, "completion_tokens": 10}
            seen_sys.append(sys_p)
            self.assertIn("【上下文視窗】", user_p)
            self.assertIn("【事實表摘要】", user_p)
            self.assertIn("【待覆核片段】", user_p)
            return {
                "verdict": "contradiction",
                "category": "name_swap",
                "evidence_quote": "「青嵐」古碑",
                "explanation": "碑文原刻青嵐，後文錯寫為守嵐",
            }, {"prompt_tokens": 120, "completion_tokens": 35}

        diags, stats = run_local_judge(ctx, model_path=Path("/models/diaolong-judge-qwen3.5-4b-q4_k_m.gguf"), chat_fn=mock_chat)
        self.assertEqual(stats["prompt_format"], "finetuned-binary")
        self.assertEqual(seen_sys, [FINETUNED_JUDGE_SYSTEM])
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].location, "Ch.2 P.1")

    def test_csu_prompt_format_pipeline(self):
        from diaolong_pkg.local_judge import CSU_JUDGE_SYSTEM
        chs = [
            {"seq": 1, "title": "第1章", "paragraphs": ["院角立著一塊「青嵐」古碑，碑文清晰可辨。"]},
            {"seq": 2, "title": "第2章", "paragraphs": ["他望向那塊「守嵐」古碑，心裡一沉。"]},
        ]
        for answer, expect in (("C", 1), ("S", 0), ("U", 0)):
            ctx = NovelContext(chs)
            seen = []

            def mock_chat(sys_p, user_p, schema, max_tok, answer=answer):
                if schema is not None and "issues" in schema.get("properties", {}):
                    if "第 2 章" in user_p:
                        return {"issues": [{"category": "name_swap", "current_quote": "「守嵐」古碑",
                                            "prior_quote": "「青嵐」古碑", "reason": "碑文名稱錯置"}]}, {}
                    return {"issues": []}, {}
                self.assertIsNone(schema)
                self.assertEqual(sys_p, CSU_JUDGE_SYSTEM)
                seen.append(user_p)
                return answer, {"prompt_tokens": 50, "completion_tokens": 1}

            diags, stats = run_local_judge(
                ctx, model_path=Path("/models/finetuned/qwen35-2b-diaolong-csu-Q4_K_M.gguf"), chat_fn=mock_chat)
            self.assertEqual(stats["prompt_format"], "finetuned")
            self.assertEqual(len(seen), 1)
            self.assertTrue(seen[0].startswith("原文 1　"))
            self.assertIn("\\n候選句　", seen[0])
            self.assertEqual(len(diags), expect)
            self.assertEqual(stats["csu_counts"][answer], 1)

    def test_csu_missing_evidence_is_u(self):
        """前文引句無法在原文定位（搜尋落空）時，C/S/U 格式必須判 U，即使模型會回答 C。"""
        chs = [
            {"seq": 1, "title": "第1章", "paragraphs": ["院角立著一塊「青嵐」古碑，碑文清晰可辨。"]},
            {"seq": 2, "title": "第2章", "paragraphs": ["他望向那塊「守嵐」古碑，心裡一沉。"]},
        ]
        ctx = NovelContext(chs)
        called = []

        def mock_chat(sys_p, user_p, schema, max_tok):
            if schema is not None and "issues" in schema.get("properties", {}):
                if "第 2 章" in user_p:
                    return {"issues": [{"category": "name_swap", "current_quote": "「守嵐」古碑",
                                        "prior_quote": "這句前文根本不存在於原文", "reason": "碑文名稱錯置"}]}, {}
                return {"issues": []}, {}
            called.append(user_p)
            return "C", {}

        diags, stats = run_local_judge(
            ctx, model_path=Path("/models/finetuned/qwen35-2b-diaolong-csu-Q4_K_M.gguf"), chat_fn=mock_chat)
        self.assertEqual(called, [])
        self.assertEqual(len(diags), 0)
        self.assertEqual(stats["csu_counts"]["U"], 1)
        self.assertEqual(stats.get("csu_no_evidence_forced_u"), 1)

    def test_eval_judge_compare_cli_help(self):
        proc = subprocess.run(
            [sys.executable, "/workspace/diaolong-dev/scripts/eval_judge_compare.py", "--help"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--finetuned-model", proc.stdout)

    def test_dataset_stats_zero_leakage_if_present(self):
        stats_p = Path("/workspace/diaolong-train/data/stats.json")
        if stats_p.exists():
            st = json.loads(stats_p.read_text(encoding="utf-8"))
            self.assertTrue(st["zero_leakage_check"]["passed"])
            self.assertGreaterEqual(st["train"]["total"], 3000)
            self.assertGreaterEqual(st["dev"]["total"], 300)


    def test_evidence_retriever_bm25_and_state_change(self):
        from diaolong_pkg.evidence_retriever import flatten_paragraphs, retrieve_bm25, retrieve_state_change, rrf_fuse
        chs = [
            {"seq": 1, "title": "Ch1", "paragraphs": [
                "院角立著一塊半埋在土裡的舊石碑，碑面刻著「青嵐」二字。",
                "今日風和日麗，眾人在前院喝茶閒聊。",
            ]},
            {"seq": 2, "title": "Ch2", "paragraphs": [
                "他回頭望向院角那塊刻著「守嵐」二字的古碑。",
            ]},
        ]
        cand = chs[1]["paragraphs"][0]
        docs = flatten_paragraphs(chs, max_seq=2, exclude_snippet=cand)
        r1 = retrieve_bm25(docs, cand, k=2)
        r2 = retrieve_state_change(docs, cand, k=2)
        fused = rrf_fuse([r1, r2], k=2)
        self.assertEqual(fused[0]["loc"], "Ch.1 P.1")


if __name__ == "__main__":
    unittest.main()
