"""固定特徵清單階段的回歸測試。使用暫存的小圖，不讀盲審檔。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

NOTES = """# 鎖定設定圖說明

## 固定特徵

### 阿灶
- 自己的左耳有剪耳缺口。
- 自己的右後腿有舊傷。

### 老砂鍋
- 沒有鍋蓋，正面只有一條直向金色裂紋。

## 每格狀態
- 表情、姿勢可以改變。
"""

INLINE = """# 模型設定拆分

## 固定特徵
周硯：細框半透明青色護目鏡。不帶箭袋。
舊齒輪：黃銅齒輪，四根輻條，中央有一圈內環。

## 每格狀態
表情可以改變。
"""


def _img(path: Path, color, size=(72, 128)):
    Image.new("RGB", size, color).save(path)


class TraitChecklistTests(unittest.TestCase):
    def test_markdown_fixed_traits_skip_per_panel_state(self):
        from comic_vision.traits import parse_traits_markdown
        data = parse_traits_markdown(NOTES)
        self.assertEqual(set(data["subjects"]), {"阿灶", "老砂鍋"})
        cat = data["subjects"]["阿灶"]
        self.assertEqual(len(cat), 2)
        self.assertTrue(all(t["sided"] for t in cat))
        pot = data["subjects"]["老砂鍋"][0]
        self.assertTrue(pot["expects_absence"])
        joined = " ".join(t["text"] for items in data["subjects"].values() for t in items)
        self.assertNotIn("表情", joined)

    def test_inline_subject_traits(self):
        from comic_vision.traits import parse_traits_markdown
        data = parse_traits_markdown(INLINE)
        self.assertIn("周硯", data["subjects"])
        self.assertIn("舊齒輪", data["subjects"])
        texts = [t["text"] for t in data["subjects"]["舊齒輪"]]
        self.assertTrue(any("四根輻條" in t for t in texts))

    def test_jobs_include_zooms_adjacent_strip_and_mirror(self):
        from comic_vision.checklist import build_trait_checklist
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            panels = base / "panels"
            sheets = base / "model-sheet"
            panels.mkdir()
            sheets.mkdir()
            for i, color in enumerate([(200, 40, 40), (40, 200, 40), (40, 40, 200), (200, 200, 40), (80, 80, 80)], 1):
                _img(panels / f"p{i:02d}.jpg", color)
            _img(sheets / "model-sheet.jpg", (240, 240, 240), (120, 80))
            _img(sheets / "gear-p10.jpg", (10, 10, 10))
            (sheets / "NOTES.md").write_text(NOTES, "utf-8")
            out = base / "out"
            result = build_trait_checklist(panels, out, model_sheet_dir=sheets)
            self.assertEqual(result["cost"]["panels"], 5)
            self.assertEqual(len(result["jobs"]), 5)
            job = result["jobs"][2]
            self.assertEqual(len(job["zoom_crops"]), 4)
            for z in job["zoom_crops"]:
                self.assertTrue(Path(z["image"]).is_file())
                im = Image.open(z["image"])
                self.assertGreaterEqual(im.width, 72)
            self.assertTrue(Path(job["adjacent_strip"]).is_file())
            self.assertTrue(Path(job["mirror_pair"]).is_file())
            mirror = Image.open(job["mirror_pair"])
            self.assertGreater(mirror.width, mirror.height)
            names = [Path(p).name for p in result["model_sheets"]]
            self.assertIn("model-sheet.jpg", names)
            self.assertNotIn("gear-p10.jpg", names)
            mirror_qs = [q for q in result["questions"] if q["trait"] == "左右鏡像檢查"]
            self.assertEqual(len(mirror_qs), 5)  # 只有阿灶有左右特徵，每格一題
            self.assertTrue(all("疑似水平翻轉" in q["answer_choices"] for q in mirror_qs))
            self.assertTrue((out / "questions.md").is_file())
            self.assertTrue((out / "trait_checklist.json").is_file())

    def test_missing_traits_still_writes_jobs_without_questions(self):
        from comic_vision.checklist import build_trait_checklist
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            panels = base / "panels"
            panels.mkdir()
            _img(panels / "p01.jpg", (1, 2, 3))
            result = build_trait_checklist(panels, base / "out")
            self.assertEqual(result["subjects"], {})
            self.assertEqual(result["questions"], [])
            self.assertEqual(len(result["jobs"]), 1)


if __name__ == "__main__":
    unittest.main()
