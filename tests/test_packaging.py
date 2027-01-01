"""Packaging safety: missing runtime modules must not be skipped silently by the CLI."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LEDGER_HEADER = "【帳本與前文出處（依本章相關性挑選）】"
ANAPHORA_HEADER = "【回指前文強制查證（請逐條比對原文）】"
LEDGER_EVIDENCE = ("帳本人物:", "帳本能力(", "帳本屬性[", "相關世界規則(Ch.")


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verify_manifest(root: Path) -> None:
    manifest = root / "MD5SUMS"
    if not manifest.is_file():
        if root.name.startswith("round") and "-frozen-" in root.name:
            raise AssertionError(f"凍結目錄缺少 MD5SUMS：{root}")
        return
    listed = set()
    for line in manifest.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        expected, name = line.split(None, 1)
        name = name.lstrip("*")
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            raise AssertionError(f"MD5SUMS 路徑不合法：{name}")
        p = root / rel
        if not p.is_file():
            raise AssertionError(f"MD5SUMS 所列檔案不存在：{name}")
        if md5(p) != expected:
            raise AssertionError(f"MD5 不符：{name}")
        listed.add(rel)
    actual = {
        p.relative_to(root)
        for p in root.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.relative_to(root).parts
        and p.suffix != ".pyc"
        and p != manifest
    }
    extra = actual - listed
    if extra:
        raise AssertionError("有檔案未列入 MD5SUMS：" + ", ".join(str(p) for p in sorted(extra)))


def section_lines(span: str, header: str) -> list[str]:
    lines = span.splitlines()
    result: list[str] = []
    active = False
    for line in lines:
        if line.strip() == header:
            active = True
            continue
        if active:
            if line.startswith("【") and "】" in line:
                break
            if line.strip():
                result.append(line)
    return result


def verify_packets(path: Path) -> dict:
    if not path.is_file():
        raise AssertionError(f"沒有產生封包：{path}")
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    if not rows:
        raise AssertionError("沒有產生任何封包")
    ledger = 0
    anaphora = 0
    fallback = 0
    for row in rows:
        span = row.get("span") or ""
        ledger_lines = section_lines(span, LEDGER_HEADER)
        if any(line.startswith(LEDGER_EVIDENCE) for line in ledger_lines):
            ledger += 1
        if any(line.startswith("前文狀態(Ch.") for line in ledger_lines):
            fallback += 1
        if section_lines(span, ANAPHORA_HEADER):
            anaphora += 1
    if fallback:
        raise AssertionError(f"{fallback}/{len(rows)} 個封包只含替代的前文狀態，帳本模組未正常運作")
    if not ledger:
        raise AssertionError(f"封包缺少帳本內容（共 {len(rows)} 個封包）")
    if not anaphora:
        raise AssertionError(f"封包缺少回指前文查證內容（共 {len(rows)} 個封包）")
    return {"packets": len(rows), "ledger_packets": ledger, "anaphora_packets": anaphora}





class PackagingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="diaolong-packaging-test-")
        cls.base = Path(cls.tmp.name)
        cls.root = cls.base / "tool"
        cls.root.mkdir()
        shutil.copy2(ROOT / "diaolong", cls.root / "diaolong")
        for name in ("diaolong_pkg", "modules_draft/ledger", "modules_draft/retrieval", "modules_draft/timeline", "resources_draft"):
            shutil.copytree(
                ROOT / name,
                cls.root / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"),
            )
        cls.sample = cls.base / "chapters"
        cls.sample.mkdir()
        (cls.sample / "work_01.txt").write_text("第1章\n\n林舟拿起桌上的青色玉佩，走出了城門。林舟答應把玉佩交給陳安。\n", "utf-8")
        (cls.sample / "work_02.txt").write_text("第2章\n\n林舟想起以前那枚青色玉佩，陳安站在城門旁等他。林舟把玉佩交給陳安。\n", "utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_cli(self, name, before=(), after=()):
        out = self.base / ("out-" + name)
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("PYTHONPATH", None)
        cmd = [sys.executable, "-B", str(self.root / "diaolong"), *before, "novel", str(self.sample), "--out-dir", str(out), *after]
        return subprocess.run(cmd, cwd=self.base, env=env, capture_output=True, text=True), out

    def test_complete_package_runs(self):
        proc, out = self.run_cli("complete")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue((out / "ai_requests.jsonl").is_file())

    def test_missing_modules_fail_and_explicit_flag_allows_degraded_run(self):
        paths = [
            "modules_draft/ledger/ledger.py",
            "modules_draft/ledger/retrieval.py",
            "modules_draft/timeline/__init__.py",
            "modules_draft/retrieval/hybrid.py",
            "resources_draft/loader.py",
            "resources_draft/common_typos.json",
        ]
        for i, rel in enumerate(paths):
            with self.subTest(path=rel):
                p = self.root / rel
                saved = p.read_bytes()
                p.unlink()
                try:
                    proc, out = self.run_cli(f"missing-{i}")
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn("已停止執行", proc.stderr)
                    self.assertIn(Path(rel).name, proc.stderr)
                    self.assertIn("--allow-missing-modules", proc.stderr)
                    self.assertFalse(out.exists(), "失敗時不應建立輸出目錄")
                    if i == 0:
                        allowed, allowed_out = self.run_cli("allowed", after=("--allow-missing-modules",))
                        self.assertEqual(allowed.returncode, 0, allowed.stderr)
                        self.assertIn("警告", allowed.stderr)
                        with self.assertRaises(AssertionError):
                            verify_packets(allowed_out / "ai_requests.jsonl")
                        global_allowed, _ = self.run_cli("allowed-global", before=("--allow-missing-modules",))
                        self.assertEqual(global_allowed.returncode, 0, global_allowed.stderr)
                finally:
                    p.write_bytes(saved)

    def test_broken_import_fails(self):
        p = self.root / "modules_draft/ledger/ledger.py"
        saved = p.read_bytes()
        try:
            p.write_text('raise ImportError("broken ledger import")\n', "utf-8")
            proc, out = self.run_cli("broken")
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("broken ledger import", proc.stderr)
            self.assertFalse(out.exists())
        finally:
            p.write_bytes(saved)

    def test_freeze_check_distinguishes_fallback_from_ledger_evidence(self):
        p = self.base / "packets.jsonl"
        good = (
            LEDGER_HEADER + "\n帳本人物: 林舟(初Ch.1)\n"
            + ANAPHORA_HEADER + "\n- P1「以前」→ Ch.1 P.1 林舟拿起青色玉佩。\n"
        )
        p.write_text(json.dumps({"span": good}, ensure_ascii=False) + "\n", "utf-8")
        self.assertEqual(verify_packets(p), {"packets": 1, "ledger_packets": 1, "anaphora_packets": 1})
        bad = LEDGER_HEADER + '\n前文狀態(Ch.1): {"林舟": {}}\n'
        p.write_text(json.dumps({"span": bad}, ensure_ascii=False) + "\n", "utf-8")
        with self.assertRaises(AssertionError):
            verify_packets(p)


if __name__ == "__main__":
    unittest.main()
