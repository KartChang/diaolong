"""雕龍第十輪（Round 10）單元測試：涵蓋每項預掃規則與工具誤報修正。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diaolong_pkg import novel, style
from diaolong_pkg.chapter_state import (
    _item_states,
    extract_chapter_states,
    find_places,
)
from diaolong_pkg.core import AIRequest
from modules_draft.ledger.extractor import extract_chapter
from modules_draft.ledger.schema import StoryLedger
from modules_draft.timeline.timeline import analyze_work


def _ch(seq: int, paras: list[str], title: str = "", slug: str = "workA") -> dict:
    return {
        "seq": seq,
        "chapter_no": seq,
        "chapter_title": title or f"第{seq}章",
        "paragraphs": paras,
        "text": "\n".join(paras),
        "slug": slug,
    }


class Round10Tests(unittest.TestCase):
    def test_fmt_punct_redundant_comma(self):
        ctx = novel.NovelContext(
            [_ch(1, [
                "「我明天再來。」，他轉身離開。",
                "「真的嗎？」，她問了一句。",
                "「沒錯。」他說完就走了。",
            ])],
            enable_plugins=False,
        )
        diags = novel.check_fmt_punct(ctx)
        self.assertEqual(len(diags), 2)
        self.assertTrue(all(d.code == "N-FMT-PUNCT" and d.checklist_code == "FMT" for d in diags))
        self.assertIn("N-FMT-PUNCT", novel._FMT_CODES)


    def test_time_intra_shift_and_ordinal_regression(self):
        ctx = novel.NovelContext(
            [_ch(1, [
                "下班以後，陸青禾鎖好店門，在筆記本寫下紀錄。",
                "櫃檯前下午的客人不多，他正在結帳。",
                "她沿著路走到第十一盞燈停下。",
                "她又從第十盞燈開始往後數。",
            ])],
            enable_plugins=False,
        )
        _, reqs = novel.check_time_intra(ctx)
        locs = [r.location for r in reqs]
        self.assertIn("Ch.1 P.2", locs)
        self.assertIn("Ch.1 P.4", locs)

        # No false alarm when next-day cue separates them
        ctx_ok = novel.NovelContext(
            [_ch(1, [
                "下班以後，陸青禾鎖好店門回家睡覺。",
                "隔天下午的客人不多，他正在結帳。",
            ])],
            enable_plugins=False,
        )
        _, reqs_ok = novel.check_time_intra(ctx_ok)
        self.assertEqual(reqs_ok, [])




    def test_logic_duration_plausibility(self):
        ctx = novel.NovelContext(
            [_ch(1, [
                "十點五十五分，兩人從巷尾家裡出發。",
                "阿松伯拄著拐杖慢慢走到第九盞燈，中間經過八個燈距，坐下來休息了好一會兒。",
                "十點五十八分，她低頭看了一眼手錶。",
            ])],
            enable_plugins=False,
        )
        _, reqs = novel.check_logic_duration(ctx)
        self.assertTrue(any(r.check_code == "N-LOGIC-DURATION" and r.location == "Ch.1 P.3" for r in reqs))


    def test_judge_prompt_dismissal_evidence_rule(self):
        prompt = novel._checklist_for_packet(False)
        self.assertIn("排除強制舉證規則", prompt)
        self.assertIn("讀者可自行腦補", prompt)
        self.assertIn("相隔五段以上", prompt)


    def test_ledger_filters_objects_and_name_verb_tokens(self):
        ledger = StoryLedger(work_id="test")
        extract_chapter(ledger, _ch(1, [
            "韓冬走進巷子，韓冬點頭致意，韓冬點了點頭。",
            "桌上放著一個包裹，包裹看起來很重，老師走過去看了包裹。",
            "老師說道，老師搖頭，老師嘆了口氣。",
        ]))
        self.assertNotIn("包裹", ledger.characters)
        self.assertNotIn("老師", ledger.characters)
        self.assertNotIn("韓冬點", ledger.characters)
        ctx = novel.NovelContext([_ch(1, ["韓冬點頭。"])], enable_plugins=False)
        cleaned = novel._clean_character_names(["韓冬", "韓冬點", "包裹", "老師"], ctx)
        self.assertIn("韓冬", cleaned)
        self.assertNotIn("韓冬點", cleaned)
        self.assertNotIn("包裹", cleaned)
        self.assertNotIn("老師", cleaned)

    def test_style_zaixian_exempt_spatial_phrases(self):
        hits1 = style.scan_style_paragraph("他在線旁邊站著，沒有往前走。")
        hits2 = style.scan_style_paragraph("她站在線外，看著水面。")
        self.assertFalse(any(h.get("term") == "在線" for h in hits1))
        self.assertFalse(any(h.get("term") == "在線" for h in hits2))

    def test_r4_name_skips_established_distinct_characters(self):
        # Distinct siblings 林若瑄 & 林若安 (林若安 appears >= 4 times in full text or same sentence)
        paras = [
            "林若瑄說道：「這張畫跟我弟弟林若安的畫風很像。」",
            "林若瑄點頭，林若瑄搖頭，林若瑄皺眉，林若瑄笑道，林若瑄轉身。",
            "林若安點頭，桌上有林若安的素描本，大家都在談論林若安。",
        ]
        ctx = novel.NovelContext([_ch(1, paras)], enable_plugins=False)
        diags = novel.check_r4_name(ctx)
        self.assertFalse(any("林若安" in d.message for d in diags))

    def test_timeline_relative_date_and_dedup(self):
        # Relative date "昨晚" matches Ch.2 (previous night) even though same terms also appeared in Ch.1
        wt = analyze_work([
            _ch(1, ["四月一日晚上，男孩在巷口畫了紅色箭頭。"]),
            _ch(2, ["四月八日晚上，男孩在巷口又畫了紅色箭頭。"]),
            _ch(3, ["四月九日晚上，她想起昨晚男孩在巷口畫了紅色箭頭。"]),
        ], work_id="rel_test")
        rel_cands = [c for c in wt.candidates if c.kind == "relative_date"]
        self.assertEqual(rel_cands, [])

        # Duplicate date_backwards in same chapter for same date should be deduplicated
        wt2 = analyze_work([
            _ch(1, ["四月十日晚上，韓冬回到住處。"]),
            _ch(2, ["四月五日晚上，韓冬出門。", "四月五日晚上，街上起霧。"]),
        ], work_id="dedup_test")
        db_cands = [c for c in wt2.candidates if c.kind == "date_backwards" and c.location.startswith("2 ")]
        self.assertLessEqual(len(db_cands), 1)

    def test_backref_excludes_same_chapter_and_filler_words(self):
        terms = novel._backref_content_terms("她嘆了一口氣，走到走道旁邊看著機器，想起以前的東西。")
        for bad in ("一口", "機器", "以前", "走道"):
            self.assertNotIn(bad, terms)

    def test_compact_cue_summary_includes_comparison_text(self):
        req = AIRequest(
            request_id="r1", check_code="N-R3-RESTATE", checklist_code="R3",
            module="novel", priority="medium", location="Ch.1 P.20",
            span="前段 Ch1 P2: 他寫下判斷\n後段 Ch1 P20: 睡前又寫一次判斷",
            question="判斷是否重述",
        )
        s = novel._compact_cue_summary(req, full=True)
        self.assertIn("前段 Ch1 P2", s)
        self.assertIn("後段 Ch1 P20", s)


if __name__ == "__main__":
    unittest.main()
