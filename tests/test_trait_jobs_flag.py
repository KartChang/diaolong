"""命令列 --trait-jobs：拆成小份判讀工作。"""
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


@unittest.skipUnless(_HAS_PIL, '需要選用套件 Pillow（comic_vision）')
class TraitJobsFlagTests(unittest.TestCase):
    def test_trait_jobs_flag_writes_small_jobs(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            cmd = [sys.executable, "-m", "diaolong_pkg.cli", "comic", str(SCRIPT), "--out-dir", str(out),
                   "--comic-vision", "--trait-checklist", "--trait-jobs",
                   "--comic-panels", str(PANELS), "--model-sheets", str(SHEETS)]
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            report = json.loads((out / "lint.json").read_text("utf-8"))
            jobs = report["comic_vision"]["trait_checklist"]["judge_jobs"]
            self.assertGreater(jobs["job_count"], 1)
            self.assertLessEqual(jobs["max_job_questions"], 40)
            self.assertTrue(all(len(j["panels"]) <= 3 for j in jobs["jobs"]))
            self.assertTrue((Path(jobs["dir"]) / "manifest.json").is_file())

    def test_without_trait_jobs_no_job_folders(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            cmd = [sys.executable, "-m", "diaolong_pkg.cli", "comic", str(SCRIPT), "--out-dir", str(out),
                   "--comic-vision", "--trait-checklist",
                   "--comic-panels", str(PANELS), "--model-sheets", str(SHEETS)]
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            report = json.loads((out / "lint.json").read_text("utf-8"))
            self.assertNotIn("judge_jobs", report["comic_vision"]["trait_checklist"])
            self.assertFalse((out / "comic_vision" / "trait_checklist" / "judge_jobs").exists())


if __name__ == "__main__":
    unittest.main()
