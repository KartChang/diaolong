"""Round 5 tests. All fixtures are synthetic; no novel text."""
import json
import os
import unittest

from diaolong_pkg.pass1_ids import build_request, resolve, PASS1_ID_SCHEMA
from diaolong_pkg.r5_evidence import Book, fold_plans
from diaolong_pkg.r5_pipeline import pack, run
from diaolong_pkg.state_checks import check_unique_display
from diaolong_pkg.ability_ledger import build_ledger, judge_ability_use, shows_ability_use
from diaolong_pkg.local_judge import _self_evidence
from diaolong_pkg import relation_paths


def rows_of(texts, scene="s1"):
    return [{"sid": f"C01.S{i + 1:02d}", "scene": scene, "para": str(i + 1), "text": t} for i, t in enumerate(texts)]


class Pass1Ids(unittest.TestCase):
    def setUp(self):
        self.chapters = [
            {"seq": 1, "paragraphs": ["甲把鑰匙放進抽屜。乙看見了。", "夜裡下雨。"]},
            {"seq": 2, "paragraphs": ["甲從口袋拿出鑰匙。", "丙笑了。"]},
        ]
        from diaolong_pkg.pass1_ids import chapter_sentences
        self.s = chapter_sentences(self.chapters)
        self.order = {x["sid"]: i for i, x in enumerate(self.s)}

    def test_schema_has_no_quote_fields(self):
        props = PASS1_ID_SCHEMA["properties"]["issues"]["items"]["properties"]
        self.assertEqual(set(props), {"current_sid", "prior_sid", "relation"})

    def test_backfill_is_verbatim(self):
        _, wl = build_request(self.s, 2, "manuscript")
        kept, cnt = resolve([{"current_sid": "C02.S01", "prior_sid": "C01.S01", "relation": "other"}], wl, 2, "manuscript", None, self.order)
        self.assertEqual(cnt["kept"], 1)
        self.assertEqual(kept[0]["prior_quote"], "甲把鑰匙放進抽屜。")
        self.assertEqual(kept[0]["current_quote"], "甲從口袋拿出鑰匙。")

    def test_unknown_id_and_self_dropped(self):
        _, wl = build_request(self.s, 2, "manuscript")
        kept, cnt = resolve([
            {"current_sid": "C02.S09", "prior_sid": "C01.S01", "relation": "other"},
            {"current_sid": "C02.S01", "prior_sid": "C02.S01", "relation": "other"},
            {"current_sid": "C02.S01", "prior_sid": "C02.S02", "relation": "other"},
        ], wl, 2, "manuscript", None, self.order)
        self.assertEqual(kept, [])
        self.assertEqual(cnt["dropped_not_whitelisted"], 1)
        self.assertEqual(cnt["dropped_self"], 1)
        self.assertEqual(cnt["dropped_prior_not_earlier"], 1)

    def test_writing_prefix_hides_later_sentences(self):
        _, wl = build_request(self.s, 1, "writing", upto_sid="C01.S01")
        self.assertIn("C01.S01", wl)
        self.assertNotIn("C01.S02", wl)
        self.assertNotIn("C01.S03", wl)


class Guards(unittest.TestCase):
    def test_self_future_duplicate_removed_before_k(self):
        rows = rows_of(["第一句。", "第二句。", "第三句。", "第四句。", "第五句。"])
        b = Book(rows)
        props = [{"sid": "C01.S03", "slot": "other", "source": "t", "focus": "",
                  "ranked": [["C01.S03"], ["C01.S04"], ["C01.S02"], ["C01.S02"], ["C01.S01"]]}]
        p = list(fold_plans(b, props, mode="live", k=2))[0]
        reasons = sorted(r["reason"] for r in p["removed"])
        self.assertEqual(reasons, ["duplicate", "future", "self"])
        self.assertEqual(p["selected"], ["C01.S02", "C01.S01"])

    def test_manuscript_allows_later_sentence(self):
        rows = rows_of(["第一句。", "第二句。", "第三句。"])
        b = Book(rows)
        props = [{"sid": "C01.S02", "slot": "other", "source": "t", "focus": "", "ranked": [["C01.S03"]]}]
        p = list(fold_plans(b, props, mode="final", k=2))[0]
        self.assertEqual(p["selected"], ["C01.S03"])

    def test_repack_keeps_candidate_whole(self):
        rows = rows_of(["前面的證據句子一，內容比較長一些。", "前面的證據句子二，內容也比較長一些。", "候選句子本身。"])
        b = Book(rows)
        props = [{"sid": "C01.S03", "slot": "other", "source": "t", "focus": "", "ranked": [["C01.S01"], ["C01.S02"]]}]
        p = list(fold_plans(b, props, mode="live", k=5))[0]
        pk = pack(b, p, 24)
        self.assertGreaterEqual(pk["repacked"], 1)
        self.assertEqual(pk["truncated_candidate"], 0)
        for r in pk["rendered"]:
            self.assertEqual(r["candidate"]["text"], "候選句子本身。")

    def test_citation_must_be_seen(self):
        rows = rows_of(["第一句。", "第二句。"])
        b = Book(rows)
        p = b.plan("C01.S02", "other", [["C01.S01"]], mode="live", k=2)
        with self.assertRaises(ValueError):
            b.seal(p, ["C01.S01"], ["C01.S02"], intact=True, pred="U", action="review")

    def test_self_evidence_helper(self):
        self.assertTrue(_self_evidence("Ch.3：她伸手去拿杯子，杯子卻不在桌上",
                                       "她伸手去拿杯子，杯子卻不在桌上，只好再找。"))
        self.assertFalse(_self_evidence("Ch.2：窗外下雨。", "她伸手去拿杯子。"))


class Ledger(unittest.TestCase):
    RULE = "她能聽見活物的心聲，但只要手碰著對方才聽得見。"

    def judge(self, texts):
        rows = rows_of(texts)
        ledger = build_ledger(rows)
        i = len(rows) - 1
        return shows_ability_use(rows, i), judge_ability_use(rows, i, ledger, "final")

    def test_contact_present_supported(self):
        use, j = self.judge([self.RULE, "她的手仍搭在狐狸背上，狐狸心裡的念頭一句句傳了進來。"])
        self.assertTrue(use)
        self.assertEqual(j["pred"], "S")

    def test_contact_missing_is_unknown_review(self):
        _, j = self.judge([self.RULE, "她站在院子另一頭，狐狸心裡的念頭一句句傳了進來。"])
        self.assertEqual(j["pred"], "U")
        self.assertEqual(j["action"], "review")

    def test_explicit_isolation_is_contradiction(self):
        _, j = self.judge([self.RULE, "石室的禁制一旦啟動便全程隔離，無論如何都聽不見任何心聲，沒有例外。",
                           "禁制啟動後，她的手貼著狐狸，狐狸心裡的念頭仍一句句傳了進來。"])
        self.assertEqual(j["pred"], "C")

    def test_isolation_fixed_version_quiet(self):
        _, j = self.judge([self.RULE, "石室的禁制一旦啟動便全程隔離，無論如何都聽不見任何心聲，沒有例外。",
                           "禁制啟動後，她的手貼著狐狸，卻什麼念頭也聽不見。"])
        self.assertEqual(j["pred"], "S")

    def test_disobeying_a_warning_is_allowed(self):
        _, j = self.judge([self.RULE, "娘親叮囑她，今日不可再用這本事。", "她的手仍搭在狐狸背上，狐狸心裡的念頭一句句傳了進來。"])
        self.assertEqual(j["pred"], "S")


class Clock(unittest.TestCase):
    P = ["堂屋正中只擺著一座老座鐘，鐘面此刻只顯示四時。"]

    def test_positive(self):
        self.assertEqual(check_unique_display(self.P, "他抬頭看那座座鐘，鐘面此刻只顯示六時。")["pred"], "C")

    def test_fixed(self):
        self.assertEqual(check_unique_display(self.P, "他抬頭看那座座鐘，鐘面此刻只顯示四時。")["pred"], "S")

    def test_other_clock(self):
        self.assertEqual(check_unique_display(self.P, "他走到廚房，看牆上另一座小鐘，鐘面此刻只顯示六時。")["pred"], "S")

    def test_adjusted(self):
        self.assertEqual(check_unique_display(self.P + ["午後她把那座座鐘重新校過時辰。"], "傍晚他抬頭看那座座鐘，鐘面此刻只顯示六時。")["pred"], "S")

    def test_guess(self):
        self.assertEqual(check_unique_display(self.P, "他沒看鐘，心裡估摸著，這會兒大概已是六時了。")["pred"], "S")


class Paths(unittest.TestCase):
    def test_relation_paths_deterministic(self):
        rows = rows_of(["她只要碰到活物就能聽見心聲。", "窗外很安靜。", "他說，牠嫌飯太冷。"])
        a = relation_paths.nominate(rows, "live")
        b = relation_paths.nominate(rows, "live")
        self.assertEqual(a, b)

    def test_retrieve_unknown_slot(self):
        with self.assertRaises(ValueError):
            relation_paths.retrieve(rows_of(["一句。"]), "C01.S01", "nope", "live")


if __name__ == "__main__":
    unittest.main()
