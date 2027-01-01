"""雕龍 v17 M2：句級事實抽取與四大結構化帳本單元測試（每帳本含正例／負例／近失）。"""
from __future__ import annotations

import unittest

from diaolong_pkg import fact_ledgers_v17 as fl17
from diaolong_pkg.novel import NovelContext


def _ctx(texts, bible=None):
    chapters = []
    for i, t in enumerate(texts, start=1):
        paras = [p.strip() for p in t.strip().split("\n\n") if p.strip()]
        chapters.append({"seq": i, "title": f"第{i}章", "paragraphs": paras})
    return NovelContext(chapters, bible=bible)


def _codes(diags, code):
    return [d for d in diags if d.code == code]


class ObjectLedgerV17Tests(unittest.TestCase):
    def test_room_inventory_conflict_positive_and_negative(self):
        bad = _ctx([
            "她巡了一遍屋子，東邊是擺著木床與舊衣櫃的東廂房。",
            "入夜後，她在東廂房點亮油燈。\n\n她在木桌前坐下翻看舊信。",
        ])
        good = _ctx([
            "她巡了一遍屋子，東邊是擺著木床、木桌與舊衣櫃的東廂房。",
            "入夜後，她在東廂房點亮油燈。\n\n她在木桌前坐下翻看舊信。",
        ])
        self.assertEqual(len(_codes(fl17.check_ledger_object(bad), "N-LEDGER-OBJ")), 1)
        self.assertEqual(_codes(fl17.check_ledger_object(good), "N-LEDGER-OBJ"), [])

    def test_kit_inventory_missing_item_vs_compound_known_items(self):
        bad = _ctx([
            "她打開舊藤藥箱——上層放著火摺子、自配的金瘡散與清毒散。",
            "她趕緊從藤藥箱取出清涼止血散與溫水替傷患沖洗。",
        ])
        good = _ctx([
            "她打開舊藤藥箱——上層放著火摺子、自配的金瘡散與清毒散。",
            "她趕緊從藤藥箱取出清毒散與金瘡散替傷患上藥。",
        ])
        self.assertEqual(len(_codes(fl17.check_ledger_object(bad), "N-LEDGER-OBJ")), 2)
        self.assertEqual(_codes(fl17.check_ledger_object(good), "N-LEDGER-OBJ"), [])

    def test_dried_vs_fresh_and_carry_mismatch(self):
        bad = _ctx([
            "她背起裝著昨日陰乾的車前草與黃精的竹簍進城。\n\n掌櫃見她簍裡的車前草品相鮮嫩，爽快付了銀子。",
        ])
        self.assertEqual(len(_codes(fl17.check_ledger_object(bad), "N-LEDGER-OBJ")), 1)


class PerceptionModalityLedgerV17Tests(unittest.TestCase):
    def test_qi_sensing_rendered_as_visual_color_flagged(self):
        bad = _ctx(["她凝神細探。只見小狐心脈外緣纏著一道暗黑紋路。"])
        good = _ctx(["她凝神細探。在感知中，小狐心脈外緣彷彿纏著一股冰冷死氣。"])
        self.assertEqual(len(_codes(fl17.check_ledger_perception(bad), "N-LEDGER-PERCEPT")), 1)
        self.assertEqual(_codes(fl17.check_ledger_perception(good), "N-LEDGER-PERCEPT"), [])

    def test_darkness_ground_detail_flagged(self):
        bad = _ctx(["星光微弱，只剩一片灰黑輪廓，分不清顏色。\n\n他衝上前把濕土踏得一片狼藉。"])
        self.assertEqual(len(_codes(fl17.check_ledger_perception(bad), "N-LEDGER-PERCEPT")), 1)


class KnowledgePOVLedgerV17Tests(unittest.TestCase):
    def test_pov_mind_entry_positive_and_hedged_negative(self):
        bad = _ctx([
            "林青在院裡熬藥。林青抬頭看見周大嬸跑進來。\n\n周大嬸急得滿頭大汗，壓根沒顧上細看林青的眉眼。",
        ])
        good = _ctx([
            "林青在院裡熬藥。林青抬頭看見周大嬸跑進來。\n\n看樣子周大嬸急得滿頭大汗，似乎壓根沒顧上細看林青的眉眼。",
        ])
        self.assertEqual(len(_codes(fl17.check_ledger_knowledge_pov(bad), "N-LEDGER-KNOW")), 1)
        self.assertEqual(_codes(fl17.check_ledger_knowledge_pov(good), "N-LEDGER-KNOW"), [])


class BodyLimitsLedgerV17Tests(unittest.TestCase):
    def test_injured_arm_and_low_realm_limits(self):
        bad = _ctx([
            "她眼下只有引氣三層修為。夜襲中她左臂被劃出數道血口，痛得直冒冷汗。",
            "次日，她從右手掌心釋出一層薄薄的草木靈氣罩住金鈴，右手手指探向頸側死結想單手解開。",
        ])
        good = _ctx([
            "她眼下只有引氣三層修為。夜襲中她左臂被劃出數道血口，痛得直冒冷汗。",
            "次日，她借著玉佩強行運起微弱靈氣，請旁人按住鈴繩後用小刀割斷。",
        ])
        self.assertEqual(len(_codes(fl17.check_ledger_body_limits(bad), "N-LEDGER-BODY")), 2)
        self.assertEqual(_codes(fl17.check_ledger_body_limits(good), "N-LEDGER-BODY"), [])


if __name__ == "__main__":
    unittest.main()
