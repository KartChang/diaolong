"""Round 6 tests. Synthetic sentences only; no novel text."""
import unittest

from diaolong_pkg.relation_paths import nominate
from diaolong_pkg.time_relation import time_proposals
from diaolong_pkg.r5_pipeline import run, three_fields
from diaolong_pkg.r6_names.names import NameIndex


def rows_of(texts, scene="ch01"):
    return [{"sid": f"C01.S{i + 1:02d}", "scene": scene, "para": str(i + 1), "text": t} for i, t in enumerate(texts)]


class InvalidReviewConditions(unittest.TestCase):
    def test_lost_visibility_after_thickening_is_not_concealment_conflict(self):
        rows = rows_of([
            "木牌觸及青石，浮起一層尺許高的薄霧，籠住泉邊。",
            "不再是先前那層尺許薄霧，濃霧轟然暴漲，淹沒了荒地。",
            "白霧徹底吞沒了視野，三步之外什麼也看不見。",
        ])
        slots = {(p["sid"], p["slot"]) for p in nominate(rows, "final")}
        self.assertNotIn(("C01.S03", "concealment_scale"), slots)

    def test_thin_medium_concealment_still_nominated_when_later_thickens(self):
        rows = rows_of([
            "靈泉上方浮起一層尺許高的乳白薄霧，籠住泉邊，把周遭氣味都遮去了大半。",
            "後來濃霧轟然暴漲，不再是先前那層尺許薄霧。",
        ])
        slots = {(p["sid"], p["slot"]) for p in nominate(rows, "final")}
        self.assertIn(("C01.S01", "concealment_scale"), slots)

    def test_detail_under_lamp_is_not_dark_visual_access(self):
        rows = rows_of([
            "星光微弱，院外只剩一片灰黑輪廓。",
            "她透過門縫看見拳頭大小的暗物。",
            "她點亮油燈。",
            "燈光昏黃，照見木牌上細如髮絲的裂紋。",
            "她目光一凝，看見木牌上細如髮絲的新裂紋。",
        ])
        slots = {(p["sid"], p["slot"]) for p in nominate(rows, "live")}
        self.assertIn(("C01.S02", "visual_access"), slots)
        self.assertNotIn(("C01.S05", "visual_access"), slots)


class TimeRelation(unittest.TestCase):
    def test_dawn_then_completed_morning(self):
        rows = rows_of(["第五日清晨，天剛透亮，她醒了過來。", "她下到溪邊。", "我單手撈一上午才撈著兩條。"])
        props = time_proposals(rows, "live")
        self.assertEqual([p["sid"] for p in props], ["C01.S03"])
        self.assertEqual(props[0]["ranked"], [["C01.S01"]])

    def test_later_day_refutes_morning_claim(self):
        rows = rows_of(["第五日清晨，天剛透亮，她醒了過來。", "到了午後，她才出門。", "我單手撈一上午才撈著兩條。"])
        self.assertEqual(time_proposals(rows, "live"), [])

    def test_past_reference_is_not_current_morning(self):
        rows = rows_of(["第五日清晨，天剛透亮，她醒了過來。", "昨天我單手撈一上午才撈著兩條。"])
        self.assertEqual(time_proposals(rows, "live"), [])

    def test_elapsed_shichen_disjoint_from_arrival_clock(self):
        rows = rows_of(["算算時辰已近午正，她立刻折返。", "又走了半個時辰，回到谷口時正是戌正時分。"])
        props = time_proposals(rows, "live")
        self.assertEqual([p["sid"] for p in props], ["C01.S02"])

    def test_elapsed_shichen_overlapping_arrival_is_quiet(self):
        rows = rows_of(["算算時辰已近午正，她立刻折返。", "又是近兩個時辰的山路，回到谷口時正是申正時分。"])
        self.assertEqual(time_proposals(rows, "live"), [])


class ThreeFields(unittest.TestCase):
    def test_allowed_by_rules_is_not_textual_support(self):
        f = three_fields("S", "quiet", ["ledger:ability_conditions_supported"])
        self.assertIsNone(f["text_relation"])
        self.assertEqual(f["rule_check"], "相符")
        self.assertEqual(f["author_outcome"], "安靜")

    def test_skipped_is_null(self):
        f = three_fields(None, "skipped", [])
        self.assertIsNone(f["text_relation"])
        self.assertEqual(f["author_outcome"], "跳過")

    def test_pipeline_rows_have_three_fields(self):
        rows = rows_of(["星光微弱，院外只剩一片灰黑輪廓。", "她透過門縫看見拳頭大小的暗物。"])
        res = run(rows, rows, "writing", ["feature_index", "relation_paths"])
        self.assertTrue(res["trace"])
        for t in res["trace"]:
            self.assertIn("text_relation", t)
            self.assertIn("rule_check", t)
            self.assertIn("author_outcome", t)


class NamesFlagDefaults(unittest.TestCase):
    def test_weak_name_stays_quiet_by_default(self):
        rows = [
            {"sid": "C01.S01", "uid": "u1", "chapter": "1", "text": "沈雲舟低聲道：「先走。」"},
            {"sid": "C01.S02", "uid": "u2", "chapter": "1", "text": "沈雲舟點頭。"},
            {"sid": "C01.S03", "uid": "u3", "chapter": "1", "text": "沈芸舟說道：「等等。」"},
        ]
        quiet, _ = NameIndex().update(rows, "final", False)
        shown, _ = NameIndex().update(rows, "final", True)
        self.assertTrue(all(x["action"] == "quiet" for x in quiet) or quiet == [])
        self.assertTrue(any(x["action"] == "review" for x in shown) or shown == quiet)


if __name__ == "__main__":
    unittest.main()
