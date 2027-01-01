"""Self-directed round 1 tests. All fixtures are synthetic; no novel text."""
import tempfile
import unittest
from pathlib import Path

from diaolong_pkg.bible_ledger import build_bible_ledger, summary
from diaolong_pkg.bible_checks import bible_contact_rules, bible_contact_proposals
from diaolong_pkg.r5_pipeline import run
from diaolong_pkg import relation_paths


OUTLINE = """# 合成大綱
- 能力：手貼小獸皮毛，便能聽見牠的心聲。
- 限制：不能隔著牆壁聽見心聲。
- 木牌收在抽屜裡，後來交給乙保管。
- 其實丙不知道真相，只有甲知道。
- 第三天清晨出發。
"""


def rows_of(texts):
    return [{"sid": f"C01.S{i + 1:02d}", "scene": "ch01", "para": str(i + 1), "text": t} for i, t in enumerate(texts)]


class BibleLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        (d / "outline.md").write_text(OUTLINE, encoding="utf-8")
        self.dir = d

    def tearDown(self):
        self.tmp.cleanup()

    def test_kinds_and_sources(self):
        entries = build_bible_ledger(self.dir)
        kinds = {e["kind"] for e in entries}
        self.assertTrue({"object", "secret", "timeline"} <= kinds)
        self.assertTrue(all(e["source"] == "outline.md" and e["line"] > 0 for e in entries))
        self.assertEqual(summary(entries)["total"], len(entries))

    def test_contact_rule_only_from_condition(self):
        rules = bible_contact_rules(self.dir)
        self.assertEqual(len(rules), 1)
        self.assertIn("便能聽見", rules[0]["text"])

    def test_no_contact_nominated_contact_quiet(self):
        rules = bible_contact_rules(self.dir)
        far = rows_of(["她站在院子裡。", "小獸的心聲傳進她腦海。"])
        props = bible_contact_proposals(far, rules)
        self.assertEqual([p["sid"] for p in props], ["C01.S02"])
        near = rows_of(["她伸手摸了摸小獸。", "小獸的心聲傳進她腦海。"])
        self.assertEqual(bible_contact_proposals(near, rules), [])

    def test_thought_quote_and_rule_sentence_skipped(self):
        rules = bible_contact_rules(self.dir)
        rows = rows_of(["『牠的心聲好吵。』", "只要手貼皮毛便能聽見牠的心聲。", "她聽不見牠的心聲。"])
        self.assertEqual(bible_contact_proposals(rows, rules), [])

    def test_pipeline_source_records_bible(self):
        rules = bible_contact_rules(self.dir)
        rows = rows_of(["她站在院子裡望著天。", "小獸的心聲傳進她腦海。"])
        res = run(rows, rows, "manuscript", ["feature_index", "relation_paths", "bible_ledger"], bible_rules=rules)
        self.assertIn("bible_ledger", res["sources"])
        slots = {t["slot"] for t in res["trace"]}
        self.assertIn("bible_contact", slots)


class LabelScoringShape(unittest.TestCase):
    def test_module_exposes_scoring(self):
        from diaolong_pkg import label_score
        self.assertEqual(label_score.LABELS, ("C", "S", "U"))
        self.assertTrue(callable(label_score.score_labels))


class GenericLightWords(unittest.TestCase):
    def test_light_and_barrier_lists_keep_generic_synonyms(self):
        # 星光 and 門縫 are generic light/opening words. Removing them was measured to add reviews, not recall.
        self.assertTrue(relation_paths.LIGHT_RE.search("月光"))
        self.assertTrue(relation_paths.BARRIER_RE.search("窗縫"))
        self.assertTrue(relation_paths.BARRIER_RE.search("縫隙"))


if __name__ == "__main__":
    unittest.main()
