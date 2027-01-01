"""設定集與逐章狀態快照的前後對照：輸出每個合成案例在未提供設定集與提供後的命中數。"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from diaolong_pkg import bible as bible_mod, novel
from diaolong_pkg.core import run_hybrid_checks

FIX = ROOT / "tests" / "fixtures" / "bible"
CASES = [
    ("ch1_violation", "第 1 章違反設定集（年齡）", ("N-BIBLE",), "text_error"),
    ("setting_change", "合理的設定變更", ("N-BIBLE",), "bible_update_needed"),
    ("long_range", "第 30 章違反設定集（左耳／右耳）", ("N-BIBLE",), "text_error"),
    ("state_injury", "第 5 章末受傷，第 6 章開頭毫髮無傷", ("N-STATE-INJURY",), None),
    ("state_item", "回春丹服下用完後又被取出", ("N-STATE-ITEM",), None),
    ("state_time", "夜裡轉清晨，沒有時間交代", ("N-STATE-TIME",), None),
    ("state_time_ok", "對照組：夜裡轉清晨，有「隔天」交代", ("N-STATE-TIME",), None),
]

def run(chapters, b):
    ctx = novel.NovelContext(chapters, packet_mode="unified", work_id="bible-eval", bible=b)
    return ctx, run_hybrid_checks("novel", ctx, toolbox=ctx.make_toolbox(), token_budget=50000, packet_mode="unified")

rows = []
for name, label, prefixes, verdict in CASES:
    d = FIX / name
    chapters = novel.load_novel_chapters(d / "chapters")
    b = bible_mod.load_bible(d / "bible.json")
    _, before = run(chapters, None)
    ctx, after = run(chapters, b)
    bh = [x for x in before["diagnostics"] if x["code"].startswith(prefixes)]
    ah = [x for x in after["diagnostics"] if x["code"].startswith(prefixes)]
    pk_b = [r for r in before["pending_ai_requests"] if r["check_code"] == "N-UNIFIED-CHUNK"]
    pk_a = [r for r in after["pending_ai_requests"] if r["check_code"] == "N-UNIFIED-CHUNK"]
    rows.append({
        "case": name, "label": label, "chapters": len(chapters),
        "before_hits": len(bh), "after_hits": len(ah),
        "after_locations": [x["location"] for x in ah],
        "after_verdicts": [x.get("meta", {}).get("bible_conflict_kind") for x in ah],
        "expected_verdict": verdict,
        "packets_before": len(pk_b), "packets_after": len(pk_a),
        "packets_with_bible": sum("【作品設定集" in r["span"] for r in pk_a),
        "packets_with_prev_snapshot": sum("【前一章章末狀態快照】" in r["span"] for r in pk_a),
        "ai_chars_before": sum(len(r["span"]) + len(r["question"]) for r in pk_b),
        "ai_chars_after": sum(len(r["span"]) + len(r["question"]) for r in pk_a),
        "ledger_bible_facts": getattr(ctx, "bible_ledger_facts", 0),
        "messages": [x["message"] for x in ah],
    })
out = ROOT / "tests" / "bible_before_after.json"
out.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", "utf-8")
for r in rows:
    print(json.dumps({k: r[k] for k in r if k != "messages"}, ensure_ascii=False))
    for m in r["messages"]:
        print("    ", m)
