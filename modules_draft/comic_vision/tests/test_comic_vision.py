"""comic_vision 的回歸測試。使用 tests/fixtures/comic 裡的合成成品圖，不依賴網路。

執行：
  python -m unittest discover -s modules_draft/comic_vision/tests -p 'test_*.py'
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))
FIXTURE = REPO / "tests" / "fixtures" / "comic"
PANELS = FIXTURE / "panels"


class ComicVisionTests(unittest.TestCase):
    def test_layout_checks_run_on_every_panel(self):
        from comic_vision import lettering
        for pn in ("p01", "p02", "p03", "p04"):
            issues, cands, lay = lettering.layout_checks(PANELS / f"{pn}.jpg", pn)
            self.assertIsInstance(issues, list)
            self.assertIsInstance(cands, list)
            self.assertIn("boxes", lay)
            self.assertGreater(len(lay["boxes"]), 0, f"{pn} 應該偵測到文字框")

    def test_lettering_layout_finds_text_lines(self):
        from comic_vision import lettering
        lay = lettering.lettering_layout(PANELS / "p01.jpg")
        lines = [ln for box in lay["boxes"] for ln in box["lines"]]
        self.assertGreaterEqual(len(lines), 1, "第一格的文字框應該偵測到文字行")

    def test_art_text_checks_return_lists(self):
        from comic_vision import lettering
        path = PANELS / "p02.jpg"
        lay = lettering.lettering_layout(path)
        issues, cands, records = lettering.art_text_checks(path, "p02", 2, lay)
        for value in (issues, cands, records):
            self.assertIsInstance(value, list)

    def test_analyze_writes_two_sheets_and_limits_images(self):
        from comic_vision import analyze_comic
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "vision"
            r = analyze_comic(PANELS, script_path=FIXTURE / "comic-script.json",
                              out_dir=out, use_tesseract=False)
            kinds = [p["kind"] for p in r["packets"]]
            self.assertIn("contact_sheet", kinds)
            self.assertIn("detail_sheet", kinds)
            self.assertTrue((out / "detail-sheet.jpg").exists())
            self.assertTrue((out / "contact-sheet.jpg").exists())
            self.assertLess(r["cost"]["images_sent_if_all_packets_judged"], r["cost"]["panels"])


if __name__ == "__main__":
    unittest.main()
