"""Round 7 unit tests: full-chapter packets, hard-finding protection, back-ref verification,
ledger attributes + merged TemporalStoryGraph, forum tips, and honest cost reporting."""
import unittest
from diaolong_pkg import novel
from diaolong_pkg.core import run_hybrid_checks
from diaolong_pkg.cli import build_cost_log
from diaolong_pkg.bible import new_bible, iter_facts
from diaolong_pkg.chapter_state import extract_chapter_states, compare_chapter_states, chapter_content_hash


class TestDiaolongRound7(unittest.TestCase):

    def test_hard_code_finding_embedded_in_packet(self):
        ch1 = {
            "seq": 1, "chapter_no": 1, "chapter_title": "第一章",
            "paragraphs": ["五月十四日凌晨一點，她在便利商店值班。"],
        }
        ch2 = {
            "seq": 2, "chapter_no": 2, "chapter_title": "第二章",
            "paragraphs": ["四月十三日凌晨一點，她在便利商店值班。"],
        }
        ctx = novel.NovelContext([ch1, ch2], active_seqs={2}, packet_mode="unified", work_id="r7-hard")
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")
        reqs = res["pending_ai_requests"]
        self.assertEqual(len(reqs), 1)
        self.assertIn("【程式已判定硬性錯誤", reqs[0]["span"])
        self.assertIn("N-H1-ORDER", reqs[0]["span"])

    def test_blind_stage1_strips_context(self):
        ch1 = {"seq": 1, "chapter_title": "一", "paragraphs": ["五月十四日凌晨，她走進店裡。"]}
        ch2 = {"seq": 2, "chapter_title": "二", "paragraphs": ["四月十三日凌晨，她走進店裡。"]}
        ctx = novel.NovelContext([ch1, ch2], active_seqs={2}, packet_mode="unified", work_id="r7-b1", blind_stage=1)
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")
        span = res["pending_ai_requests"][0]["span"]
        self.assertNotIn("【程式已判定硬性錯誤", span)
        self.assertNotIn("【帳本與前文出處", span)
        self.assertIn("【正文】", span)

    def test_forum_tips_bible_extended_and_state_handoff_and_staleness(self):
        b = new_bible("測試書", "test-book")
        b["world_rules"].append({
            "id": "R1", "title": "禁火令", "rule": "室內禁火",
            "trigger_scene": "進入木造庫房", "forbidden_action": "點燃火摺子", "allowed_alternative": "使用夜明珠",
        })
        b["reader_known"] = [{"id": "RK1", "subject": "密室", "fact": "讀者已知密室在井底", "chapter": 1, "paragraph": 3}]
        facts = iter_facts(b, chapter=2)
        texts = "\n".join(f["text"] for f in facts)
        self.assertIn("觸發場景：進入木造庫房", texts)
        self.assertIn("讀者已知（Ch.1 P.3）", texts)

        ch1 = {"seq": 1, "chapter_title": "一", "paragraphs": ["他伸手正要推開那扇黑鐵門，卻聽見身後傳來腳步聲。"]}
        ch2 = {"seq": 2, "chapter_title": "二", "paragraphs": ["隔天早上，他在茶館裡喝茶看報紙，心情平靜。"]}
        snaps = extract_chapter_states([ch1, ch2], ["他"])
        self.assertTrue(snaps[0].get("content_hash"))
        self.assertTrue(snaps[0].get("created_at"))
        # Simulate writer snapshot with unfinished action + stale hash on ch2
        snaps[0]["source"] = "writer"
        snaps[0]["ending"]["unfinished_actions"] = [{"action": "推開黑鐵門", "expected_outcome": "resolved"}]
        snaps[1]["source"] = "writer"
        snaps[1]["content_hash"] = "0000000000000000"
        issues = compare_chapter_states([ch1, ch2], snaps, active_seqs={2})
        codes = {i["code"] for i in issues}
        self.assertIn("N-STATE-HANDOFF", codes)
        self.assertIn("N-STATE-STALE", codes)

    def test_honest_cost_log_fields(self):
        ch1 = {"seq": 1, "chapter_title": "一", "paragraphs": ["這是一段測試正文，用來驗證全讀字數基準。"]}
        ctx = novel.NovelContext([ch1], active_seqs={1}, packet_mode="unified", work_id="r7-cost")
        res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")
        cl = build_cost_log([ch1], res, active_seqs={1})
        for k in ("full_read_window_chars", "full_read_active_chars", "ai_chars_sent",
                  "ai_chars_vs_full_read_window_ratio", "ai_chars_vs_full_read_active_ratio",
                  "chars_saved_vs_full_read_window", "chars_saved_vs_full_read_active"):
            self.assertIn(k, cl)


if __name__ == "__main__":
    unittest.main()
