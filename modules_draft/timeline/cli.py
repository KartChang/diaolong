"""CLI: python3 cli.py <chapters_dir> [--out result.json] [--packets packets.md]

<chapters_dir> holds <slug>_<nn>.txt|md files; each slug is analyzed as one work.
Only reads local files and writes only the paths given by --out/--packets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timeline as T  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("chapters_dir")
    ap.add_argument("--out")
    ap.add_argument("--packets")
    a = ap.parse_args()
    res = T.analyze_directory(a.chapters_dir)
    payload = {
        "module": "timeline-draft",
        "code_md5": hashlib.md5(Path(T.__file__).read_bytes()).hexdigest(),
        "chapters_dir": str(a.chapters_dir),
        "works": {k: v.to_dict() for k, v in res.items()},
    }
    if a.out:
        Path(a.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1), "utf-8")
    if a.packets:
        fence = chr(96) * 3
        lines = []
        for slug, r in res.items():
            lines.append(f"## {slug} 候選 {len(r.candidates)} 筆")
            for c in r.candidates:
                lines.append(f"### {c.cid} {c.kind} 信心 {c.confidence} 位置 {c.location}")
                lines.append(fence + "\n" + c.packet + "\n" + fence)
        Path(a.packets).write_text("\n\n".join(lines) + "\n", "utf-8")
    for slug, r in res.items():
        print(slug, "chapters", len(r.chapters), "mentions", len(r.mentions), "candidates", len(r.candidates))
        for c in r.candidates:
            print("  ", c.cid, c.kind, c.confidence, c.location, c.related)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
