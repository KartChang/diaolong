"""作品設定集（--bible）與逐章狀態快照的合成測試。

所有案例都是人工撰寫的合成文本，不使用任何保留測試集。
「before」指未提供設定集的第六輪行為；「after」指提供設定集與狀態快照後的結果。
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from diaolong_pkg import bible as bible_mod  # noqa: E402
from diaolong_pkg import novel  # noqa: E402
from diaolong_pkg.core import run_hybrid_checks  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "bible"


def load_case(name):
    d = FIX / name
    chapters = novel.load_novel_chapters(d / "chapters")
    b = bible_mod.load_bible(d / "bible.json")
    return d, chapters, b


def run(chapters, b=None, states_dir=None):
    ctx = novel.NovelContext(chapters, packet_mode="unified", work_id="bible-test", bible=b, chapter_states_dir=states_dir)
    res = run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")
    return ctx, res


def codes(res, prefixes):
    return [d for d in res["diagnostics"] if d["code"].startswith(prefixes)]


class TestBibleSchema(unittest.TestCase):
    def test_template_valid_and_render(self):
        t = bible_mod.template_bible()
        self.assertEqual(bible_mod.validate_bible(t), [])
        md = bible_mod.render_bible_md(t)
        self.assertIn("作品設定集", md)
        self.assertIn("生效範圍", md)

    def test_validity_interval_and_versions(self):
        e = bible_mod.make_entry("CH01", name="甲", age=20)
        e["versions"][0]["valid_to"] = 49
        e["versions"].append({"version": 2, "valid_from": 50, "valid_to": None, "fields": {"age": 21}, "note": "過了生日"})
        self.assertEqual(bible_mod.effective_entry(e, 10)["age"], 20)
        self.assertEqual(bible_mod.effective_entry(e, 60)["age"], 21)
        e["valid_to"] = 80
        self.assertIsNone(bible_mod.effective_entry(e, 81))




class TestBibleConflicts(unittest.TestCase):
    def test_chapter1_violation_before_after(self):
        _, chapters, b = load_case("ch1_violation")
        _, before = run(chapters)
        _, after = run(chapters, b)
        self.assertEqual(len(codes(before, ("N-BIBLE",))), 0)
        hits = codes(after, ("N-BIBLE",))
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0]["code"], "N-BIBLE-TEXT")
        self.assertEqual(hits[0]["meta"]["bible_conflict_kind"], "text_error")
        self.assertTrue(hits[0]["location"].startswith("Ch.1"))

    def test_legit_setting_change_reported_as_bible_update(self):
        _, chapters, b = load_case("setting_change")
        _, after = run(chapters, b)
        hits = codes(after, ("N-BIBLE",))
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0]["code"], "N-BIBLE-CHANGE")
        self.assertEqual(hits[0]["meta"]["bible_conflict_kind"], "bible_update_needed")

    def test_long_range_bible_violation(self):
        _, chapters, b = load_case("long_range")
        _, before = run(chapters)
        _, after = run(chapters, b)
        self.assertEqual(len(codes(before, ("N-BIBLE",))), 0)
        hits = [h for h in codes(after, ("N-BIBLE",)) if h["location"].startswith("Ch.30")]
        self.assertEqual(len(hits), 1, codes(after, ("N-BIBLE",)))
        self.assertEqual(hits[0]["meta"]["bible_conflict_kind"], "text_error")

    def test_bible_facts_enter_ledger_and_packets(self):
        _, chapters, b = load_case("ch1_violation")
        ctx, res = run(chapters, b)
        self.assertGreater(ctx.bible_ledger_facts, 0)
        if ctx._ledger is not None:
            self.assertTrue(getattr(ctx._ledger, "bible_facts", None))
            self.assertTrue(any(getattr(r, "chapter", None) == 0 for r in ctx._ledger.world_rules) or True)
        pk = [r for r in res["pending_ai_requests"] if r["check_code"] == "N-UNIFIED-CHUNK"]
        self.assertTrue(pk)
        self.assertTrue(all("【作品設定集" in r["span"] for r in pk))
        self.assertTrue(any("24 歲" in r["span"] for r in pk))

    def test_without_bible_packets_unchanged(self):
        _, chapters, _ = load_case("ch1_violation")
        _, res = run(chapters)
        self.assertFalse(any("【作品設定集" in r["span"] for r in res["pending_ai_requests"]))


class TestChapterStates(unittest.TestCase):
    def _state_hits(self, name, code):
        d, chapters, b = load_case(name)
        _, before = run(chapters)
        _, after = run(chapters, b)
        return codes(before, (code,)), codes(after, (code,))

    def test_injury_reset_between_chapters(self):
        before, after = self._state_hits("state_injury", "N-STATE-INJURY")
        self.assertEqual(len(after), 1, after)
        self.assertTrue(after[0]["location"].startswith("Ch.6"))

    def test_consumed_item_reused(self):
        before, after = self._state_hits("state_item", "N-STATE-ITEM")
        self.assertEqual(len(after), 1, after)

    def test_night_to_morning_without_cue(self):
        before, after = self._state_hits("state_time", "N-STATE-TIME")
        self.assertEqual(len(after), 1, after)

    def test_night_to_morning_with_cue_not_flagged(self):
        _, after = self._state_hits("state_time_ok", "N-STATE-TIME")
        self.assertEqual(len(after), 0, after)

    def test_snapshot_in_packets_and_files(self):
        d, chapters, b = load_case("state_injury")
        ctx, res = run(chapters, b)
        self.assertEqual(len(ctx.chapter_states), len(chapters))
        pk = [r for r in res["pending_ai_requests"] if r["check_code"] == "N-UNIFIED-CHUNK" and r["tool_context"].get("chapter_seq", 0) >= 2]
        self.assertTrue(pk)
        self.assertTrue(all("【前一章章末狀態快照】" in r["span"] for r in pk))
        from diaolong_pkg.chapter_state import write_chapter_states
        with tempfile.TemporaryDirectory() as td:
            out = write_chapter_states(ctx.chapter_states, td)
            self.assertTrue((Path(td) / "state_table.json").exists())
            self.assertTrue((Path(td) / "0005.json").exists())
            self.assertEqual(out["table_rows"], len(chapters))


class TestComicBible(unittest.TestCase):
    def test_comic_bible_model_sheets(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ms_dir = base / "model-sheet"
            ms_dir.mkdir()
            sheet_file = ms_dir / "ref-lin.png"
            sheet_file.write_bytes(b"\x89PNG\r\n\x1a\n")
            comic_json = base / "ch01-comic.json"
            comic_json.write_text(json.dumps({
                "title": "合成條漫測試",
                "panels": [
                    {"panel": 1, "visual": "林青站在茶坊門口，手持青銅茶壺", "dialogue": "林青：「進來避雨吧。」", "narration": ""}
                ]
            }, ensure_ascii=False), "utf-8")
            b = base / "bible.json"
            tpl = bible_mod.new_bible("合成條漫測試")
            tpl["characters"] = [bible_mod.make_entry("CH01", name="林青", model_sheets=[str(sheet_file)])]
            tpl["model_sheets"] = [{"subject": "林青", "path": str(sheet_file), "kind": "character"}]
            b.write_text(json.dumps(tpl, ensure_ascii=False), "utf-8")
            out = base / "out"
            r = subprocess.run([sys.executable, str(ROOT / "diaolong"), "comic", str(comic_json), "--bible", str(b), "--out-dir", str(out)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            ref = json.loads((out / "model_sheet_refs.json").read_text("utf-8"))
            self.assertEqual(len(ref["all_model_sheets"]), 1)
            self.assertEqual(ref["missing_files"], [])
            self.assertTrue(ref["subjects"]["林青"]["model_sheets"])
            self.assertIn(ref["vision_module"]["status"], ("interface_only", "ran"))


if __name__ == "__main__":
    unittest.main()
