"""Round 8: export packet groups for parallel judges, and merge their responses.

`diaolong packets split <run_dir|ai_requests.jsonl> --split N`
    Writes packet_groups/group-01.jsonl ... group-NN.jsonl plus readable .md copies and manifest.json.
    Packets are kept in chapter order and each group gets a contiguous run of chapters, so one judge
    reads neighbouring chapters together.
`diaolong packets merge <packet_groups_dir>`
    Merges group-XX.responses.jsonl (one JSON object per line, each with request_id) into
    merged_responses.jsonl, reports missing and duplicate request ids.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional


def _read_jsonl(p: Path) -> List[Dict[str, Any]]:
    out = []
    for line in p.read_text("utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _seq_of(req: Dict[str, Any]) -> int:
    tc = req.get("tool_context") or {}
    if tc.get("chapter_seq") is not None:
        return int(tc["chapter_seq"])
    m = re.search(r"Ch\.(\d+)", req.get("location", "") or "")
    return int(m.group(1)) if m else 0


_SLUG_RE = re.compile(r"slug[：:]\s*([A-Za-z0-9_\-]+)")
_TITLE_WORK_RE = re.compile(r"《([^》]+)》")


def _work_of(req: Dict[str, Any]) -> str:
    wk = (req.get("tool_context") or {}).get("work_key")
    if wk:
        return str(wk)
    span = req.get("span", "") or ""
    m = _SLUG_RE.search(span)
    if m:
        return m.group(1)
    head = span.split("\n", 1)[0]
    m = _TITLE_WORK_RE.search(head)
    return m.group(1) if m else ""


def _chapter_no_in_work(req: Dict[str, Any]) -> Optional[int]:
    head = (req.get("span", "") or "").split("\n", 1)[0]
    m = re.search(r"顯示位置\s*(\d+)", head)
    return int(m.group(1)) if m else None



def _split_contiguous(reqs: List[Dict[str, Any]], n: int) -> List[List[Dict[str, Any]]]:
    n = max(1, min(int(n), len(reqs) or 1))
    sizes = [len(r.get("span", "")) + len(r.get("question", "")) for r in reqs]
    total = sum(sizes) or 1
    groups: List[List[Dict[str, Any]]] = [[] for _ in range(n)]
    gi = 0
    acc = 0
    target = total / n
    for i, (r, sz) in enumerate(zip(reqs, sizes)):
        if gi < n - 1 and groups[gi]:
            over = acc + sz / 2 > target * (gi + 1)
            remaining_groups = n - 1 - gi
            remaining_items = len(reqs) - i
            if over and remaining_items >= remaining_groups:
                gi += 1
        groups[gi].append(r)
        acc += sz
    return [g for g in groups if g]


def split_packets(path: Path, n: Optional[int] = None, out_dir: Optional[Path] = None,
                  max_chapters: int = 5) -> Dict[str, Any]:
    """Default (n is None): one judge per work per `max_chapters` chapters or fewer.

    With n given, packets are split into n contiguous groups balanced by characters, never mixing works
    inside a group when avoidable. Each group also gets a language-only copy (group-XX.language.md)."""
    src = path / "ai_requests.jsonl" if path.is_dir() else path
    if not src.exists():
        raise SystemExit(f"找不到封包檔：{src}")
    reqs = _read_jsonl(src)
    reqs = [r for r in reqs if r.get("check_code") != "N-LANG-PASS"]
    reqs.sort(key=lambda r: (_seq_of(r), (r.get("tool_context") or {}).get("chunk_index", 0)))
    out = out_dir or (src.parent / "packet_groups")
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.glob("group-*")):
        old.unlink()
    groups: List[List[Dict[str, Any]]] = []
    if n is None:
        # one judge per work per max_chapters chapters (in work order)
        by_work: Dict[str, List[Dict[str, Any]]] = {}
        order: List[str] = []
        for r in reqs:
            w = _work_of(r)
            if w not in by_work:
                by_work[w] = []
                order.append(w)
            by_work[w].append(r)
        for w in order:
            cur: List[Dict[str, Any]] = []
            cur_chaps: List[int] = []
            for r in by_work[w]:
                sq = _seq_of(r)
                if sq not in cur_chaps and len(cur_chaps) >= max_chapters:
                    groups.append(cur)
                    cur, cur_chaps = [], []
                cur.append(r)
                if sq not in cur_chaps:
                    cur_chaps.append(sq)
            if cur:
                groups.append(cur)
        n = len(groups)
    else:
        n = max(1, int(n))
        # Keep works apart whenever there are at least as many groups as works.
        runs: List[List[Dict[str, Any]]] = []
        for r in reqs:
            if runs and _work_of(runs[-1][-1]) == _work_of(r):
                runs[-1].append(r)
            else:
                runs.append([r])
        if len(runs) > 1 and n >= len(runs):
            alloc = [1] * len(runs)
            weights = [sum(len(x.get("span", "")) + len(x.get("question", "")) for x in run) for run in runs]
            for _ in range(n - len(runs)):
                # give the next group to the work whose groups are currently largest
                k = max(range(len(runs)), key=lambda i: weights[i] / alloc[i])
                alloc[k] += 1
            groups = []
            for run, k in zip(runs, alloc):
                groups.extend(_split_contiguous(run, k))
        else:
            groups = _split_contiguous(reqs, n)
        groups = [g for g in groups if g] or [[]]
        n = len(groups)
    manifest = {"source": str(src), "split": n, "packet_count": len(reqs), "groups": []}
    for i, g in enumerate(groups, start=1):
        jf = out / f"group-{i:02d}.jsonl"
        with jf.open("w", encoding="utf-8") as f:
            for r in g:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        md = [f"# 判讀分組 {i}/{n}", "", f"本組共 {len(g)} 個封包。請逐包完整讀完正文再判斷，結果每行一筆 JSON 寫到 group-{i:02d}.responses.jsonl，每筆都要有 request_id。", ""]
        if any("【本章硬性要求】" in (r.get("span", "") or "") for r in g):
            from .novel import _ORDER_HARD_RULE
            md += [_ORDER_HARD_RULE, ""]
        for r in g:
            md += [f"## {r.get('request_id')}（{r.get('location', '')}）", "", "```", r.get("span", ""), "```", "", f"判讀要求：{r.get('question', '')}", ""]
        (out / f"group-{i:02d}.md").write_text("\n".join(md), "utf-8")
        lang = [
            f"# 語言專項判讀 {i}/{n}", "",
            "這一份只檢查文字本身，不檢查劇情。請逐段逐句讀完每一章的正文，專門找：",
            "1. 語句不通：成分殘缺、造成語意錯誤的搭配不當、不合文法、贅字漏字、句內邏輯矛盾、錯字與量詞誤用。",
            "2. 指代不清：他、她、它、這、那指不出是誰或是什麼，或可能指兩個人。",
            "3. 主詞省略造成誤讀：省略的主詞讓讀者以為動作是另一個人做的。",
            "4. 用語：大陸用語或大陸習慣說法，對照台灣本地用語（角色刻意的口音與物理上的「質量」除外）。",
            "5. 格式殘留：正文直接出現的 Markdown 記號。",
            "不要回報純粹的文字風格偏好。每一筆 R2 或 R3 問題，都必須在說明中寫明具體缺陷的種類，例如不合文法、指代不清、缺少主詞或其他字詞、錯字贅字、搭配不當而導致誤解，或五段以內原句、近乎原句的重複，並指出兩處原文。如果句子的意思清楚，只是換成另一種寫法會比較順口，就不要回報。寫不出具體缺陷的 R2、R3 項目一律刪除。",
            "",
            f"結果每行一筆 JSON 寫到 group-{i:02d}.language.responses.jsonl，每筆都要有 request_id（用下面的語言專項編號）。沒有問題的章節也要寫一筆空 diagnostics，表示已經讀過。",
            "",
        ]
        seen_ch = set()
        for r in g:
            sq = _seq_of(r)
            body = r.get("span", "")
            bi = body.find("【正文】")
            if bi < 0:
                continue
            key = (sq, (r.get("tool_context") or {}).get("chunk_index", 1))
            if key in seen_ch:
                continue
            seen_ch.add(key)
            lang += [f"## N-LANG-{r.get('request_id')}（{r.get('location', '')}）", "", "```", body[:body.find("\n")] if "\n" in body else "", body[bi:], "```", ""]
        (out / f"group-{i:02d}.language.md").write_text("\n".join(lang), "utf-8")
        manifest["groups"].append({
            "group": i,
            "file": jf.name,
            "readable": f"group-{i:02d}.md",
            "language_pass": f"group-{i:02d}.language.md",
            "language_responses": f"group-{i:02d}.language.responses.jsonl",
            "works": sorted({_work_of(r) for r in g}),
            "responses": f"group-{i:02d}.responses.jsonl",
            "packets": len(g),
            "chars": sum(len(r.get("span", "")) + len(r.get("question", "")) for r in g),
            "request_ids": [r.get("request_id") for r in g],
            "chapters": sorted({_seq_of(r) for r in g}),
        })
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    return manifest


def merge_responses(group_dir: Path, out_path: Optional[Path] = None) -> Dict[str, Any]:
    manifest_path = group_dir / "manifest.json"
    expected: List[str] = []
    if manifest_path.exists():
        man = json.loads(manifest_path.read_text("utf-8"))
        for g in man.get("groups", []):
            expected.extend(g.get("request_ids", []))
    merged: List[Dict[str, Any]] = []
    seen: Dict[str, int] = {}
    # The main glob also matches language replies; merge each file only once.
    files = list(dict.fromkeys(
        sorted(group_dir.glob("group-*.responses.jsonl"))
        + sorted(group_dir.glob("group-*.language.responses.jsonl"))
    ))
    bad_lines = 0
    for f in files:
        for item in _read_jsonl_lenient(f):
            if item is None:
                bad_lines += 1
                continue
            rid = item.get("request_id")
            if rid is not None:
                seen[rid] = seen.get(rid, 0) + 1
                if seen[rid] > 1:
                    continue
            merged.append(item)
    out = out_path or (group_dir / "merged_responses.jsonl")
    with out.open("w", encoding="utf-8") as fh:
        for item in merged:
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    got = {m.get("request_id") for m in merged}
    missing = [rid for rid in expected if rid not in got]
    return {
        "response_files": [f.name for f in files],
        "merged_file": str(out),
        "merged_count": len(merged),
        "expected_packets": len(expected),
        "missing_request_ids": missing,
        "duplicate_request_ids": sorted(k for k, v in seen.items() if v > 1),
        "bad_lines": bad_lines,
        "complete": not missing and bad_lines == 0,
    }


def _read_jsonl_lenient(p: Path) -> List[Optional[Dict[str, Any]]]:
    out: List[Optional[Dict[str, Any]]] = []
    text = p.read_text("utf-8").strip()
    if text.startswith("[") or (text.startswith("{") and "\n{" not in text and '"diagnostics"' in text):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                # a whole-group response {request_id: ..., diagnostics: [...]} or {responses: [...]}
                if isinstance(data.get("responses"), list):
                    return data["responses"]
                return [data]
        except Exception:
            pass
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            out.append(None)
    return out
