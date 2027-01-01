"""Round 8 unit tests: packet defects found by the round 7 blind test, plus split judging and the language pass."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from diaolong_pkg import novel  # noqa: E402
from diaolong_pkg.core import run_hybrid_checks  # noqa: E402
from diaolong_pkg.chapter_state import extract_chapter_states, snapshot_lines_for_packet, _level_for  # noqa: E402
from diaolong_pkg.style import scan_style_paragraph  # noqa: E402
from diaolong_pkg.packets import split_packets, merge_responses  # noqa: E402


def run(chaps, active=None, budget=None):
    ctx = novel.NovelContext(chaps, active_seqs=active, packet_mode="unified", work_id="r8-test")
    res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=budget, packet_mode="unified")
    return ctx, res


def ch(seq, paras, title=None, slug=None):
    ps = list(paras)
    if slug:
        ps = [f"- slug：{slug}\n- manifest seq：{seq}"] + ps
    return {"seq": seq, "chapter_title": title or f"第{seq}章", "paragraphs": ps}


class Round8Tests(unittest.TestCase):
    # 1. hard-error instruction only when the block exists; dropped-then-picked-up item not flagged
    def test_hard_instruction_dropped_when_block_empty(self):
        _, res = run([ch(1, ["五月十四日凌晨，她走進店裡。"]), ch(2, ["五月十五日凌晨，她走進店裡。"])], {2})
        req = res["pending_ai_requests"][0]
        self.assertNotIn("【程式已判定硬性錯誤（", req["span"])
        self.assertNotIn("程式已判定硬性錯誤】", req["question"])

    def test_hard_instruction_kept_when_block_present(self):
        _, res = run([ch(1, ["五月十四日凌晨一點，她在便利商店值班。"]), ch(2, ["四月十三日凌晨一點，她在便利商店值班。"])], {2})
        req = res["pending_ai_requests"][0]
        self.assertIn("【程式已判定硬性錯誤（", req["span"])
        self.assertIn("程式已判定硬性錯誤】", req["question"])


    def test_really_consumed_item_still_tracked(self):
        chaps = [ch(1, ["他吃下聚氣丹，藥力散開。"]), ch(2, ["隔天他繼續練功。"])]
        snaps = extract_chapter_states(chaps, [], [{"name": "聚氣丹", "aliases": [], "owner": ""}])
        self.assertEqual(snaps[0]["ending"]["items"]["聚氣丹"]["condition"], "consumed")

    # 2. markdown residue visible and passed straight to output
    def test_markdown_residue_visible_and_reported(self):
        chaps = [ch(1, ["第一段正文，她走進店裡。", "---", "第二段正文，她看到**警告**兩個字。"])]
        _, res = run(chaps, {1})
        span = res["pending_ai_requests"][0]["span"]
        self.assertIn("〔Markdown 殘留：單獨成段的分隔線〕---", span)
        self.assertIn("〔Markdown 殘留：粗體記號 **〕", span)
        self.assertIn("【程式格式檢查（FMT", span)
        self.assertTrue(any(d["code"] == "N-R2-MD" for d in res["reported_issues"]))
        self.assertEqual(novel._fmt_mark("＊　＊　＊"), "＊　＊　＊")

    # 3. back-reference retrieval on content words
    def test_backref_uses_content_words(self):
        terms = novel._backref_content_terms("[P11] 廟公說，那些遺跡以前都是人間渡的驛站。", [])
        self.assertNotIn("以前", terms)
        self.assertFalse(any(t.isdigit() for t in terms), terms)
        self.assertIn("驛站", terms)
        chaps = [
            ch(1, ["蘇念晴把巡邏簿翻到第一頁，上面寫著吳伯伯以前在郵局送信。", "巷口的路燈壞了三盞。"]),
            ch(2, ["她想起以前巡邏簿上記的事，吳伯伯送信的路線就寫在第一頁。", "今天的湯有點鹹。"]),
        ]
        _, res = run(chaps, {2})
        span = res["pending_ai_requests"][0]["span"]
        if "【回指前文強制查證" in span:
            block = span[span.find("【回指前文強制查證"):]
            block = block[:block.find("\n【", 3)] if "\n【" in block[3:] else block
            self.assertNotIn("路燈壞了三盞", block)
            self.assertNotIn("湯有點鹹", block)

    # 4. world rules need entity overlap and same work
    def test_world_rules_need_entity_overlap(self):
        chaps = [
            ch(1, ["大魏宗門規定：外門弟子不可私自煉製禁忌火藥。"], slug="work-a"),
            ch(2, ["蘇念晴在便利商店值班，整理貨架。"], slug="work-a"),
        ]
        _, res = run(chaps, {2})
        self.assertNotIn("禁忌火藥", res["pending_ai_requests"][0]["span"])

    def test_world_rules_do_not_cross_works(self):
        chaps = [
            ch(1, ["蘇念晴記得店裡的規定：深夜不可讓陌生人進倉庫。"], slug="work-a"),
            ch(2, ["蘇念晴在便利商店值班。"], slug="work-b"),
        ]
        ctx, res = run(chaps, {2})
        self.assertFalse(novel._same_work(ctx, 1, 2))
        self.assertNotIn("不可讓陌生人進倉庫", res["pending_ai_requests"][0]["span"])

    # 5. snapshot names, levels, low confidence
    def test_name_segmentation_drops_adverb_tails(self):
        ctx = novel.NovelContext([ch(1, ["韓冬剛把車停好。"])], packet_mode="unified")
        cleaned = novel._clean_character_names(["韓冬", "韓冬剛", "韓冬點", "從來不", "後來他"], ctx)
        self.assertEqual(cleaned, ["韓冬"])


    def test_low_confidence_fields_are_flagged_not_asserted(self):
        snaps = [{
            "chapter": 1, "source": "diaolong_extract",
            "ending": {"environment": {"place": "跑到伙房"}, "characters": {"沈青崖": {"location": "轉身往山", "clothing": "笑臉", "level": ""}}, "items": {}},
        }]
        text = snapshot_lines_for_packet(snaps, 2, "沈青崖走進伙房。")
        self.assertNotIn("位置轉身往山", text)
        self.assertIn("待確認", text)

    # 6. Taiwan terms
    def test_menu_and_other_taiwan_terms_not_flagged(self):
        def ml(t):
            return {h["term"] for h in scan_style_paragraph(t) if h["category"] == "mainland_term"}
        self.assertNotIn("菜單", ml("她笑了一聲，把菜單推給他：「我請。」"))
        self.assertIn("菜單", ml("他點開下拉菜單，選了設定。"))
        for sent, term in [("字體不大", "字體"), ("空調開得有點冷", "空調"), ("都是自己買單的", "買單"), ("殘留在線裡的紙屑", "在線"), ("牆上那根老鐵釘", "老鐵")]:
            self.assertNotIn(term, ml(sent), sent)
        self.assertIn("視頻", ml("他滑手機看視頻。"))

    # 7. full text by default, loud warning when degraded
    def test_default_budget_keeps_full_text(self):
        chaps = [ch(i, [f"第{i}章第{p}段，林遠辰沿著河岸往前走了幾步，聽見遠處傳來木船靠岸的聲響。" * 3 for p in range(1, 30)]) for i in range(1, 8)]
        _, res = run(chaps, set(range(1, 8)))
        self.assertEqual(res["hybrid_stats"]["coverage_report"]["depth_mode"], "full")
        for r in res["pending_ai_requests"]:
            self.assertEqual(r["tool_context"]["depth_mode"], "full")

    def test_cli_default_budget_is_none_and_warns_when_small(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "ch.json"
            chaps = [ch(i, [f"第{i}章第{p}段，林遠辰沿著河岸往前走了幾步，聽見遠處傳來木船靠岸的聲響。" * 3 for p in range(1, 30)]) for i in range(1, 8)]
            src.write_text(json.dumps(chaps, ensure_ascii=False), "utf-8")
            out = Path(td) / "out"
            subprocess.run([sys.executable, str(ROOT / "diaolong"), "novel", str(src), "--out-dir", str(out)], check=True, capture_output=True)
            reqs = [json.loads(l) for l in (out / "ai_requests.jsonl").read_text("utf-8").splitlines()]
            self.assertTrue(all(r["tool_context"]["depth_mode"] == "full" for r in reqs))
            out2 = Path(td) / "out2"
            proc = subprocess.run([sys.executable, str(ROOT / "diaolong"), "novel", str(src), "--out-dir", str(out2), "--token-budget", "500"], check=True, capture_output=True, text=True)
            self.assertIn("【警告】", proc.stderr)
            self.assertIn("警告", json.loads((out2 / "lint.json").read_text("utf-8"))["depth_warning"])

    # 8. split / merge, default one judge per work per <=5 chapters
    def test_split_default_per_work_five_chapters_and_merge(self):
        with tempfile.TemporaryDirectory() as td:
            reqs = []
            seq = 0
            for slug in ("work-a", "work-b"):
                for k in range(1, 8):
                    seq += 1
                    reqs.append({"request_id": f"R{seq}", "check_code": "N-UNIFIED-CHUNK", "location": f"Ch.{seq} P.1",
                                 "span": f"【章節】Ch.{seq}（《{slug}》）｜P.1–P.3\n【正文】\nP1: - slug：{slug}\nP2: 正文{seq}",
                                 "question": "q", "tool_context": {"chapter_seq": seq, "chunk_index": 1}})
            src = Path(td) / "ai_requests.jsonl"
            src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in reqs), "utf-8")
            man = split_packets(src, None, Path(td) / "groups")
            self.assertEqual(len(man["groups"]), 4)
            for g in man["groups"]:
                self.assertEqual(len(g["works"]), 1)
                self.assertLessEqual(len(g["chapters"]), 5)
                self.assertTrue((Path(td) / "groups" / g["language_pass"]).exists())
            gdir = Path(td) / "groups"
            for g in man["groups"]:
                (gdir / g["responses"]).write_text("\n".join(json.dumps({"request_id": rid, "diagnostics": []}) for rid in g["request_ids"]), "utf-8")
            merged = merge_responses(gdir)
            self.assertEqual(merged["merged_count"], len(reqs))
            self.assertTrue(merged["complete"])

    def test_explicit_split_does_not_mix_works_when_groups_suffice(self):
        with tempfile.TemporaryDirectory() as td:
            reqs = []
            seq = 0
            for slug, count in (("work-a", 5), ("work-b", 5), ("work-c", 5)):
                for k in range(count):
                    seq += 1
                    reqs.append({"request_id": f"R{seq}", "check_code": "N-UNIFIED-CHUNK", "location": f"Ch.{seq} P.1",
                                 "span": f"【章節】Ch.{seq}｜P.1\n【正文】\nP1: 正文{seq}" + ("長" * (200 if slug == "work-a" else 20)),
                                 "question": "q", "tool_context": {"chapter_seq": seq, "chunk_index": 1, "work_key": slug}})
            src = Path(td) / "ai_requests.jsonl"
            src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in reqs), "utf-8")
            man = split_packets(src, 3, Path(td) / "groups")
            self.assertEqual(len(man["groups"]), 3)
            for g in man["groups"]:
                self.assertEqual(len(g["works"]), 1)

    # steering: language section, canonical lists, flashback reminder
    def test_language_section_flashback_and_lists(self):
        chaps = [
            ch(1, ["連署名單上有三個人：王阿姨、阿霞阿姨和林太太。"]),
            ch(2, ["她想起連署名單，想起當年的事。"], title="第二章"),
        ]
        _, res = run(chaps, {2})
        req = res["pending_ai_requests"][0]
        self.assertIn("【語言專項複查", req["span"])
        self.assertIn("指代不清", req["span"])
        self.assertIn("時間指向", req["question"])
        self.assertIn("【最早出現的名單", req["span"])
        self.assertIn("王阿姨、阿霞阿姨和林太太", req["span"])

    def test_filename_identifies_work_when_text_has_no_slug(self):
        a = ch(1, ["蘇念晴記得店裡的規定：深夜不可讓陌生人進倉庫。"])
        b = ch(2, ["蘇念晴在灶前添柴。"])
        a["source_name"] = "sample-work-a_110.md"
        b["source_name"] = "sample-work-b_110.md"
        ctx, res = run([a, b], {2})
        self.assertEqual(novel._chapter_work_key(a), "sample-work-a")
        self.assertFalse(novel._same_work(ctx, 1, 2))
        self.assertNotIn("不可讓陌生人進倉庫", res["pending_ai_requests"][0]["span"])
        self.assertEqual(res["pending_ai_requests"][0]["tool_context"].get("work_key"), "sample-work-b")





if __name__ == "__main__":
    unittest.main()
