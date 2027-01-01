"""雕龍 0.16.0-dev：盲審控制組比對工具（diaolong compare）。

將人工或盲審 LLM 團隊列出的硬傷清單（JSON 或 Markdown）與雕龍 lint.json 結果比對，
輸出召回率（recall）、漏抓清單（新規格候選）與僅雕龍旗標（潛在誤報或額外抓到）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

_LOC_CH_RE = re.compile(r"Ch\.(\d+)", re.IGNORECASE)
_CH_TEXT_RE = re.compile(r"(?:ch\.?\s*|第\s*)(\d+)", re.IGNORECASE)

_RULE_AFFINITY: Dict[str, Tuple[str, ...]] = {
    "N-SHICHEN-ARITH": ("時辰", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥", "time", "leg"),
    "N-DAY-GAP": ("擦黑", "天黑", "入夜", "白天", "斷層", "morning", "dark"),
    "N-LOCAL-JUDGE": ("name_swap", "secret_reaction", "object_location", "perception_scale", "ability_rule", "knowledge_leak"),
    "N-LEDGER-OBJ": ("藥箱", "清涼止血散", "溫水", "東廂房", "木桌", "陰乾", "鮮嫩", "竹籃", "藥籃", "貼身收妥", "木牌", "陳設", "容器", "清單"),
    "N-LEDGER-PERCEPT": ("只見", "看著", "心脈", "暗黑紋路", "黑紋", "感應", "濕土", "直到此刻", "看清", "模糊", "清晰"),
    "N-LEDGER-KNOW": ("本能聯想", "壓根沒顧上", "視角", "內心", "POV", "旁白"),
    "N-LEDGER-BODY": ("左臂", "單手", "死結", "引氣三層", "靈氣", "外放", "重傷", "境界"),
    "N-OBJ-LEDGER": ("油燈", "燭火", "蠟燭", "藥鋤", "鐵網", "捕網", "正廳", "空蕩", "方桌", "藥櫃", "hoe", "net", "lamp", "candle", "table", "box"),
    "N-PERCEPT-COND": ("星光", "濃霧", "分不清顏色", "看不見", "烏黑", "深藍", "青銅", "半寸", "視線", "POV", "night", "fog", "color", "colour", "paw"),
    "N-RULE-LEDGER": ("讀心", "心聲", "觸碰", "接觸", "平靜", "人耳", "聽不見", "嗡", "規則", "rule", "touch", "bell", "inaudible"),
    "N-KNOW-SURNAME": ("姑娘", "姓氏", "姓", "surname"),
    "N-KNOW-TERM": ("私印", "殘鎖", "魂鎖", "新東家", "無來源", "seal", "source"),
    "N-AGE-SPAN": ("歲", "年前", "年齡", "years", "age"),
    "N-SPACE-CONT": ("屋內", "屋外", "後門", "退回"),
    "N-RELTIME-DAY": ("昨日", "前日", "昨夜", "前夜"),
    "N-REVEAL-EARLY": ("伏筆", "提前揭曉", "揭露"),
}


def _bigrams(text: str) -> Set[str]:
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", (text or "").lower())
    out = set()
    for i in range(len(s) - 1):
        out.add(s[i:i + 2])
    return out


def parse_panel_findings(path: Path) -> List[Dict[str, Any]]:
    """解析盲審硬傷清單，支援 JSON 與精簡 Markdown（清單或表格）。"""
    raw = path.read_text("utf-8").strip()
    if not raw:
        return []
    if path.suffix.lower() == ".json" or raw.startswith("[") or raw.startswith("{"):
        data = json.loads(raw)
        items = data.get("findings", data) if isinstance(data, dict) else data
        out: List[Dict[str, Any]] = []
        for idx, it in enumerate(items, start=1):
            ch = it.get("chapter", 0)
            chapters = it.get("chapters") or ([int(ch)] if ch else [])
            out.append({
                "id": str(it.get("id") or f"F{idx}"),
                "chapters": [int(x) for x in chapters],
                "span": str(it.get("span") or ""),
                "description": str(it.get("description") or it.get("text") or ""),
            })
        return out

    out = []
    idx = 0
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or re.fullmatch(r"\|[-:|\s]+\|", s):
            continue
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 3 and cells[0].lower() not in ("id", "編號", "#"):
                idx += 1
                chs = [int(m.group(1)) for m in _CH_TEXT_RE.finditer(cells[1])]
                if not chs and cells[1].isdigit():
                    chs = [int(cells[1])]
                out.append({
                    "id": cells[0] or f"F{idx}",
                    "chapters": chs,
                    "span": cells[2] if len(cells) >= 4 else "",
                    "description": cells[3] if len(cells) >= 4 else cells[2],
                })
            continue
        bm = re.match(r"^(?:[-*]|\d+\.)\s*(?:\[([^\]]+)\]\s*)?(?:(H\d+)\s+)?(.*)$", s)
        if bm:
            fid = bm.group(1) or bm.group(2)
            body = bm.group(3).strip()
            chs = [int(m.group(1)) for m in _CH_TEXT_RE.finditer(body)]
            if not chs and not fid:
                continue
            idx += 1
            qm = re.search(r"「([^「」]{2,80})」", body)
            out.append({
                "id": fid or f"F{idx}",
                "chapters": sorted(set(chs)),
                "span": qm.group(1) if qm else "",
                "description": body,
            })
    return out


def _diag_chapter(d: Dict[str, Any]) -> int:
    m = _LOC_CH_RE.search(d.get("location", "") or "")
    return int(m.group(1)) if m else 0


def _match_score(finding: Dict[str, Any], diag: Dict[str, Any]) -> float:
    f_chs = finding.get("chapters") or []
    d_ch = _diag_chapter(diag)
    if f_chs and d_ch and d_ch not in f_chs:
        return 0.0
    ftext = (finding.get("span", "") + " " + finding.get("description", "")).strip()
    dtext = (diag.get("quote_anchor", "") + " " + diag.get("message", "")).strip()
    score = 0.0
    span = finding.get("span", "").strip()
    if span and len(span) >= 3 and (span in dtext or (diag.get("quote_anchor", "") and diag.get("quote_anchor", "") in ftext)):
        score += 3.5
    fb, db = _bigrams(ftext), _bigrams(dtext)
    ov = fb & db
    if len(ov) >= 4:
        score += min(3.0, len(ov) * 0.5)
    elif len(ov) >= 2:
        score += 1.0
    code = diag.get("code", "")
    aff = _RULE_AFFINITY.get(code, ())
    if aff:
        hits = sum(1 for kw in aff if kw.lower() in ftext.lower())
        if hits >= 2:
            score += 2.2
        elif hits == 1:
            score += 1.2
    return score


def compare_findings_to_report(findings: Sequence[Dict[str, Any]], report_path: Path) -> Dict[str, Any]:
    """比對盲審硬傷清單與雕龍輸出（lint.json 或其所在資料夾）。"""
    lint_file = report_path / "lint.json" if report_path.is_dir() else report_path
    data = json.loads(lint_file.read_text("utf-8"))
    diags: List[Dict[str, Any]] = list(data["reported_issues"] if "reported_issues" in data else (data.get("diagnostics") or []))

    caught: List[Dict[str, Any]] = []
    misses: List[Dict[str, Any]] = []
    matched_diag_indices: Set[int] = set()

    for f in findings:
        matches: List[Tuple[float, int, Dict[str, Any]]] = []
        for idx, d in enumerate(diags):
            sc = _match_score(f, d)
            if sc >= 2.0:
                matches.append((sc, idx, d))
        matches.sort(key=lambda x: -x[0])
        if matches:
            for _, idx, _ in matches:
                matched_diag_indices.add(idx)
            caught.append({
                "finding": f,
                "matched_diagnostics": [
                    {
                        "code": d.get("code"),
                        "location": d.get("location"),
                        "score": round(sc, 2),
                        "message": (d.get("message") or "")[:120],
                    }
                    for sc, _, d in matches[:3]
                ],
            })
        else:
            misses.append(f)

    diaolong_only = [
        {
            "code": d.get("code"),
            "location": d.get("location"),
            "severity": d.get("severity"),
            "message": (d.get("message") or "")[:120],
        }
        for idx, d in enumerate(diags)
        if idx not in matched_diag_indices
    ]

    total = len(findings)
    recall = round(len(caught) / total, 4) if total else 0.0
    return {
        "report_file": str(lint_file),
        "total_panel_errors": total,
        "caught_count": len(caught),
        "missed_count": len(misses),
        "recall": recall,
        "diaolong_total_flags": len(diags),
        "diaolong_only_count": len(diaolong_only),
        "caught": caught,
        "misses": misses,
        "diaolong_only": diaolong_only,
    }


def render_compare_md(res: Dict[str, Any]) -> str:
    lines = [
        "# 雕龍 vs 盲審控制組比對報告",
        f"- 盲審硬傷總數：{res['total_panel_errors']}｜雕龍抓到：{res['caught_count']}｜漏抓：{res['missed_count']}｜**召回率：{res['recall'] * 100:.1f}%**",
        f"- 雕龍總旗標：{res['diaolong_total_flags']}｜僅雕龍旗標（潛在誤報或額外抓到）：{res['diaolong_only_count']}",
        "",
        "## 已抓到（Caught）",
    ]
    for item in res["caught"]:
        f = item["finding"]
        codes = ", ".join(f"{m['code']}@{m['location']}" for m in item["matched_diagnostics"])
        lines.append(f"- **{f['id']}** (Ch.{f['chapters']}): {f['description'][:80]} → `{codes}`")
    lines += ["", "## 漏抓（Misses — 新規格候選）"]
    for f in res["misses"]:
        lines.append(f"- **{f['id']}** (Ch.{f['chapters']}): {f['description'][:100]}")
    lines += ["", "## 僅雕龍旗標（Diaolong-only）"]
    for d in res["diaolong_only"]:
        lines.append(f"- `{d['code']}` {d['location']} ({d['severity']}): {d['message']}")
    return "\n".join(lines) + "\n"
