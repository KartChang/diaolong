"""Round 9: hard chapter-order warnings, roster aliases, precision, and packet bugs."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from diaolong_pkg import novel
from diaolong_pkg.core import run_hybrid_checks, AIRequest
from diaolong_pkg.chapter_state import extract_chapter_states, snapshot_lines_for_packet, find_places
from diaolong_pkg.packets import split_packets, merge_responses
from tests.test_round8 import ch, run



class Round9Tests(unittest.TestCase):
    def test_order_warning_is_hard_and_requires_explicit_marker(self):
        chapters = [
            ch(1, ["三月五日早上，沈青崖走出伙房。", "沈青崖說：「你今天一定要把帳冊還來。」"]),
            ch(2, ["三月八日晚上，白芷回到山門。"]),
            ch(3, ["三月四日晚上，沈青崖推開帳房的門。"]),
            ch(4, ["沈青崖說：「你今天一定要把帳冊還來。」", "白芷回答：「我明天就還。」"]),
            ch(5, ["「你今天一定要把帳冊還來。」", "這句話讓白芷停住了腳步。"]),
        ]
        _, res = run(chapters, {3})
        req = res["pending_ai_requests"][0]
        self.assertIn("【本章硬性要求】", req["span"].splitlines()[1])
        self.assertIn("【章節順序／日期倒退：硬性錯誤，必須回報】", req["span"])
        self.assertIn("[N-H1-ORDER / error]", req["span"])
        self.assertIn("Ch.2 開頭", req["span"])
        self.assertIn("三月四日", req["span"])
        self.assertIn("只能", req["question"].replace("才能", "只能"))
        self.assertIn("目錄的閱讀順序", req["question"])

    def test_order_evidence_shows_dialogue_continued_elsewhere(self):
        chapters = [
            ch(1, ["四月十八日早上，沈舟放下筆。", "「你今天一定要把帳冊還來。」"]),
            ch(2, ["四月十七日晚上，兩人站在石室裡。", "沈舟說：「這張單還沒有蓋章呢。」"]),
            ch(3, ["四月十九日早上，韓冬回到店裡。"]),
            ch(4, ["「這張單還沒有蓋章呢。」韓冬接著回答。"]),
        ]
        _, res = run(chapters, {2})
        span = res["pending_ai_requests"][0]["span"]
        self.assertIn("對話銜接證據", span)
        self.assertIn("Ch.4", span)
        self.assertIn("這張單還沒有蓋章呢", span)

    def test_separate_works_do_not_create_order_errors(self):
        chapters = [
            ch(1, ["四月十八日早上，蘇念晴上班。"], slug="work-a"),
            ch(2, ["四月十七日晚上，韓冬出門。"], slug="work-b"),
        ]
        _, res = run(chapters, {2})
        self.assertNotIn("N-H1-ORDER", res["pending_ai_requests"][0]["span"])
        self.assertNotIn("【本章硬性要求】", res["pending_ai_requests"][0]["span"])

    def test_inline_date_regression_becomes_hard_item(self):
        chapters = [ch(1, ["蘇念晴整理桌上的文件。", "三月二日，她把文件交給阿松伯。"])]
        ctx = novel.NovelContext(chapters, active_seqs={1}, packet_mode="unified", enable_plugins=False)
        ctx._rule_diagnostics = []
        req = AIRequest(
            request_id="tl1", check_code="N-H4-TIMELINE", checklist_code="H4", module="novel",
            priority="medium", location="Ch.1 P.2",
            span="[時間線候選｜日期倒退] 1 P2\n此處日期：「三月二日」；前文場景日期：3月5日\n原文：三月二日，她把文件交給阿松伯。\n請判斷：是否為回憶。",
            question="q", tool_context={"tl_code": "TL-DATE_BACKWARDS", "chapter_seq": 1}, allowed_tools=[],
        )
        ctx._hard_source_requests = [req]
        block = novel._build_hard_findings_block(ctx, 1)
        self.assertIn("[N-H4-TIMELINE / error]", block)
        self.assertIn("前文場景日期：3月5日", block)
        self.assertIn("硬性錯誤，必須回報", block)
        packets, _ = ctx.build_unified_packets([req])
        self.assertIn("【本章硬性要求】", packets[0].span)
        self.assertIn("明確標示倒敘", packets[0].question)


    def test_unlinked_plaque_does_not_attach_unrelated_roster(self):
        chapters = [
            ch(1, ["隊員名單上有三個人：陳伯、阿霞、林太太。"]),
            ch(2, ["他撿起一塊木牌當柴燒。"]),
        ]
        _, res = run(chapters, {2})
        self.assertNotIn("本章以其他名稱提到這些名單", res["pending_ai_requests"][0]["span"])

    def test_precision_rules_in_both_passes(self):
        chapters = [ch(1, ["蘇念晴走進便利商店。"])]
        _, res = run(chapters, {1})
        req = res["pending_ai_requests"][0]
        for text in (req["question"], req["span"]):
            self.assertIn("不要回報純粹的文字風格偏好", text)
            self.assertIn("具體缺陷", text)
            self.assertIn("五段以內", text)
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "ai_requests.jsonl"
            src.write_text(json.dumps(req, ensure_ascii=False) + "\n", "utf-8")
            split_packets(src, None, Path(td) / "g")
            lang = (Path(td) / "g/group-01.language.md").read_text("utf-8")
            self.assertIn("不要回報純粹的文字風格偏好", lang)

    def test_full_prescan_keeps_all_complete_cues(self):
        paras = [f"第{i}段，蘇念晴看著窗外。" for i in range(1, 13)]
        ctx = novel.NovelContext([ch(1, paras)], active_seqs={1}, packet_mode="unified", enable_plugins=False)
        ctx._rule_diagnostics = []
        reqs = []
        for i in range(1, 13):
            reqs.append(AIRequest(
                request_id=f"r{i}", check_code="N-R3-RESTATE", checklist_code="R3", module="novel",
                priority="medium", location=f"Ch.1 P.{i}",
                span=f"前段 Ch1 P{i}: " + "完整的提示文字" * 10 + f"結束{i}",
                question="q", tool_context={"chapter_seq": 1, "para_idx": i}, allowed_tools=[],
            ))
        packets, _ = ctx.build_unified_packets(reqs)
        span = packets[0].span
        cues = span[span.index("【程式預掃線索】"):span.index("【正文】")]
        for i in range(1, 13):
            self.assertIn(f"結束{i})", cues)

    def test_merge_reads_each_language_file_once(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "ai_requests.jsonl"
            reqs = [{"request_id": "R1", "check_code": "N-UNIFIED-CHUNK", "location": "Ch.1 P.1",
                     "span": "【章節】Ch.1\n【正文】\nP1: 正文", "question": "q",
                     "tool_context": {"chapter_seq": 1, "chunk_index": 1}}]
            src.write_text(json.dumps(reqs[0], ensure_ascii=False), "utf-8")
            g = Path(td) / "g"
            split_packets(src, None, g)
            (g / "group-01.responses.jsonl").write_text(json.dumps({"request_id": "R1", "diagnostics": []}) + "\n", "utf-8")
            (g / "group-01.language.responses.jsonl").write_text(json.dumps({"request_id": "N-LANG-R1", "diagnostics": []}) + "\n", "utf-8")
            merged = merge_responses(g)
            self.assertEqual(sorted(merged["response_files"]), sorted(["group-01.responses.jsonl", "group-01.language.responses.jsonl"]))
            self.assertEqual(merged["duplicate_request_ids"], [])
            self.assertEqual(merged["merged_count"], 2)
            self.assertTrue(merged["complete"])



    def test_snapshots_reset_between_works(self):
        chapters = [
            ch(1, ["三月二日早上，蘇念晴在便利商店穿著紅色外套。"], slug="a"),
            ch(2, ["蘇念晴坐在海邊。"], slug="b"),
        ]
        ctx = novel.NovelContext(chapters, packet_mode="unified", enable_plugins=False,
                                 bible={"characters": [{"name": "蘇念晴"}]})
        snaps = novel.prepare_chapter_states(ctx)
        self.assertEqual(snaps[1]["ending"]["characters"]["蘇念晴"]["clothing"], "")

    def test_opening_date_skips_metadata_and_paragraph_marker(self):
        chapters = [
            ch(1, ["[P1] 三月八日晚上，白芷回到山門。"], slug="a"),
            ch(2, ["[P1] 三月四日晚上，沈青崖推開帳房的門。"], slug="a"),
        ]
        _, res = run(chapters, {2})
        self.assertIn("[N-H1-ORDER / error]", res["pending_ai_requests"][0]["span"])
