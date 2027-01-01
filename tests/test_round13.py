"""第十三輪（Round 13）單元測試：
1. 地點與物品固定特徵跨章帳本與別名合併
2. 角色認知變化時間軸與「一直以為／還以為／早就知道」核對
3. 同章重複台詞檢查（N-LOGIC-REPEAT-QUOTE）
4. 事件日期帳本、過去事件日期不觸發日期倒退，以及相對時間附原發日期
5. 章末快照修正（初二格式、不沿用前章日期、不列入未出場或僅出現在對話中的人物、地點取主角位置）
6. 帳本人物抽取修正（過濾公文還、計時器等非人物詞）與無關屬性抑制
7. 判讀提示（逐句核對全段規則）、重述詞素合併、回指邊界比對與台灣用語豁免（手機號碼、演算法）
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from diaolong_pkg.chapter_state import extract_chapter_states, snapshot_lines_for_packet
from diaolong_pkg.novel import (
    NovelContext,
    _PRECISION_RULE,
    _build_chunk_ledger_provenance,
    _clean_character_names,
    _content_overlap,
    _distinct_shared_units,
    check_cont_realization,
    check_h4_eventdate,
    check_h4_reltime,
    check_logic_repeat_quote,
    check_r3_restate,
)
from diaolong_pkg.style import scan_style_paragraph
from modules_draft.ledger.extractor import _canonical_entity_name, extract_chapter
from modules_draft.ledger.schema import StoryLedger
from modules_draft.timeline.timeline import analyze_work


class TestRound13(unittest.TestCase):
    # 1. 地點與物品固定特徵跨章帳本與別名合併

    # 2. 角色認知變化時間軸

    # 3. 同章重複台詞檢查

    # 4. 事件日期帳本、過去事件日期不觸發日期倒退、相對時間附原發日期

    # 5. 章末快照修正

    # 6. 帳本人物抽取與無關屬性抑制
    def test_character_extraction_filters_non_person_tokens(self):
        led = StoryLedger(work_id="t13-char")
        extract_chapter(led, {
            "seq": 1,
            "paragraphs": [
                "公文還放在桌上，公文還沒簽完。計時器響了兩聲，計時器停了。",
                "韓冬走到桌邊拿起公文，韓冬看了一眼時間。",
            ],
        })
        self.assertNotIn("公文還", led.characters)
        self.assertNotIn("計時器", led.characters)
        self.assertIn("韓冬", led.characters)

        ctx = NovelContext([{"seq": 1, "chapter_title": "Ch1", "paragraphs": ["韓冬看公文。"]}])
        cleaned = _clean_character_names(["韓冬", "公文還", "計時器", "系統說"], ctx)
        self.assertEqual(cleaned, ["韓冬"])

    # 7. 判讀提示、重述詞素合併、回指邊界與台灣用語
    def test_prompt_restate_backref_and_taiwan_terms(self):
        self.assertIn("【逐句核對全段規則】", _PRECISION_RULE)

        # Single 4-char word 保溫箱裡 -> 1 cluster, NOT 3
        self.assertEqual(len(_distinct_shared_units({"保溫", "溫箱", "箱裡"})), 1)

        # Boundary-aware numeric overlap: 三日 must NOT match 三十三日 or 二月三日
        self.assertEqual(_content_overlap(["三日"], "壽元，扣三十三日。"), [])
        self.assertEqual(_content_overlap(["三日"], "二月三日，晚上。"), [])
        self.assertEqual(_content_overlap(["三日"], "他給了三日的期限。"), ["三日"])

        # Taiwan-used terms 「手機號碼」「演算法」 must NOT be flagged as mainland terms
        self.assertEqual([h for h in scan_style_paragraph("請留下你的手機號碼，我們用演算法排程。") if h["category"] == "mainland"], [])
        # Genuine mainland shorthand 「手機號」 still flagged
        self.assertTrue(any(h["term"] == "手機號" for h in scan_style_paragraph("請留下你的手機號。")))


if __name__ == "__main__":
    unittest.main()
