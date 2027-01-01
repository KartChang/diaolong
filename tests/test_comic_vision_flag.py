"""條漫命令列的影像層檢查旗標。預設關閉，打開後才產生固定特徵清單。"""
import json
import subprocess
import sys
import tempfile
import importlib.util
import unittest

_HAS_PIL = importlib.util.find_spec('PIL') is not None
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "comic"
SCRIPT = FIXTURE / "comic-script.json"
PANELS = FIXTURE / "panels"
SHEETS = FIXTURE / "model-sheet"


def run_cli(out: Path, extra):
    cmd = [sys.executable, "-m", "diaolong_pkg.cli", "comic", str(SCRIPT), "--out-dir", str(out), *extra]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)


class ComicVisionFlagTests(unittest.TestCase):
    def test_flag_off_keeps_script_only_output(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            proc = run_cli(out, [])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads((out / "lint.json").read_text("utf-8"))
            self.assertNotIn("comic_vision", report)
            self.assertFalse((out / "comic_vision").exists())

    @unittest.skipUnless(_HAS_PIL, '需要選用套件 Pillow（comic_vision）')
    def test_flag_on_without_panels_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            proc = run_cli(out, ["--comic-vision"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads((out / "lint.json").read_text("utf-8"))
            self.assertEqual(report["comic_vision"]["status"], "BLOCKED")

    @unittest.skipUnless(_HAS_PIL, '需要選用套件 Pillow（comic_vision）')
    def test_trait_checklist_flag_writes_questions(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            proc = run_cli(out, [
                "--comic-vision", "--trait-checklist",
                "--comic-panels", str(PANELS),
                "--model-sheets", str(SHEETS),
            ])
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            report = json.loads((out / "lint.json").read_text("utf-8"))
            vis = report["comic_vision"]
            self.assertEqual(vis["status"], "RUN")
            ck = vis["trait_checklist"]
            self.assertEqual(ck["status"], "RUN")
            self.assertTrue(Path(ck["questions"]).is_file())
            data = json.loads((out / "comic_vision" / "trait_checklist" / "trait_checklist.json").read_text("utf-8"))
            self.assertGreater(len(data["jobs"]), 0)
            self.assertTrue(any(q["trait"] == "左右鏡像檢查" for q in data["questions"]))


if __name__ == "__main__":
    unittest.main()
