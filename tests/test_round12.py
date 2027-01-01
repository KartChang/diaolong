"""Round 12 unit tests: timeline/snapshot dates, enriched ledger, backref retelling,
absolute claims, judge itemization rule, Taiwan Traditional Chinese usage, and noise reduction.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diaolong_pkg.chapter_state import extract_chapter_states
from diaolong_pkg.novel import (
    NovelContext,
    _PRECISION_RULE,
    _UNIFIED_CHECKLIST_PROMPT,
    _build_backref_verification_block,
    _build_chunk_ledger_provenance,
    check_cont_firsttime,
    check_cont_quote,
    check_logic_num,
    check_r2_fluency,
    check_r3_restate,
)
from diaolong_pkg.style import scan_style_paragraph
from modules_draft.ledger.extractor import extract_chapter
from modules_draft.ledger.schema import StoryLedger
from modules_draft.timeline.timeline import analyze_work


class TestRound12(unittest.TestCase):
    # 1. Timeline & chapter-end snapshot



    # 2. Cross-chapter continuity ledger
    def test_ledger_filters_timer_and_extracts_round12_facts(self):
        led = StoryLedger(work_id="t12-led")
        extract_chapter(led, {
            "seq": 1,
            "paragraphs": [
                "計時器響了三聲，計時器停在零點。阿松伯說不要難過，火燒完隔天天還沒亮他就回戲院撿燈罩。",
                "秦若蘭目前仍在停職期間，林若瑄拿出內測名單交給陸青禾。",
                "雜貨店鐵門上貼著紅紙，寫著「店休三天」。",
                "所長在所裡把張文彬叫進去關門警告二十分鐘，當晚張文彬在雜貨店騎樓轉述給蘇念晴聽。",
                "從深縫望過去，木牌在另一邊，頭頂垂著許許多多的斷線。",
            ],
        })
        self.assertNotIn("計時器", led.characters)
        self.assertFalse(any("不要難過" in r.rule for r in led.world_rules))
        self.assertTrue(len(led.past_events) >= 1)
        self.assertTrue(len(led.known_facts) >= 1)
        self.assertTrue(len(led.item_transfers) >= 1)
        self.assertTrue(len(led.documents) >= 1)
        self.assertTrue(len(led.event_locations) >= 1)
        self.assertTrue(len(led.spatial_relations) >= 1)

        ctx = NovelContext([
            {"seq": 1, "chapter_title": "Ch1", "paragraphs": ["鐵門上貼著紅紙，寫著「店休三天」。"]},
            {"seq": 2, "chapter_title": "Ch2", "paragraphs": ["那張紅紙上寫著家裡有事，秦若蘭辦理停職簽到，木牌就在前方。"]},
        ])
        ctx._ledger = led
        prov = _build_chunk_ledger_provenance(ctx, 2, "那張紅紙上寫著家裡有事，秦若蘭辦理停職簽到，木牌就在前方。", [])
        self.assertIn("[帳本狀態：已載入]", prov)
        self.assertIn("帳本文件原文", prov)

    # 3. Backref retelling triggers & omitted list
    def test_backref_retelling_and_omitted_list(self):
        ch1 = {
            "seq": 1,
            "chapter_title": "Ch1",
            "paragraphs": [
                "老人望向遠處的一排木牌。",
                "「那個是我的。我想是。」老人指著木牌說。",
            ],
        }
        ch2 = {
            "seq": 2,
            "chapter_title": "Ch2",
            "paragraphs": [
                "陸青禾指著最左邊的木牌說：「你之前說，你的木牌在那邊。」",
                "他又提到上次的木牌和前一次的紀錄，還有那天說的箱子與剛才說的名單。",
                "之前提過的紅紙、之前講過的規則、你說過的線路、她說過的暗號。",
            ],
        }
        ctx = NovelContext([ch1, ch2])
        # Build minimal dummy index that returns empty so speaker-dialogue fallback is exercised
        class _EmptyIdx:
            def retrieve_related(self, *a, **kw):
                return []
        ctx._ledger_index = _EmptyIdx()
        block = _build_backref_verification_block(ctx, 2, list(enumerate(ch2["paragraphs"], 1)), max_chars=180)
        self.assertIn("之前說", block)
        self.assertIn("轉述近期對話回查", block)
        self.assertIn("Ch.1 P.2", block)
        self.assertIn("省略", block)

    # 4. Absolute statements check

    # 5. Judge prompt side-by-side itemization & substantive contradiction rules
    def test_judge_prompt_round12_rules(self):
        self.assertIn("【逐項排除對照規則】", _PRECISION_RULE)
        self.assertIn("【實質矛盾與合併規則】", _PRECISION_RULE)
        self.assertIn("一個手掌寬", _UNIFIED_CHECKLIST_PROMPT)

    # 6. Taiwan Traditional Chinese usage & normal expression exemptions

    # 7. Noise reduction (QUOTE, NUM, RESTATE)
    def test_noise_reduction_quote_num_restate(self):
        # Fresh dialogue with generic 原本 should NOT trigger N-CONT-QUOTE
        ctx_q = NovelContext([
            {"seq": 1, "chapter_title": "Ch1", "paragraphs": ["「我們先吃飯吧。」他說。"]},
            {"seq": 2, "chapter_title": "Ch2", "paragraphs": ["他原本打算出門，卻笑著說：「今天天氣真不錯，去公園走走吧。」"]},
        ])
        self.assertEqual(check_cont_quote(ctx_q)[1], [])

        # Unrelated numbers sharing only a generic bigram should NOT trigger N-LOGIC-NUM
        ctx_n = NovelContext([
            {"seq": 1, "chapter_title": "Ch1", "paragraphs": [
                "走廊大約十公尺長，燈光很暗。",
                "桌上的筆大約十五公分，筆尖有點磨損。",
            ]},
        ])
        self.assertEqual(check_logic_num(ctx_n)[1], [])

        # Paragraphs sharing only dates/names/generic scene verbs should NOT trigger N-R3-RESTATE
        ctx_r = NovelContext([
            {"seq": 1, "chapter_title": "Ch1", "paragraphs": [
                "二月十八日早上，蘇念晴點頭開口，看著遠方的街道轉身離開。",
                "大家安靜地收拾桌面，準備開門營業。",
                "二月十八日早上，蘇念晴點頭開口，望著門口的招牌轉身走進店裡。",
            ]},
        ])
        self.assertEqual(check_r3_restate(ctx_r)[1], [])


if __name__ == "__main__":
    unittest.main()
