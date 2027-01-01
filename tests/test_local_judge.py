"""雕龍 v17 M3：本地兩階段 LLM 驗證層（local_judge）、語意植入器與時辰「過後」修正單元測試。"""
from __future__ import annotations

import unittest

from diaolong_pkg import continuity_v16 as cv16
from diaolong_pkg.injector import inject_semantic_into_chapters
from diaolong_pkg.local_judge import build_chapter_fact_sheet, run_local_judge, verify_verbatim_quote
from diaolong_pkg.novel import NovelContext


def _ctx(texts):
    chapters = []
    for i, t in enumerate(texts, start=1):
        paras = [p.strip() for p in t.strip().split("\n\n") if p.strip()]
        chapters.append({"seq": i, "title": f"第{i}章", "paragraphs": paras})
    return NovelContext(chapters)


class LocalJudgeUnitTests(unittest.TestCase):
    def test_shichen_guohou_range_accepted(self):
        # 午正(12:00) + 近兩個時辰 -> 申初過後(15:00-16:00) 屬合理區間，不應誤報
        ctx = _ctx(["午正折返山谷，走了近兩個時辰，申初過後終於回到谷口。"])
        self.assertEqual(cv16.check_shichen_arith(ctx), [])

    def test_fact_sheet_and_verbatim_verification(self):
        ctx = _ctx([
            "院角立著一塊「青溪」古碑，碑文清晰可辨。",
            "他望向那塊「守溪」古碑，心裡一沉。",
        ])
        fs = build_chapter_fact_sheet(ctx)
        self.assertTrue(any("青溪" in x for x in fs[1]))
        self.assertIsNotNone(verify_verbatim_quote("「守溪」古碑", ctx.chapters[1]["paragraphs"]))
        self.assertIsNone(verify_verbatim_quote("這句根本不在正文裡", ctx.chapters[1]["paragraphs"]))

    def test_two_pass_local_judge_drops_hallucinated_and_consistent(self):
        ctx = _ctx([
            "院角立著一塊「青溪」古碑，碑文清晰可辨。",
            "他望向那塊「守溪」古碑，心裡一沉。",
        ])
        calls = {"n": 0}

        def mock_chat(sys_p, user_p, schema, max_tok):
            calls["n"] += 1
            if "issues" in schema.get("properties", {}):
                if "第 2 章" in user_p:
                    return {
                        "issues": [
                            {
                                "category": "name_swap",
                                "current_quote": "「守溪」古碑",
                                "prior_quote": "「青溪」古碑",
                                "reason": "前章碑文刻的是青溪，本章卻寫成守溪古碑",
                            },
                            {
                                "category": "other",
                                "current_quote": "幻覺不存在的引文",
                                "prior_quote": "「青溪」古碑",
                                "reason": "幻覺項目應被逐字核驗過濾",
                            },
                        ]
                    }, {"prompt_tokens": 100, "completion_tokens": 50}
                return {"issues": []}, {"prompt_tokens": 80, "completion_tokens": 10}
            return {"verdict": "contradiction", "confidence": 0.92, "explanation": "碑文名稱前後矛盾"}, {"prompt_tokens": 60, "completion_tokens": 30}

        diags, stats = run_local_judge(ctx, chat_fn=mock_chat)
        self.assertEqual(stats["pass1_candidates"], 2)
        self.assertEqual(stats["verbatim_kept"], 1)
        self.assertEqual(stats["pass2_kept"], 1)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].code, "N-LOCAL-JUDGE")
        self.assertEqual(diags[0].location, "Ch.2 P.1")

    def test_semantic_injector_generates_five_cases(self):
        chs = [
            {"seq": 1, "title": "第1章", "paragraphs": ["清晨微風拂過竹林。"]},
            {"seq": 2, "title": "第2章", "paragraphs": ["午後雨勢漸歇。"]},
        ]
        suite = inject_semantic_into_chapters(chs, seed=42)
        self.assertEqual(len(suite["cases"]), 5)  # 1 clean + 4 semantic positives


if __name__ == "__main__":
    unittest.main()
