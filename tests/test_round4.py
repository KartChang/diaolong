"""Round 4: feature index, evidence packs, relation checks. Synthetic sentences only, no novel text."""
from __future__ import annotations

import unittest

from diaolong_pkg.evidence_packs import local_context, long_range, make_packs
from diaolong_pkg.feature_index import extract_records, nominate_appellation_conflicts
from diaolong_pkg.relation_checks import (apply_budgets, compare_counts, compare_relation, compare_strings, route)


def S(rows):
    out = []
    per = {}
    for ch, para, text in rows:
        per[ch] = per.get(ch, 0) + 1
        out.append({"sid": f"C{ch:02d}.S{per[ch]:02d}", "chapter": ch, "para": para, "text": text})
    return out


class FeatureIndexTests(unittest.TestCase):
    def test_appellation_differs_from_inscription_same_object(self):
        s = S([(1, 1, "碑身正中深刻著「甲乙」二字。"), (3, 2, "她望向那座藏著「丙丁」古碑的山谷。")])
        recs = extract_records(s)
        noms = nominate_appellation_conflicts(recs, "writing")
        self.assertEqual([n["sid"] for n in noms], ["C03.S01"])
        self.assertTrue(noms[0]["different_inscription_same_family"])

    def test_same_object_different_names_no_nomination_when_strings_match(self):
        s = S([(1, 1, "碑身正中深刻著「甲乙」二字。"), (3, 2, "她望向那座藏著「甲乙」古碑的山谷。")])
        noms = nominate_appellation_conflicts(extract_records(s), "writing")
        self.assertEqual(noms, [])

    def test_different_objects_same_wording_not_same_family(self):
        s = S([(1, 1, "木牌正面刻著「丙丁」二字。"), (3, 2, "她望向那座藏著「丙丁」古碑的山谷。")])
        noms = nominate_appellation_conflicts(extract_records(s), "writing")
        # the plaque carries the same string, but it is a different object family, so no stele conflict is proposed
        self.assertFalse(any(n["different_inscription_same_family"] for n in noms))

    def test_explicit_recarving_recorded(self):
        s = S([(1, 1, "碑身正中深刻著「甲乙」二字。"), (2, 1, "石匠把碑面改刻成「丙丁」。"), (3, 2, "她望向那座藏著「丙丁」古碑的山谷。")])
        recs = extract_records(s)
        self.assertIn("recarved", [r["attribute"] for r in recs])

    def test_writing_mode_ignores_later_chapters(self):
        s = S([(1, 1, "她望向那座藏著「丙丁」古碑的山谷。"), (3, 2, "碑身正中深刻著「甲乙」二字。")])
        self.assertEqual(nominate_appellation_conflicts(extract_records(s), "writing"), [])
        self.assertEqual(len(nominate_appellation_conflicts(extract_records(s), "manuscript")), 1)

    def test_uncertain_links_kept_unmerged(self):
        s = S([(1, 1, "山腳有一塊斷碑。"), (1, 2, "坡上也有一塊殘碑。"), (1, 3, "碑身正中深刻著「甲乙」二字。")])
        recs = [r for r in extract_records(s) if r["attribute"] == "inscription"]
        self.assertEqual(recs[0]["link_status"], "ambiguous")
        self.assertGreater(len(recs[0]["entity_candidates"]), 1)


class EvidencePackTests(unittest.TestCase):
    def setUp(self):
        self.s = S([(2, 1, "第一段。"), (2, 2, "第二段。"), (2, 3, "第三段。"), (2, 4, "候選段前句。"), (2, 4, "候選句。"), (2, 5, "後段。")])

    def test_local_context_two_preceding_paragraphs(self):
        sid = next(x["sid"] for x in self.s if x["text"] == "候選句。")
        ctx = local_context(self.s, sid)
        paras = sorted({x["para"] for x in ctx})
        self.assertEqual(paras, [2, 3, 4])
        self.assertIn("候選段前句。", [x["text"] for x in ctx])

    def test_packs_keep_candidate_whole(self):
        cand = "候選句很長" * 5
        ev = [{"sid": f"E{i}", "text": "證據" * 20} for i in range(6)]
        packs = make_packs(cand, ev, lambda t: len(t), budget=120)
        self.assertGreater(len(packs), 1)
        for p in packs:
            self.assertEqual(p["candidate"], cand)
        seen = [e["sid"] for p in packs for e in p["evidence"]]
        self.assertEqual(seen, [e["sid"] for e in ev])

    def test_long_range_separate_kinds(self):
        s = S([(1, 1, "碑上刻著舊字。"), (2, 1, "後來碑文變成新字。"), (3, 1, "除非重新刻過，否則不變。"), (4, 1, "候選。")])
        out = long_range(s, "C04.S01", lambda x: True, mode="writing")
        self.assertEqual(set(out), {"setting", "state_change", "release"})
        self.assertTrue(out["setting"] and out["state_change"] and out["release"])


class RelationCheckTests(unittest.TestCase):
    def test_missing_dimension_recorded(self):
        r = compare_relation({"object": "碑", "attribute": "碑文"}, {"object": "碑", "attribute": "稱呼"})
        self.assertIn("time", r["missing"])
        self.assertIn("attribute", r["different"])

    def test_counts(self):
        self.assertEqual(compare_counts("桌上有三塊餅。", "桌上有五塊餅。")["status"], "different")
        self.assertEqual(compare_counts("桌上有三塊餅。", "桌上有三塊餅。")["status"], "same")
        self.assertEqual(compare_strings("甲乙", "甲乙"), "same")

    def test_high_risk_S_not_dropped(self):
        r = route("S", high_risk=True, specific_risk=True, supporting_sentence="某句")
        self.assertEqual(r["action"], "review")

    def test_S_without_support_becomes_U(self):
        r = route("S", high_risk=False, specific_risk=False)
        self.assertEqual(r["pred"], "U")
        self.assertEqual(r["action"], "quiet")

    def test_U_without_risk_quiet(self):
        self.assertEqual(route("U", high_risk=False, specific_risk=False)["action"], "quiet")

    def test_separate_budgets(self):
        items = [{"action": "alert"}, {"action": "alert"}, {"action": "review"}, {"action": "review"}]
        out = apply_budgets(items, alert_budget=1, review_budget=2)
        self.assertEqual([x["action"] for x in out], ["alert", "quiet", "review", "review"])


if __name__ == "__main__":
    unittest.main()
