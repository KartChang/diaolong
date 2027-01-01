"""穿戴物題目、設定圖並排比對、小份判讀工作與答案合併的回歸測試。只用暫存小圖，不讀盲審檔。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TRAITS = {
    "subjects": {
        "周硯": [
            {"trait_id": "周硯-1", "subject": "周硯", "text": "凌亂黑色短髮，細框半透明青色護目鏡", "region": "head", "sided": False},
            {"trait_id": "周硯-2", "subject": "周硯", "text": "灰撲撲的新手布衣，外面披著破舊灰袍，胸前有交叉的布帶或皮帶", "region": "torso", "sided": False},
            {"trait_id": "周硯-3", "subject": "周硯", "text": "弓是生鏽的木製短弓，握把附近用繩子纏繞，弓身上沒有金屬圓片或片狀裝飾", "region": "held", "sided": False},
            {"trait_id": "周硯-4", "subject": "周硯", "text": "不帶箭袋", "region": "held", "sided": False},
        ],
        "老七": [
            {"trait_id": "老七-1", "subject": "老七", "text": "風化石頭，長面具般的窄臉，青色眼睛，沒有中央稜線", "region": "head", "sided": False},
            {"trait_id": "老七-2", "subject": "老七", "text": "胸口是實體黃銅齒輪核心，周圍有青藍光芒", "region": "torso", "sided": False},
            {"trait_id": "老七-3", "subject": "老七", "text": "長戟是生鏽鐵製，上有矛尖和側邊斧刃", "region": "held", "sided": False},
        ],
    },
    "items": [{"subject": "周硯", "item": "圍巾", "kind": "worn"}],
}

CAT_TRAITS = {
    "subjects": {
        "阿灶": [
            {"trait_id": "阿灶-1", "subject": "阿灶", "text": "三花貓，不是橘色虎斑，身上沒有虎斑條紋", "region": "head", "sided": False},
            {"trait_id": "阿灶-2", "subject": "阿灶", "text": "自己的右後腿有舊傷，末端是圓鈍的殘端", "region": "limb", "sided": True},
        ],
        "方形紅磚炭爐": [
            {"trait_id": "方形紅磚炭爐-1", "subject": "方形紅磚炭爐", "text": "正面有開口，爐口看得到炭火", "region": "prop", "sided": False},
        ],
    }
}


def _img(path: Path, color, size=(72, 128)):
    Image.new("RGB", size, color).save(path)


def _setup(base: Path, traits, sheets, n=6):
    panels = base / "panels"
    ms = base / "model-sheet"
    panels.mkdir()
    ms.mkdir()
    for i in range(1, n + 1):
        _img(panels / f"p{i:02d}.jpg", (30 * i, 80, 200 - 20 * i))
    for name in sheets:
        _img(ms / name, (200, 200, 200), (80, 160))
    tp = base / "traits.json"
    tp.write_text(json.dumps(traits, ensure_ascii=False), "utf-8")
    return panels, ms, tp


class InventoryTests(unittest.TestCase):
    def test_items_from_text_skip_absent_items_and_keep_bow(self):
        from comic_vision.inventory import derive_items
        items = derive_items(TRAITS)
        names = {(i["subject"], i["item"]) for i in items}
        self.assertIn(("周硯", "交叉帶"), names)
        self.assertIn(("周硯", "短弓"), names)  # 同一句後半有「沒有」，不能因此漏掉短弓
        self.assertNotIn(("周硯", "弓"), names)
        self.assertIn(("周硯", "圍巾"), names)  # 文字沒寫，由 items 補上
        self.assertIn(("老七", "長戟"), names)
        self.assertNotIn(("周硯", "箭袋"), names)
        self.assertTrue(next(i for i in items if i["item"] == "長戟")["weapon"])


class ExtraQuestionTests(unittest.TestCase):
    def test_presence_completeness_and_secondary_style_questions(self):
        from comic_vision.checklist import build_trait_checklist
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            panels, ms, tp = _setup(base, TRAITS, ["zhouyan-full.jpg", "laoqi-full.jpg", "model-sheet.jpg"], n=3)
            r = build_trait_checklist(panels, base / "out", model_sheet_dir=ms, traits_path=tp)
            p1 = [q for q in r["questions"] if q["panel"] == "p01"]
            presence = {q["item"] for q in p1 if q["kind"] == "presence"}
            self.assertTrue({"圍巾", "交叉帶", "短弓", "長戟"} <= presence)
            complete = {q["item"] for q in p1 if q["kind"] == "completeness"}
            self.assertEqual(complete, {"短弓", "長戟"})
            styles = {q["trait"] for q in p1 if q["kind"] == "style"}
            self.assertTrue({"顏色與明暗", "胸口齒輪樣式", "臉部樣式"} <= styles)
            scarf = next(q for q in p1 if q["kind"] == "presence" and q["item"] == "圍巾")
            self.assertTrue(Path(scarf["compare_image"]).is_file())
            self.assertIn("zhouyan-full", scarf["reference_image"])
            laoqi = next(q for q in p1 if q["kind"] == "style" and q["trait"] == "顏色與明暗")
            self.assertIn("laoqi-full", laoqi["reference_image"])
            halberd = next(q for q in p1 if q["kind"] == "completeness")
            self.assertIn("從頭到尾", halberd["question"])

    def test_pattern_and_scar_questions_have_side_by_side_reference(self):
        from comic_vision.checklist import build_trait_checklist
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            panels, ms, tp = _setup(base, CAT_TRAITS, ["ref-cat.jpg", "ref-stove.jpg"], n=2)
            out = base / "out"
            r = build_trait_checklist(panels, out, model_sheet_dir=ms, traits_path=tp)
            pattern = next(q for q in r["questions"] if q["trait_id"] == "阿灶-1" and q["panel"] == "p01")
            scar = next(q for q in r["questions"] if q["trait_id"] == "阿灶-2" and q["panel"] == "p01")
            stove = next(q for q in r["questions"] if q["trait_id"] == "方形紅磚炭爐-1" and q["panel"] == "p01")
            for q in (pattern, scar, stove):
                self.assertTrue(q.get("compare_image"), q["question_id"])
                with Image.open(q["compare_image"]) as im:
                    self.assertGreater(im.width, im.height)  # 成品與設定圖左右並排
            self.assertIn("ref-cat", pattern["reference_image"])
            self.assertIn("ref-stove", stove["reference_image"])
            scar_style = [q for q in r["questions"] if q["kind"] == "style" and q["trait"] == "疤痕樣式"]
            self.assertEqual(len(scar_style), 2)
            self.assertIn("並排比對圖", (out / "questions.md").read_text("utf-8"))


class JudgeJobTests(unittest.TestCase):
    def _build(self, base: Path):
        from comic_vision.checklist import build_trait_checklist
        panels, ms, tp = _setup(base, TRAITS, ["zhouyan-full.jpg", "laoqi-full.jpg"], n=6)
        out = base / "out"
        r = build_trait_checklist(panels, out, model_sheet_dir=ms, traits_path=tp)
        return out, r

    def test_split_respects_panel_and_question_limits(self):
        from comic_vision.judge_jobs import split_judge_jobs
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            out, r = self._build(base)
            man = split_judge_jobs(out, base / "jobs")
            self.assertGreater(len(man["jobs"]), 1)
            covered = []
            for j in man["jobs"]:
                self.assertLessEqual(len(j["panels"]), 3)
                self.assertLessEqual(j["questions"], 40)
                covered += j["panels"]
                jd = Path(j["dir"])
                qd = json.loads((jd / "questions.json").read_text("utf-8"))
                self.assertEqual(qd["question_count"], j["questions"])
                self.assertTrue((jd / "questions.md").is_file())
                for q in qd["questions"]:
                    if q.get("compare_image"):
                        self.assertTrue((jd / q["compare_image"]).is_file())
            self.assertEqual(covered, [f"p{i:02d}" for i in range(1, 7)])
            self.assertEqual(sum(j["questions"] for j in man["jobs"]), len(r["questions"]))
            small = split_judge_jobs(out, base / "jobs-small", max_questions=25)
            self.assertTrue(all(j["questions"] <= 25 for j in small["jobs"]))

    def test_merge_reports_missing_duplicate_and_invalid(self):
        from comic_vision.judge_jobs import split_judge_jobs, merge_judge_answers
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            out, r = self._build(base)
            jobs = base / "jobs"
            man = split_judge_jobs(out, jobs)
            for j in man["jobs"]:
                qd = json.loads((jobs / j["job_id"] / "questions.json").read_text("utf-8"))
                ans = [dict(question_id=q["question_id"], answer=q["answer_choices"][0], reason="測試") for q in qd["questions"]]
                (jobs / j["job_id"] / "answers.json").write_text(json.dumps({"answers": ans}, ensure_ascii=False), "utf-8")
            merged = merge_judge_answers(jobs, out_path=base / "merged.json")
            self.assertTrue(merged["complete"])
            self.assertEqual(merged["answered"], len(r["questions"]))
            self.assertTrue((base / "merged.json").is_file())
            # 拿掉一份答案，並在另一份加入重複與不合法答案
            first = jobs / man["jobs"][0]["job_id"] / "answers.json"
            data = json.loads(first.read_text("utf-8"))
            data["answers"].append(dict(data["answers"][0]))
            data["answers"][1]["answer"] = "大概對"
            first.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            (jobs / man["jobs"][-1]["job_id"] / "answers.json").unlink()
            merged = merge_judge_answers(jobs)
            self.assertFalse(merged["complete"])
            self.assertEqual(len(merged["duplicates"]), 1)
            self.assertEqual(len(merged["invalid_answers"]), 1)
            self.assertEqual(len(merged["missing_answer_files"]), 1)
            self.assertEqual(len(merged["unanswered"]), man["jobs"][-1]["questions"])


if __name__ == "__main__":
    unittest.main()
