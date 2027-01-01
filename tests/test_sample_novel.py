"""用 examples/sample_novel 的原創範例小說，檢查命令列從掃描到核驗的流程。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_novel"
CHAPTERS = SAMPLE / "chapters"


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "diaolong"), *map(str, args)],
        cwd=ROOT, capture_output=True, text=True,
    )


class SampleNovelTests(unittest.TestCase):
    def test_sample_has_five_chapters(self):
        files = sorted(CHAPTERS.glob("*.md"))
        self.assertEqual(len(files), 5)

    def test_scan_reports_chapter_order_error_and_writes_packets(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            proc = run_cli("novel", CHAPTERS, "--out-dir", out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads((out / "lint.json").read_text("utf-8"))
            order = [d for d in report["diagnostics"] if d["code"] == "N-H1-ORDER"]
            self.assertEqual(len(order), 1)
            self.assertEqual(order[0]["location"], "Ch.3")
            packets = [json.loads(line) for line in (out / "ai_requests.jsonl").read_text("utf-8").splitlines() if line.strip()]
            self.assertEqual(len(packets), 5)
            ch3 = next(p for p in packets if p["tool_context"]["chapter_seq"] == 3)
            self.assertIn("銀色鑰匙", ch3["span"])
            self.assertIn("黃銅", ch3["span"])
            ch4 = next(p for p in packets if p["tool_context"]["chapter_seq"] == 4)
            self.assertIn("那只信封", ch4["span"])

    def test_sample_ai_responses_pass_verification(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            proc = run_cli("novel", CHAPTERS, "--out-dir", out)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            verified = Path(td) / "verified.json"
            proc = run_cli(
                "verify", out / "lint.json", SAMPLE / "ai_responses.sample.jsonl",
                "--source", CHAPTERS, "--out", verified,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(verified.read_text("utf-8"))
            ai_items = [d for d in report["diagnostics"] if d.get("source") == "ai"]
            self.assertEqual(len(ai_items), 4)
            self.assertTrue(all(d.get("verified") for d in ai_items))
            anchors = {d["quote_anchor"] for d in ai_items}
            self.assertIn("拿出那把銀色鑰匙", anchors)


if __name__ == "__main__":
    unittest.main()
