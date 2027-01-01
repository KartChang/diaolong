"""Unit tests for the 雕龍 cross-chapter Story-State Ledger module."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules_draft.ledger import (
    MAX_PACKET_CHARS,
    ParagraphIndex,
    StoryLedger,
    build_ledger,
    run_ledger_check,
    verify_and_merge,
)


def _sample_chapters():
    return [
        {
            "seq": 1,
            "chapter_title": "第1章 起點",
            "paragraphs": [
                "林默是煉氣四層的弟子，從師父手上拿到一把青銅劍，還領到三顆回氣丹。",
                "林默的左眉尾有一道淡淡的舊疤，林小婉是林默的妹妹。",
                "青雲城到落日谷有十公里，步行要兩個小時。",
                "宗門鐵律：沒有令牌的人，絕對不能走進禁地石門。",
                "趙鐵柱在山門口被妖獸襲擊，當場氣絕身亡，已經死了。",
            ],
        },
        {
            "seq": 3,
            "chapter_title": "第3章 損毀與重傷",
            "paragraphs": [
                "林默的青銅劍在戰鬥中斷成兩截，徹底毀了。",
                "林默的左手臂骨折斷了，痛得冷汗直流。",
                "林默把最後一顆回氣丹吃下，三顆回氣丹已經用光了。",
            ],
        },
        {
            "seq": 110,
            "chapter_title": "第110章 遠距矛盾測試",
            "paragraphs": [
                "林默掏出青銅劍，隨手挽了個劍花。",
                "林默掏出那把玄冥寶刀劈開大門。",
                "林默左手舉起沉重的石碑，毫不費力地推開。",
                "林默右眼角那道疤在火光下發亮，旁邊的姊姊林小婉點點頭。",
                "趙鐵柱笑著走過來拍了拍林默的肩膀，說今天天氣真好。",
                "林默運轉煉氣一層的微弱靈氣，從口袋拿出手機看了一眼時間。",
                "青雲城到落日谷足足有八十公里，騎馬得走一天。",
                "林默兜裡還有五顆回氣丹。",
            ],
        },
    ]


class TestStoryStateLedger(unittest.TestCase):
    def test_schema_persistence_and_incremental(self):
        chs = _sample_chapters()
        l1 = build_ledger("test_work", chs[:2], work_title="青雲仙途", genre_override="純修仙")
        self.assertEqual(l1.chapters_indexed, [1, 3])
        self.assertIn("林默", l1.characters)
        self.assertEqual(l1.characters["趙鐵柱"].status, "dead")
        self.assertIn("青銅劍", l1.items)
        self.assertEqual(l1.items["青銅劍"].status, "lost")

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ledger.json"
            l1.save(p)
            loaded = StoryLedger.load(p)
            l2 = build_ledger("test_work", [chs[2]], existing_ledger=loaded)
            self.assertEqual(l2.chapters_indexed, [1, 3, 110])
            self.assertEqual(len(l2.location_edges), 2)

    def test_long_range_ch1_to_ch110_bm25_fallback(self):
        chs = _sample_chapters()
        res = run_ledger_check(
            "test_long_range",
            chs,
            work_title="青雲仙途",
            genre_override="純修仙",
            enable_vectors=False,
            include_timeline_plugin=False,
        )
        self.assertEqual(res["stats"]["retrieval_backend"], "bm25_only")
        reqs = res["ai_requests"]
        codes = {r["check_code"] for r in reqs}
        self.assertIn("N-LEDGER-ITEM", codes)
        self.assertIn("N-LEDGER-CHAR", codes)
        self.assertIn("N-LEDGER-ABILITY", codes)
        self.assertIn("N-LEDGER-WORLD", codes)
        self.assertIn("N-LEDGER-TRAVEL", codes)
        # All packets strictly <= MAX_PACKET_CHARS
        for r in reqs:
            self.assertLessEqual(len(r["span"]), MAX_PACKET_CHARS)
            self.assertIn("Ch.", r["span"])

    def test_budget_never_silently_drops_coverage(self):
        chs = _sample_chapters()
        res = run_ledger_check(
            "test_budget",
            chs,
            genre_override="純修仙",
            enable_vectors=False,
            include_timeline_plugin=False,
            max_ai_requests=2,
        )
        self.assertEqual(len(res["ai_requests"]), 2)
        self.assertGreater(len(res["uncovered_spans"]), 0)
        self.assertEqual(res["stats"]["uncovered_count"], len(res["uncovered_spans"]))

    def test_verify_and_merge(self):
        chs = _sample_chapters()
        res = run_ledger_check("test_verify", chs, genre_override="純修仙", enable_vectors=False, include_timeline_plugin=False)
        reqs = res["ai_requests"]
        self.assertGreater(len(reqs), 0)
        r0 = reqs[0]
        responses = {
            r0["request_id"]: {
                "request_id": r0["request_id"],
                "is_issue": True,
                "location": r0["location"],
                "quote_anchor": r0["quote_anchor"],
                "message": "確認跨章矛盾",
                "confidence": 0.95,
            }
        }
        merged = verify_and_merge(reqs, responses, chs)
        self.assertEqual(merged["stats"]["verified_merged"], 1)
        self.assertEqual(merged["stats"]["verify_rejected"], 0)
        # Fake quote should be rejected
        bad_resp = {
            r0["request_id"]: {
                "request_id": r0["request_id"],
                "is_issue": True,
                "location": r0["location"],
                "quote_anchor": "這句話根本不存在於原文之中",
                "message": "幻覺",
            }
        }
        merged_bad = verify_and_merge(reqs, bad_resp, chs)
        self.assertEqual(merged_bad["stats"]["verified_merged"], 0)
        self.assertEqual(merged_bad["stats"]["verify_rejected"], 1)



if __name__ == "__main__":
    unittest.main()
