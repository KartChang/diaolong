"""雕龍 0.16.0-dev 單元測試：6 項新規則（各 3 變體：正例／負例／近失）、誤報修正、純內容雜湊、精簡審稿封包與控制組比對工具。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from diaolong_pkg import __version__
from diaolong_pkg import continuity_v15 as cv15
from diaolong_pkg import continuity_v16 as cv16
from diaolong_pkg.compare import compare_findings_to_report, parse_panel_findings, render_compare_md
from diaolong_pkg.novel import NovelContext
from diaolong_pkg.review_packet import build_review_packet, render_review_packet_md, write_review_packet


def _ctx(texts, bible=None):
    chapters = []
    for i, t in enumerate(texts, start=1):
        paras = [p.strip() for p in t.strip().split("\n\n") if p.strip()]
        chapters.append({"seq": i, "title": f"第{i}章", "paragraphs": paras})
    return NovelContext(chapters, bible=bible)


def _codes(diags, code):
    return [d for d in diags if d.code == code]


class CanonicalHashTests(unittest.TestCase):
    def test_same_content_same_hash_despite_volatile_metadata(self):
        a = {"created_at": "2027-01-01T00:00:00Z", "run_id": "r1", "chapters": [{"seq": 1, "text": "早安\r\n世界"}]}
        b = {"created_at": "2027-01-02T12:34:56Z", "run_id": "r2", "chapters": [{"text": "早安\n世界", "seq": 1}]}
        self.assertEqual(cv16.canonical_content_hash(a), cv16.canonical_content_hash(b))

    def test_one_char_change_changes_hash(self):
        a = {"chapters": [{"seq": 1, "text": "屋後有一口井。"}]}
        b = {"chapters": [{"seq": 1, "text": "屋後有兩口井。"}]}
        self.assertNotEqual(cv16.canonical_content_hash(a), cv16.canonical_content_hash(b))

    def test_archive_vs_ai_payload_split(self):
        arch = {"created_at": "now", "span": "甲" * 2000, "location": "Ch.1 P.1"}
        a_out, ai_out, h = cv16.split_archive_and_ai_payload(arch, max_span_chars=100)
        self.assertEqual(len(a_out["span"]), 2000)
        self.assertLessEqual(len(ai_out["span"]), 101)
        self.assertEqual(h, cv16.canonical_content_hash(arch))


class ShichenArithTests(unittest.TestCase):
    def test_positive_mismatch_flagged(self):
        # 午初(11:00) -> 申末(17:00) = 3 時辰，卻寫「近兩個時辰」
        ctx = _ctx(["午初離城，沿著官道走了近兩個時辰，申末時分終於抵達驛站。"])
        self.assertEqual(len(_codes(cv16.check_shichen_arith(ctx), "N-SHICHEN-ARITH")), 1)

    def test_negative_consistent_ok(self):
        # 未初(13:00) -> 申末酉初(17:00) = 2 時辰，寫「近兩個時辰」合理
        ctx = _ctx(["未初啟程往西進山，走了近兩個時辰，申末酉初終於看見山門。"])
        self.assertEqual(_codes(cv16.check_shichen_arith(ctx), "N-SHICHEN-ARITH"), [])

    def test_nearmiss_half_shichen_short_or_over_flagged(self):
        # 卯正(6:00) -> 巳初(9:00) = 1.5 時辰，卻寫「近兩個時辰」
        ctx = _ctx(["卯正時分背起行囊出門。\n\n走了近兩個時辰，巳初時分才到渡口。"])
        self.assertEqual(len(_codes(cv16.check_shichen_arith(ctx), "N-SHICHEN-ARITH")), 1)


class DayGapTests(unittest.TestCase):
    def test_positive_morning_to_dusk_without_bridge_flagged(self):
        ctx = _ctx(["今早阿明在院裡劈柴。\n\n送走鄰居後，天色已經擦黑。"])
        self.assertEqual(len(_codes(cv16.check_day_gap(ctx), "N-DAY-GAP")), 1)

    def test_negative_with_afternoon_bridge_ok(self):
        ctx = _ctx(["今早阿明在院裡劈柴。\n\n吃過午飯，他又忙活了大半天，直到日頭偏西才歇下。\n\n送走鄰居後，天色已經擦黑。"])
        self.assertEqual(_codes(cv16.check_day_gap(ctx), "N-DAY-GAP"), [])

    def test_nearmiss_hypothetical_not_flagged(self):
        ctx = _ctx(["今早阿明在院裡劈柴。\n\n他心想要是天色已經擦黑還沒收完柴火就糟了。"])
        self.assertEqual(_codes(cv16.check_day_gap(ctx), "N-DAY-GAP"), [])


class ObjectLedgerTests(unittest.TestCase):
    def test_positive_lighting_and_vanished_tool_flagged(self):
        ctx = _ctx([
            "他點亮桌上的油燈，把帳本攤開細看。\n\n看完後，他吹熄燭火上床睡覺。",
        ])
        self.assertEqual(len(_codes(cv16.check_object_ledger(ctx), "N-OBJ-LEDGER")), 1)

    def test_negative_consistent_lighting_ok(self):
        ctx = _ctx([
            "他點亮桌上的油燈，把帳本攤開細看。\n\n看完後，他吹熄油燈上床睡覺。",
        ])
        self.assertEqual(_codes(cv16.check_object_ledger(ctx), "N-OBJ-LEDGER"), [])

    def test_nearmiss_empty_room_vs_furniture_flagged(self):
        ctx = _ctx([
            "他推開門巡了一眼，中間是空蕩蕩的堂屋，屋頂還算完整。",
            "次日清晨，他在堂屋的方桌旁坐下喝茶。",
        ])
        diags = _codes(cv16.check_object_ledger(ctx), "N-OBJ-LEDGER")
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].meta.get("kind"), "empty_room_furniture")


class PerceptionCondTests(unittest.TestCase):
    def test_positive_color_under_darkness_flagged(self):
        ctx = _ctx([
            "星光微弱，照得院外只剩一片灰黑輪廓，分不清顏色。\n\n前頭那名漢子身穿深藍短打，手托青銅羅盤。",
        ])
        self.assertEqual(len(_codes(cv16.check_perception_conditions(ctx), "N-PERCEPT-COND")), 1)

    def test_negative_after_lantern_expiry_ok(self):
        ctx = _ctx([
            "外頭漆黑一片，什麼也看不清。\n\n她提燈走近，燈光一照，看清那件深藍短打的衣角。",
        ])
        self.assertEqual(_codes(cv16.check_perception_conditions(ctx), "N-PERCEPT-COND"), [])

    def test_nearmiss_far_roof_micro_detail_flagged(self):
        ctx = _ctx([
            "他抬頭望向遠處屋脊，看見那隻黑貓的後爪在青瓦上滑了半寸。",
        ])
        self.assertEqual(len(_codes(cv16.check_perception_conditions(ctx), "N-PERCEPT-COND")), 1)


class RuleLedgerTests(unittest.TestCase):
    def test_positive_telepathy_without_touch_flagged(self):
        ctx = _ctx([
            "他發現只要皮膚直接相貼，就能聽見對方的心聲，平靜時卻只剩微弱雜音。\n\n隔著半張桌子，他忽然聽見『這傢伙真難纏，得趕緊溜。』",
        ])
        self.assertEqual(len(_codes(cv16.check_rule_ledger(ctx), "N-RULE-LEDGER")), 1)

    def test_negative_telepathy_with_touch_ok(self):
        ctx = _ctx([
            "他發現只要皮膚直接相貼，就能聽見對方的心聲。\n\n他伸手按住對方肩膀，立刻聽見『別碰我，好痛！』",
        ])
        self.assertEqual(_codes(cv16.check_rule_ledger(ctx), "N-RULE-LEDGER"), [])

    def test_nearmiss_inaudible_object_overload_excused_vs_unexcused(self):
        bad = _ctx(["這顆銅鈴刻著古怪符紋，人耳聽不見。\n\n片刻後，銅鈴忽然發出「嗡」的一聲尖響。"])
        good = _ctx(["這顆銅鈴刻著古怪符紋，人耳聽不見。\n\n片刻後，共鳴過載，銅鈴頭一回發出「嗡」的一聲異響，連人耳都聽見了。"])
        self.assertEqual(len(_codes(cv16.check_rule_ledger(bad), "N-RULE-LEDGER")), 1)
        self.assertEqual(_codes(cv16.check_rule_ledger(good), "N-RULE-LEDGER"), [])


class TermProvenanceTests(unittest.TestCase):
    def test_positive_unsourced_term_flagged(self):
        ctx = _ctx(["她低頭一看，這是一道專抽本源的玄陰殘鎖。"])
        self.assertEqual(len(_codes(cv16.check_term_provenance(ctx), "N-KNOW-TERM")), 1)

    def test_negative_with_sight_or_hedge_ok(self):
        ctx = _ctx(["她想起昨日在客棧見過的那道玄陰殘鎖，心裡有了底。"])
        self.assertEqual(_codes(cv16.check_term_provenance(ctx), "N-KNOW-TERM"), [])

    def test_nearmiss_unexplained_title_in_dialogue_flagged(self):
        ctx = _ctx(["婦人迎面問：「姑娘，妳可是剛搬來的新東家？」"])
        self.assertEqual(len(_codes(cv16.check_term_provenance(ctx), "N-KNOW-TERM")), 1)


class FalsePositiveFixTests(unittest.TestCase):
    def test_reltime_honors_chapter_start_day_marker(self):
        texts = [
            "第一日傍晚，林青在院裡翻土。",
            "熬過一夜暴雨，第二日五更天雨勢終於歇了。\n\n林青起床看著院裡昨日翻好的泥土。",
        ]
        self.assertEqual(_codes(cv15.check_reltime_day(_ctx(texts)), "N-RELTIME-DAY"), [])

    def test_reveal_early_skips_hedged_question(self):
        self.assertEqual(cv15.classify_assertion("這件事究竟是意外，還是有人刻意安排？"), "推測")
        self.assertEqual(cv15.classify_assertion("他心想，也許這就是真相。"), "推測")
        self.assertEqual(cv15.classify_assertion("真相清清楚楚，根本不是意外。"), "斷言")


class ReviewPacketAndCompareTests(unittest.TestCase):
    def test_review_packet_and_compare_end_to_end(self):
        ctx = _ctx([
            "第一日午初離城，走了近兩個時辰，申末才到驛站。\n\n他點亮油燈看信，最後吹熄燭火睡下。",
        ])
        diags = [d.to_dict() for d in (cv16.check_shichen_arith(ctx) + cv16.check_object_ledger(ctx))]
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            info = write_review_packet(ctx, diags, out, work_title="測試作品")
            self.assertTrue((out / "review_packet.md").exists())
            self.assertTrue((out / "review_packet.json").exists())
            self.assertEqual(info["issue_count"], 2)

            # Write lint.json and panel findings (JSON + MD) and run compare
            (out / "lint.json").write_text(json.dumps({"reported_issues": diags}, ensure_ascii=False), "utf-8")
            f_md = out / "panel.md"
            f_md.write_text(
                "- [H1] ch1 「午初離城」時辰算術不合，午初加兩個時辰不是申末\n"
                "- [H2] ch1 油燈點亮卻吹熄燭火\n"
                "- [H3] ch1 角色衣服顏色從藍變紅\n",
                "utf-8",
            )
            findings = parse_panel_findings(f_md)
            self.assertEqual(len(findings), 3)
            cmp_res = compare_findings_to_report(findings, out)
            self.assertEqual(cmp_res["caught_count"], 2)
            self.assertEqual(cmp_res["missed_count"], 1)
            self.assertAlmostEqual(cmp_res["recall"], 2 / 3, places=3)
            self.assertIn("66.7%", render_compare_md(cmp_res))

    def test_version_bumped(self):
        self.assertEqual(__version__, "0.16.0-dev")


if __name__ == "__main__":
    unittest.main()
