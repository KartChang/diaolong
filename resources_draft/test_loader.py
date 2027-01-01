# -*- coding: utf-8 -*-
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

try:
    from .loader import Resources, ResourceError, load_resources, split_sentences, RESOURCE_LISTS
except ImportError:
    from loader import Resources, ResourceError, load_resources, split_sentences, RESOURCE_LISTS

ROOT = Path(__file__).resolve().parent


class LoaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load_resources()

    def cats(self, text, **kw):
        return [f["category"] for f in self.r.scan(text, **kw)]

    def copied(self):
        return json.loads(json.dumps(self.r.data, ensure_ascii=False))

    def test_minimum_counts_and_categories(self):
        self.assertGreaterEqual(len(self.r.nouns), 600)
        self.assertGreaterEqual(len(self.r.data["synonym_dup"]["pairs"]), 300)
        cats = {e["category"] for e in self.r.nouns.values()}
        self.assertTrue({"物品", "食物", "建築", "光源", "武器", "動物", "身體"} <= cats)

    def test_all_lists_have_sources(self):
        for name, fields in RESOURCE_LISTS.items():
            d = self.r.data[name]
            for field in fields:
                with self.subTest(name=name, field=field):
                    self.assertTrue(d["list_sources"][field])
                    for s in d["list_sources"][field]:
                        self.assertRegex(d["sources"][s], r"^https://")

    def test_classifier_lookup(self):
        self.assertIn("匹", self.r.classifiers_for("馬"))
        self.assertIn("盞", self.r.classifiers_for("油燈"))
        self.assertEqual(self.r.classifiers_for("不存在的名詞"), [])

    def test_known_wrong_and_correct_classifiers(self):
        self.assertIn("measure_words", self.cats("院中有一張馬。", include_references=False))
        self.assertNotIn("measure_words", self.cats("院中有一匹馬。", include_references=False))
        self.assertNotIn("measure_words", self.cats("院中有一群馬。", include_references=False))

    def test_modified_classifier(self):
        self.assertIn("measure_words", self.cats("院中有一張白色的馬。", include_references=False))

    def test_strict_classifier_mode(self):
        text = "桌上有一面蘋果。"
        self.assertNotIn("measure_words", self.cats(text, include_references=False))
        self.assertIn("measure_words", self.cats(text, include_references=False, strict_classifiers=True))

    def test_known_pairs_consistent(self):
        for e in self.r.data["measure_words"]["known_wrong"]:
            self.assertNotIn(e["classifier"], self.r.classifiers_for(e["noun"]))

    def test_redundancy_within_sentence(self):
        self.assertIn("synonym_dup", self.cats("他向我道謝，謝過了我的幫助。", include_references=False))
        self.assertNotIn("synonym_dup", self.cats("他向我道謝。第二天又謝過了鄰居。", include_references=False))

    def test_fixed_redundancy(self):
        self.assertIn("synonym_dup", self.cats("大約三天左右。", include_references=False))
        self.assertNotIn("synonym_dup", self.cats("大約三天。", include_references=False))

    def test_connective_examples(self):
        import re
        for e in self.r.data["connective_misuse"]["patterns"]:
            with self.subTest(rule=e["id"]):
                self.assertIsNotNone(re.search(e["regex"], e["examples"]["bad"]))
                self.assertIsNone(re.search(e["regex"], e["examples"]["good"]))

    def test_connective_scan(self):
        self.assertIn("connective_misuse", self.cats("雖然下雨，所以我出門。", include_references=False))
        self.assertNotIn("connective_misuse", self.cats("雖然下雨，但是我出門。", include_references=False))

    def test_reference_ambiguity(self):
        bad = self.r.scan("桌上有木箱和布袋，裡頭是空的。")
        good = self.r.scan("桌上有木箱，裡頭是空的。")
        self.assertTrue(any(f["rule"] == "container_location" for f in bad))
        self.assertFalse(any(f["rule"] == "container_location" for f in good))

    def test_named_people(self):
        text = "阿明遇見阿德，他笑了。"
        flags = self.r.scan(text, names={"阿明": "male", "阿德": "male"})
        self.assertTrue(any(f["rule"] == "male_pronoun" and len(f["candidates"]) == 2 for f in flags))
        clear = self.r.scan("阿明走進院子，他笑了。", names={"阿明": "male"})
        self.assertFalse(any(f["rule"] == "male_pronoun" for f in clear))

    def test_lexical_exclusion(self):
        flags = self.r.scan("其他人拿著吉他。")
        self.assertFalse(any(f["category"] == "reference_ambiguity" for f in flags))

    def test_typos_and_simplified(self):
        self.assertEqual(
            {"typos", "simplified"} & set(self.cats("他们看見車馬穿流不息。", include_references=False)),
            {"typos", "simplified"})
        self.assertIn("conversion_errors", self.cats("皇後走了進來。", include_references=False))

    def test_valid_traditional_words(self):
        self.assertEqual(self.r.scan("皇后在後面整理頭髮，台灣的天氣很好。", include_references=False), [])

    def test_longest_typo_has_priority(self):
        flags = self.r.scan("頭上戴著一頂帽子，发型很奇怪。", include_references=False)
        flags2 = self.r.scan("裡面很暗。", include_references=False)
        self.assertEqual(flags2, [])
        hits = self.r.scan("里面很暗。", include_references=False)
        self.assertEqual([f["text"] for f in hits], ["里面"])

    def test_de_particles(self):
        self.assertIn("de_particles", self.cats("她累的站不起來。", include_references=False))
        self.assertNotIn("de_particles", self.cats("她累得站不起來。", include_references=False))

    def test_offsets_and_filter(self):
        text = "第一句。\n他们己經來了！"
        flags = self.r.scan(text)
        self.assertTrue(flags)
        for f in flags:
            self.assertEqual(text[f["start"]:f["end"]], f["text"])
        high = self.r.scan(text, min_confidence="high")
        self.assertTrue(all(f["confidence"] == "high" for f in high))

    def test_empty_and_invalid_input(self):
        self.assertEqual(self.r.scan(""), [])
        self.assertEqual(split_sentences("\n"), [])
        with self.assertRaises(TypeError):
            self.r.scan(None)
        with self.assertRaises(ValueError):
            self.r.scan("文字", min_confidence="unknown")

    def test_invalid_resources(self):
        d = self.copied()
        d["connective_misuse"]["patterns"][0]["regex"] = "["
        with self.assertRaises(ResourceError):
            Resources(d)
        d = self.copied()
        d["synonym_dup"]["fixed_patterns"][0]["regex"] = ".*"
        with self.assertRaises(ResourceError):
            Resources(d)
        d = self.copied()
        del d["measure_words"]["list_sources"]["nouns"]
        with self.assertRaises(ResourceError):
            Resources(d)

    def test_missing_and_corrupt_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ResourceError):
                load_resources(tmp)
            (Path(tmp) / "measure_words.json").write_text("{", encoding="utf-8")
            with self.assertRaises(ResourceError):
                load_resources(tmp)

    def test_fixed_cases_unchanged_shape(self):
        data = json.loads((ROOT / "selftest_cases.json").read_text(encoding="utf-8"))
        cases = data["cases"]
        self.assertEqual(len(cases), 40)
        self.assertEqual(len({c["id"] for c in cases}), 40)
        self.assertEqual(sum(c["expected_flag"] for c in cases), 20)


if __name__ == "__main__":
    unittest.main()
