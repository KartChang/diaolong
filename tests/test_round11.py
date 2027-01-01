"""Round 11 unit tests: generic pre-scan rules, learned bold convention, tokenization & day labels."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diaolong_pkg.novel import (
    NovelContext,
    _PRECISION_RULE,
    _fmt_mark,
    _work_uses_bold_system_panels,
    check_artifact,
    check_cont_firsttime,
    check_cont_holding,
    check_cont_quote,
    check_cont_realization,
    check_cont_unwitnessed,
    check_logic_num,
    check_logic_twoend,
    check_time_elapsed,
)
from diaolong_pkg.chapter_state import _environment, find_places
from modules_draft.ledger.extractor import _is_valid_char_name


def _make_ctx(chapters, active_seqs=None):
    ctx = NovelContext(chapters=chapters, active_seqs=set(active_seqs) if active_seqs else None)
    return ctx


class TestRound11Rules(unittest.TestCase):
    def test_realization_claim_against_earlier_understanding(self):
        ch1 = {
            "seq": 54, "work": "w1", "chapter_title": "第54章",
            "paragraphs": ["蘇念晴看著施工通知，忽然明白男孩說「快一點」是在催圍籬的事。"],
        }
        ch2 = {
            "seq": 94, "work": "w1", "chapter_title": "第94章",
            "paragraphs": ["站在圍籬前，她現在才懂男孩說「快一點」是什麼意思。"],
        }
        ctx = _make_ctx([ch1, ch2], active_seqs={94})
        _, reqs = check_cont_realization(ctx)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].check_code, "N-CONT-REALIZATION")
        self.assertIn("Ch.54", reqs[0].span)


    def test_quoted_system_message_mismatch_and_verbatim_pass(self):
        ch1 = {
            "seq": 3, "work": "w1", "chapter_title": "第3章",
            "paragraphs": ["【系統提示：包裹封印已啟動，期限七日。】"],
        }
        ch2_bad = {
            "seq": 92, "work": "w1", "chapter_title": "第92章",
            "paragraphs": ["他記得當時系統寫著「不受外力侵奪」，如今卻破了。"],
        }
        ctx_bad = _make_ctx([ch1, ch2_bad], active_seqs={92})
        _, reqs_bad = check_cont_quote(ctx_bad)
        self.assertEqual(len(reqs_bad), 1)
        self.assertEqual(reqs_bad[0].check_code, "N-CONT-QUOTE")

        ch2_ok = {
            "seq": 92, "work": "w1", "chapter_title": "第92章",
            "paragraphs": ["他記得當時系統寫著「包裹封印已啟動，期限七日。」"],
        }
        ctx_ok = _make_ctx([ch1, ch2_ok], active_seqs={92})
        _, reqs_ok = check_cont_quote(ctx_ok)
        self.assertEqual(len(reqs_ok), 0)

    def test_in_chapter_numeric_consistency(self):
        ch = {
            "seq": 94, "work": "w1", "chapter_title": "第94章",
            "paragraphs": [
                "工地圍籬從戲院售票口往前推出了三、四公尺，把整個入口包進去。",
                "行人經過戲院旁，圍籬和售票口那盞燈之間只剩一公尺多。",
            ],
        }
        ctx = _make_ctx([ch], active_seqs={94})
        _, reqs = check_logic_num(ctx)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].check_code, "N-LOGIC-NUM")
        self.assertIn("三、四公尺", reqs[0].span)
        self.assertIn("一公尺多", reqs[0].span)



    def test_elapsed_time_vs_action_density(self):
        ch = {
            "seq": 94, "work": "w1", "chapter_title": "第94章",
            "paragraphs": [
                "「阿哲，記時間。」他說。",
                "陸青禾甩竿放線，魚線一路衝向深水區，水花四濺。",
                "巨鯨翻身咬住線，鯨筋線猛地繃直，在牙齒上磨斷。",
                "他雙手飛快打起血絲結，光這個動作就花了將近十秒。",
                "接著他穩住重心，臂力一路從七成掉到三成一，雙腳死死抵住船板。",
                "岸上眾人齊聲吶喊，提醒他注意左舷暗礁。",
                "他再收三圈線，把魚頭拉離漩渦邊緣。",
                "阿哲在旁邊報時間。「十秒。」",
            ],
        }
        ctx = _make_ctx([ch], active_seqs={94})
        _, reqs = check_time_elapsed(ctx)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].check_code, "N-TIME-ELAPSED")

    def test_firsttime_entity_anchor_and_micro_expr_noise_reduction(self):
        ch1 = {
            "seq": 1, "work": "w1", "chapter_title": "第1章",
            "paragraphs": [
                "陸青禾在碼頭看到海伯坐在木箱上補漁網。",
                "岸邊有人喊了三遍開船。",
            ],
        }
        ch2 = {
            "seq": 93, "work": "w1", "chapter_title": "第93章",
            "paragraphs": [
                "陸青禾想起第一次見到海伯時他在看古鯉，心裡念了三遍。",
                "羅先生第一次皺起眉頭，沒有說話。",
            ],
        }
        ctx = _make_ctx([ch1, ch2], active_seqs={93})
        _, reqs = check_cont_firsttime(ctx)
        self.assertEqual(len(reqs), 1)
        # Must anchor on 海伯 (P.1), NOT incidental word 三遍 (P.2), and must NOT fire on 羅先生第一次皺起眉頭
        self.assertIn("海伯", reqs[0].span)
        self.assertNotIn("羅先生", reqs[0].span)



    def test_ledger_and_timeline_char_filtering(self):
        for bad in ("鬥職業", "衝到", "建議", "到一個", "他只是", "只有"):
            self.assertFalse(_is_valid_char_name(bad), f"Should reject {bad}")
        self.assertTrue(_is_valid_char_name("陸青禾"))
        self.assertTrue(_is_valid_char_name("秦若蘭"))

        ch = {
            "seq": 90, "work": "w1", "chapter_title": "第90章",
            "paragraphs": [
                "不是戰鬥職業Lv.25。小樂衝到Lv.18，系統建議Lv.40。",
                "遇到一個煉氣，他只是煉氣，這裡只有凡人。",
                "陸青禾升到Lv.30，秦若蘭突破到築基。",
            ],
        }
        ctx = _make_ctx([ch])
        st = ctx.entity_state_timeline[90]
        for bad in ("鬥職業", "衝到", "建議", "到一個", "他只是", "只有"):
            self.assertNotIn(bad, st)
        self.assertEqual(st.get("陸青禾", {}).get("level"), 30)
        self.assertEqual(st.get("秦若蘭", {}).get("realm"), "築基")

    def test_judge_prompt_includes_present_state_dismissal_rule(self):
        self.assertIn("身上那件", _PRECISION_RULE)
        self.assertIn("必須證明該狀態在那一刻確實為真", _PRECISION_RULE)


if __name__ == "__main__":
    unittest.main()
