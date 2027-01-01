"""雕龍 (Diaolong) Unified CLI — novel | comic | anim | verify | tool."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import __version__, anim, comic, novel
from .core import (
    ToolBox,
    content_hash,
    list_rules,
    run_hybrid_checks,
    verify_and_merge_ai_responses,
)


def compute_incremental_seqs(chapters: List[Dict[str, Any]], hash_file: Path) -> Tuple[set, int]:
    """Return active chapter seqs (new/changed + ±1 neighbor window) and count of unchanged chapters."""
    old_hashes: Dict[str, str] = {}
    if hash_file.exists():
        try:
            old_hashes = json.loads(hash_file.read_text("utf-8"))
        except Exception:
            old_hashes = {}
    new_hashes: Dict[str, str] = {}
    changed = set()
    for c in chapters:
        key = str(c.get("id") or c["seq"])
        h = content_hash("\n".join(c.get("paragraphs", [])) + "|" + (c.get("chapter_title") or ""))
        new_hashes[key] = h
        if old_hashes.get(key) != h:
            changed.add(c["seq"])

    hash_file.parent.mkdir(parents=True, exist_ok=True)
    hash_file.write_text(json.dumps(new_hashes, ensure_ascii=False, indent=2), "utf-8")

    if not old_hashes:
        return {c["seq"] for c in chapters}, 0

    active = set()
    for s in changed:
        active.update([s - 1, s, s + 1])
    valid_seqs = {c["seq"] for c in chapters}
    active &= valid_seqs
    return active, len(chapters) - len(changed)


def build_cost_log(chapters: List[Dict[str, Any]], result: Dict[str, Any], unchanged_count: int = 0, active_seqs: Optional[set] = None) -> Dict[str, Any]:
    total_chars = sum(sum(len(p) for p in c.get("paragraphs", [])) for c in chapters)
    active_chars = sum(sum(len(p) for p in c.get("paragraphs", [])) for c in chapters if active_seqs is None or c["seq"] in active_seqs)
    n_ch = max(1, len(chapters))
    # Naive full-LLM review: read full text (~chars/1.4 tokens) * 2.5 passes (prompt + context + output)
    naive_tokens = int((total_chars / 1.4) * 2.5)
    rule_diags = result["source_counts"].get("rule", 0)
    ai_reqs = result["hybrid_stats"]["pending_requests"] + result["hybrid_stats"]["cached_hits"]
    est_ai_tokens = result["hybrid_stats"]["est_tokens"]
    ai_chars_sent = result["hybrid_stats"].get("ai_chars_sent", 0)
    total_decisions = max(1, rule_diags + ai_reqs)
    code_share = rule_diags / total_decisions
    raw_savings_pct = (1.0 - (est_ai_tokens / max(1, naive_tokens))) * 100.0
    savings_pct = max(0.0, raw_savings_pct)
    return {
        "chapters_total": len(chapters),
        "chapters_unchanged_skipped": unchanged_count,
        "total_chars": total_chars,
        "decisions_by_code": rule_diags,
        "escalated_to_ai": ai_reqs,
        "active_chars": active_chars,
        "full_read_window_chars": total_chars,
        "full_read_active_chars": active_chars,
        "ai_chars_sent": ai_chars_sent,
        "ai_chars_vs_window_ratio": round(ai_chars_sent / max(1, total_chars), 3),
        "ai_chars_vs_active_ratio": round(ai_chars_sent / max(1, active_chars), 3),
        "ai_chars_vs_full_read_window_ratio": round(ai_chars_sent / max(1, total_chars), 3),
        "ai_chars_vs_full_read_active_ratio": round(ai_chars_sent / max(1, active_chars), 3),
        "chars_saved_vs_full_read_window": total_chars - ai_chars_sent,
        "chars_saved_vs_full_read_active": active_chars - ai_chars_sent,
        "code_only_decision_share": round(code_share, 4),
        "estimated_ai_tokens_this_run": est_ai_tokens,
        "estimated_tokens_per_chapter": round(est_ai_tokens / n_ch, 1),
        "naive_full_llm_estimated_tokens": naive_tokens,
        "naive_tokens_per_chapter": round(naive_tokens / n_ch, 1),
        "estimated_token_savings_pct": round(savings_pct, 2),
        "raw_token_delta_pct": round(raw_savings_pct, 2),
        "packet_expansion_ratio": round(ai_chars_sent / max(1, active_chars), 3),
        "queue_stats": ((result.get("hybrid_stats") or {}).get("coverage_report") or {}).get("queue_stats", {}),
    }


def write_summaries_md(summaries: List[Dict[str, Any]], out_path: Path, title: str) -> None:
    lines = [f"# {title} — 逐章抽取式摘要與關鍵詞指紋（雕龍編譯器）\n"]
    for s in summaries:
        cno = f"第 {s['chapter_no']} 章" if s.get("chapter_no") else f"序 {s['seq']}"
        kws = "、".join(s["keywords"][:6]) if s["keywords"] else "—"
        lines.append(f"## Ch.{s['seq']}（{cno}）《{s['title']}》｜{s['chars']} 字・{s['paragraphs']} 段")
        lines.append(f"- **關鍵詞**：{kws}")
        lines.append(f"- **開頭**：{s['opening']}")
        if s["core"]:
            lines.append(f"- **中段**：{s['core']}")
        if s["closing"]:
            lines.append(f"- **結尾**：{s['closing']}")
        lines.append("")
    out_path.write_text("\n".join(lines), "utf-8")


def _load_bible_arg(path: Optional[Path]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    from .bible import load_bible, validate_bible
    b = load_bible(path)
    problems = validate_bible(b)
    if problems:
        import sys
        print(json.dumps({"bible_warnings": problems}, ensure_ascii=False), file=sys.stderr)
    return b


def _bible_command(args: argparse.Namespace) -> None:
    from . import bible as bible_mod
    if args.action == "template":
        out = args.out or Path("bible.template.json")
        bible_mod.save_bible(bible_mod.template_bible(), out)
        out.with_suffix(".md").write_text(bible_mod.render_bible_md(bible_mod.template_bible()), "utf-8")
        out.parent.joinpath(out.stem + ".說明.md").write_text(bible_mod.TEMPLATE_MD_NOTE, "utf-8")
        print(json.dumps({"template": str(out), "render": str(out.with_suffix(".md"))}, ensure_ascii=False))
        return
    if args.path is None:
        raise SystemExit("請提供設定集路徑")
    b = None
    if args.action == "convert":
        src_md = (args.path / "bible.md") if args.path.is_dir() else args.path
        b = bible_mod.load_bible(src_md) if src_md.suffix.lower() == ".md" and src_md.exists() else bible_mod.load_bible(args.path)
    if b is None:
        b = bible_mod.load_bible(args.path)
    if args.action == "convert":
        src = args.path if args.path.is_dir() else args.path.parent
        out_dir = args.out_dir or src
        out_dir.mkdir(parents=True, exist_ok=True)
        if args.model_sheets:
            from .bible_media import collect_model_sheets
            b["model_sheets"] = [{k: v for k, v in r.items()} for r in collect_model_sheets(b, args.model_sheets)]
            _link_model_sheets(b)
        bible_mod.save_bible(b, out_dir / "bible.json")
        (out_dir / "bible.rendered.md").write_text(bible_mod.render_bible_md(b), "utf-8")
        print(json.dumps({"bible_json": str(out_dir / "bible.json"), "rendered": str(out_dir / "bible.rendered.md"),
                          "problems": bible_mod.validate_bible(b)}, ensure_ascii=False))
        return
    if args.action == "render":
        out = args.out or (Path(b["_base_dir"]) / "bible.rendered.md")
        out.write_text(bible_mod.render_bible_md(b), "utf-8")
        print(json.dumps({"rendered": str(out)}, ensure_ascii=False))
        return
    if args.action == "validate":
        probs = bible_mod.validate_bible(b)
        print(json.dumps({"ok": not probs, "problems": probs}, ensure_ascii=False))
        return


def _link_model_sheets(b: Dict[str, Any]) -> None:
    for ms in b.get("model_sheets", []):
        for group in ("characters", "items"):
            for e in b.get(group, []) or []:
                if e.get("name") == ms.get("subject"):
                    e.setdefault("model_sheets", [])
                    if ms["path"] not in e["model_sheets"]:
                        e["model_sheets"].append(ms["path"])


def _state_command(args: argparse.Namespace) -> None:
    from .chapter_state import extract_chapter_states, write_chapter_states
    chapters = novel.load_novel_chapters(args.path)
    b = _load_bible_arg(args.bible)
    names: List[str] = []
    items: List[Dict[str, Any]] = []
    if b:
        for c in b.get("characters", []) or []:
            names.append(c.get("name", ""))
            names.extend(c.get("aliases", []) or [])
        items = list(b.get("items", []) or [])
    alias_map: Dict[str, str] = {}
    places: List[str] = []
    if b:
        from .novel import _bible_alias_and_places
        from types import SimpleNamespace
        alias_map, places = _bible_alias_and_places(SimpleNamespace(bible=b))
    snaps = extract_chapter_states(chapters, names, items, source="diaolong_extract", alias_map=alias_map, places=places)
    out_dir = args.out_dir or ((args.path if args.path.is_dir() else args.path.parent) / "chapter_states")
    res = write_chapter_states(snaps, out_dir)
    print(json.dumps({"out_dir": str(out_dir), **res}, ensure_ascii=False))


def _run_comic_vision(args: argparse.Namespace, out_dir: Path) -> Dict[str, Any]:
    """影像層檢查。只在 --comic-vision 時呼叫，失敗時記錄原因，不影響原本的腳本檢查。"""
    if not args.comic_panels or not Path(args.comic_panels).is_dir():
        return {"status": "BLOCKED", "reason": "需要 --comic-panels 指向成品圖資料夾"}
    draft = Path(__file__).resolve().parent.parent / "modules_draft" / "comic_vision"
    if str(draft) not in sys.path:
        sys.path.insert(0, str(draft))
    try:
        from comic_vision import analyze_comic
        from comic_vision.checklist import build_trait_checklist
        from comic_vision.judge_jobs import split_judge_jobs
    except Exception as exc:
        return {"status": "BLOCKED", "reason": f"無法載入 comic_vision：{exc}"}
    vis_dir = out_dir / "comic_vision"
    script = args.path if args.path.is_file() and args.path.suffix == ".json" else None
    res = analyze_comic(args.comic_panels, script_path=script, model_sheet_dir=args.model_sheets, out_dir=vis_dir)
    out: Dict[str, Any] = {"status": "RUN", "version": res["version"], "cost": res["cost"],
                           "issues": len(res["issues"]), "candidates": len(res["candidates"]),
                           "result": str(vis_dir / "result.json")}
    if getattr(args, "trait_checklist", False):
        ck = build_trait_checklist(args.comic_panels, vis_dir / "trait_checklist", model_sheet_dir=args.model_sheets, traits_path=args.traits)
        out["trait_checklist"] = {"status": "RUN" if ck["subjects"] else "BLOCKED",
                                  "traits_source": ck["traits_source"], "cost": ck["cost"],
                                  "questions": str(vis_dir / "trait_checklist" / "questions.md")}
        if getattr(args, "trait_jobs", False) and ck["subjects"]:
            jobs_dir = vis_dir / "trait_checklist" / "judge_jobs"
            man = split_judge_jobs(vis_dir / "trait_checklist", jobs_dir,
                                   max_panels=getattr(args, "trait_job_panels", 3) or 3,
                                   max_questions=getattr(args, "trait_job_max_questions", 40) or 40)
            out["trait_checklist"]["judge_jobs"] = {"dir": str(jobs_dir), "job_count": man["job_count"],
                                                   "max_job_questions": man["max_job_questions"],
                                                   "jobs": [{"job_id": j["job_id"], "panels": j["panels"],
                                                             "questions": j["questions"]} for j in man["jobs"]]}
    return out


def _check_runtime_modules(args: argparse.Namespace) -> List[str]:
    """Packaging check: detect missing or broken runtime modules before writing output."""
    import importlib

    root = Path(__file__).resolve().parent.parent
    checks = []
    required_files = []
    if args.cmd == "novel":
        checks += [
            ("modules_draft.ledger.ledger", "modules_draft/ledger/ledger.py", ("run_ledger_check",)),
            ("modules_draft.ledger.retrieval", "modules_draft/ledger/retrieval.py", ("ParagraphIndex",)),
            ("modules_draft.timeline", "modules_draft/timeline/__init__.py", ("analyze_work", "candidates_to_ai_requests")),
            ("modules_draft.timeline.timeline", "modules_draft/timeline/timeline.py", ("analyze_work", "candidates_to_ai_requests")),
            ("modules_draft.retrieval.hybrid", "modules_draft/retrieval/hybrid.py", ("DocChunk",)),
            ("modules_draft.retrieval.temporal_graph", "modules_draft/retrieval/temporal_graph.py", ("TemporalStoryGraph",)),
            ("resources_draft.loader", "resources_draft/loader.py", ("load_resources",)),
        ]
        required_files += [
            "modules_draft/ledger/__init__.py",
            "modules_draft/ledger/checkers.py",
            "modules_draft/ledger/extractor.py",
            "modules_draft/ledger/judge.py",
            "modules_draft/ledger/schema.py",
            "modules_draft/retrieval/__init__.py",
            "modules_draft/retrieval/nli_filter.py",
            "modules_draft/retrieval/pipeline.py",
            "diaolong_pkg/resources/style_lexicon.json",
        ]
    if args.cmd == "comic" and getattr(args, "comic_vision", False):
        draft = root / "modules_draft" / "comic_vision"
        if str(draft) not in sys.path:
            sys.path.insert(0, str(draft))
        checks += [
            ("comic_vision", "modules_draft/comic_vision/comic_vision/__init__.py", ("analyze_comic",)),
            ("comic_vision.checklist", "modules_draft/comic_vision/comic_vision/checklist.py", ("build_trait_checklist",)),
            ("comic_vision.judge_jobs", "modules_draft/comic_vision/comic_vision/judge_jobs.py", ("split_judge_jobs",)),
        ]

    missing: List[str] = []
    if checks and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    for rel in required_files:
        if not (root / rel).is_file():
            missing.append(f"{rel}: 檔案不存在")
    for name, rel, attrs in checks:
        expected = root / rel
        try:
            if not expected.is_file():
                raise FileNotFoundError(f"檔案不存在：{expected}")
            mod = importlib.import_module(name)
            actual = getattr(mod, "__file__", None)
            if not actual or Path(actual).resolve() != expected.resolve():
                raise ImportError(f"載入的不是目前目錄中的模組：{actual}")
            for attr in attrs:
                if not hasattr(mod, attr):
                    raise ImportError(f"缺少 {attr}")
            if name == "resources_draft.loader":
                mod.load_resources(root / "resources_draft")
        except Exception as exc:
            missing.append(f"{name} ({rel}): {type(exc).__name__}: {exc}")
    return missing


def main() -> None:
    parser = argparse.ArgumentParser(prog="diaolong", description="雕龍（Diaolong）— 文組用創作編譯器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    for mod in ("novel", "comic", "anim"):
        p = sub.add_parser(mod, help=f"編譯 {mod} 作品")
        p.add_argument("path", type=Path, help="作品目錄或 JSON/文字檔路徑")
        p.add_argument("--out-dir", type=Path, default=None, help="輸出目錄")
        p.add_argument("--token-budget", type=int, default=None, help="AI 判讀 token 上限；預設不限制，封包一律附完整正文。只有明確設定而且預算不足時，才會降級為壓縮或只留標記段落，並在 stderr 大聲警告")
        p.add_argument("--incremental", action="store_true", help="僅重檢新增／異動章節及相鄰窗（±1章）")
        p.add_argument("--prose-sweep", action="store_true", help="啟用壓縮段落批次 AI 語句快篩（legacy 模式用；unified 模式已內建全章覆蓋）")
        p.add_argument("--packet-mode", choices=("unified", "legacy"), default="unified", help="AI 封包模式：unified（每章分塊單一整合封包，預設）或 legacy（逐規則窄封包）")
        p.add_argument("--active-range", type=str, default=None, help="僅評測指定章序範圍（例如 140-144），其餘章節僅作前文脈絡與帳本來源")
        p.add_argument("--vectors", action="store_true", help="啟用本機 ONNX 向量語意檢索（modules_draft/ledger）")
        p.add_argument("--novel-chapter", type=Path, default=None, help="（條漫／動畫）對應原著小說章節檔")
        p.add_argument("--bible", type=Path, default=None, help="作品設定集（bible.json、bible.md 或作品目錄），作為第 0 章權威設定載入")
        p.add_argument("--chapter-states", type=Path, default=None, help="（小說）作者維護的逐章狀態快照目錄 chapter_states/")
        p.add_argument("--write-chapter-states", type=Path, default=None, help="（小說）把本次產生的逐章狀態快照寫到指定目錄（不覆蓋作者標記為 writer 的快照）")
        p.add_argument("--model-sheets", type=Path, default=None, help="（條漫／動畫）定稿圖資料夾，併入設定集的定稿圖清單")
        p.add_argument("--comic-vision", action="store_true", help="（條漫）另外對成品圖做影像層檢查，預設關閉")
        p.add_argument("--comic-panels", type=Path, default=None, help="（條漫）成品圖資料夾，內含 p01.jpg 等；搭配 --comic-vision")
        p.add_argument("--trait-checklist", action="store_true", help="（條漫）搭配 --comic-vision，依設定圖固定特徵產生逐格放大圖、相鄰格比較條、鏡像對照與問題清單")
        p.add_argument("--trait-jobs", action="store_true", help="（條漫）搭配 --trait-checklist，把固定特徵清單拆成每份 1–3 格、最多約 40 題的小份判讀工作，並附合併用的 manifest.json")
        p.add_argument("--trait-job-panels", type=int, default=3, help="（條漫）每份判讀工作最多幾格，預設 3")
        p.add_argument("--trait-job-max-questions", type=int, default=40, help="（條漫）每份判讀工作最多幾題，預設 40")
        p.add_argument("--traits", type=Path, default=None, help="（條漫）固定特徵說明（traits.json 或 MODEL-TRAITS.md／NOTES.md）；未指定時從 --model-sheets 尋找")
        p.add_argument("--packet", action="store_true", help="（小說）額外輸出精簡審稿封包 review_packet.md 與 review_packet.json（含 ±1 句引文與逐章濃縮帳本）")
        p.add_argument("--judge", choices=["none", "local"], default="none", help="（小說）選用本地免費 CPU LLM 兩階段語意驗證（local＝使用 llama.cpp + Qwen3 GGUF）")
        p.add_argument("--local-model", type=Path, default=None, help="（小說）搭配 --judge local 指定 GGUF 模型路徑（預設自動尋找 /workspace/models/Qwen3.5-4B-Q4_K_M.gguf 或 Qwen3-4B-Q4_K_M.gguf）")
        p.add_argument("--feature-index", action="store_true", help="（小說）啟用不用生成模型的關係索引提名（碑名／稱呼、知情來源、視線、包覆、遮蔽尺度、命名順序），含證據防護與能力帳本；輸出 relation_trace.jsonl")
        p.add_argument("--object-state", action="store_true", help="（小說）搭配 --feature-index：加入物件狀態關係（實驗，預設關閉）")
        p.add_argument("--time-relation", action="store_true", help="（小說）搭配 --feature-index：加入時間區間關係（實驗，預設關閉）")
        p.add_argument("--names-check", action="store_true", help="（小說）搭配 --feature-index：加入人名用字索引。預設只記錄弱候選，不顯示")
        p.add_argument("--names-weak-review", action="store_true", help="（小說）搭配 --names-check：把身分未確認的近似姓名也列為複查")
        p.add_argument("--relation-mode", choices=["writing", "manuscript"], default="manuscript", help="（小說）搭配 --feature-index：writing＝邊寫，只用候選以前的句子；manuscript＝完稿，可回查後文")
        p.add_argument("--pass1-ids", action="store_true", help="（小說）Pass 1 只從可見句子編號清單選 current_sid、prior_sid 與關係碼，引文由程式從原稿回填；邊寫模式逐段前綴送出，後句不進入較早句的提示")
        p.add_argument("--deterministic", action="store_true", help="（小說）評測用確定模式：llama-server 固定 --seed 42、-np 1，並在 run_manifest.json 記錄設定")
        p.add_argument("--judge-format", choices=["auto", "default", "finetuned", "finetuned-binary"], default="auto", help="（小說）本地覆核提示格式：finetuned＝C/S/U 三分類訓練格式；finetuned-binary＝舊版微調二分類 JSON 格式；auto＝模型檔名含 csu 時選 finetuned，其餘檔名含 diaolong 或 judge 時選 finetuned-binary，否則 default")

    pv = sub.add_parser("verify", help="反向核驗 AI 回覆並合併診斷")
    pv.add_argument("lint_json", type=Path)
    pv.add_argument("ai_responses", type=Path)
    pv.add_argument("--source", type=Path, default=None, help="原著章節目錄（用於核驗引錨）")
    pv.add_argument("--cache", type=Path, default=None)
    pv.add_argument("--out", type=Path, default=None)

    pt = sub.add_parser("tool", help="直接呼叫雕龍程式碼工具查帳")
    pt.add_argument("source", type=Path)
    pt.add_argument("tool_name", choices=["find_mentions", "chapter_stats", "entity_state_at", "verify_quote"])
    pt.add_argument("--arg", required=True)
    pt.add_argument("--arg2", default="")

    sub.add_parser("rules", help="列出所有已註冊模組與規則碼")

    pb = sub.add_parser("bible", help="作品設定集工具：template／convert／render／validate")
    pb.add_argument("action", choices=["template", "convert", "render", "validate"])
    pb.add_argument("path", type=Path, nargs="?", default=None, help="設定集檔案或作品目錄")
    pb.add_argument("--out", type=Path, default=None, help="輸出檔案（template／render）")
    pb.add_argument("--out-dir", type=Path, default=None, help="輸出目錄（convert，預設為作品目錄）")
    pb.add_argument("--model-sheets", type=Path, default=None, help="定稿圖資料夾")

    ps = sub.add_parser("state", help="逐章狀態快照：extract 產生 chapter_states/<章>.json 與累積狀態表")
    ps.add_argument("action", choices=["extract"])
    ps.add_argument("path", type=Path, help="章節目錄")
    ps.add_argument("--bible", type=Path, default=None)
    ps.add_argument("--out-dir", type=Path, default=None)

    pf = sub.add_parser("facts", help="從目標章之前的章節抽出事實表（確定性，不呼叫模型）")
    pf.add_argument("path", type=Path, help="章節目錄")
    pf.add_argument("--chapter", type=int, required=True, help="目標章序號")
    pf.add_argument("--cap", type=int, default=1500, help="事實表字數上限")
    pf.add_argument("--extractor", type=int, choices=[1, 2], default=2, help="1 為第一版標記抽取，2 為放寬後的抽取")
    pf.add_argument("--out", type=Path, default=None, help="輸出 JSON；省略則印到標準輸出")

    pk = sub.add_parser("packets", help="把 ai_requests.jsonl 分成 N 組給平行判讀者，或合併各組判讀結果")
    pk.add_argument("action", choices=["split", "merge"])
    pk.add_argument("path", type=Path, help="split：執行輸出目錄或 ai_requests.jsonl；merge：split 產生的目錄")
    pk.add_argument("--split", type=int, default=None, help="分成幾組（split 用）；不指定時，預設每部作品每 5 章以內一位判讀者")
    pk.add_argument("--max-chapters", type=int, default=5, help="預設分組時，每位判讀者最多負責同一部作品的幾章（預設 5）")
    pk.add_argument("--out-dir", type=Path, default=None, help="split 輸出目錄（預設在來源旁的 packet_groups/）")
    pk.add_argument("--out", type=Path, default=None, help="merge 輸出檔（預設 <path>/merged_responses.jsonl）")

    pj = sub.add_parser("judge", help="使用 OpenAI 相容 API 判讀 ai_requests.jsonl（金鑰由環境變數讀取）")
    pj.add_argument("requests_jsonl", type=Path, help="雕龍產生的 ai_requests.jsonl 路徑")
    pj.add_argument("--out", type=Path, default=None, help="輸出 ai_responses.jsonl 路徑（預設與輸入同目錄）")
    pj.add_argument("--api-base", type=str, default=None, help="OpenAI 相容 API 網址（預設讀 config.toml 或 DIAOLONG_API_BASE）")
    pj.add_argument("--model", type=str, default=None, help="模型名稱（預設讀 config.toml 或 DIAOLONG_MODEL）")
    pj.add_argument("--api-key-env", type=str, default=None, help="存放金鑰的環境變數名稱（預設 DIAOLONG_API_KEY）")
    pj.add_argument("--config", type=Path, default=None, help="設定檔路徑（選用，TOML 格式）")

    pcmp = sub.add_parser("compare", help="將盲審／人工硬傷清單與雕龍 lint.json 比對，計算召回率與漏抓清單")
    pcmp.add_argument("--findings", type=Path, required=True, help="盲審硬傷清單路徑（JSON 或 Markdown）")
    pcmp.add_argument("--report", type=Path, required=True, help="雕龍輸出目錄或 lint.json 路徑")
    pcmp.add_argument("--out", type=Path, default=None, help="選用：輸出比對報告路徑（.json 或 .md）")

    pev = sub.add_parser("eval", help="植入錯誤答案卷產生器與分層評測框架（量測精確率／召回率／乾淨章誤報率）")
    pev.add_argument("--synthetic", action="store_true", help="產生 6 大類合成正例＋負例基準組並執行評測")
    pev.add_argument("--chapters", type=Path, default=None, help="對指定乾淨章節目錄做單點擾動植入並執行評測")
    pev.add_argument("--suite", type=Path, default=None, help="讀取既有封存基準組 JSON 並執行評測")
    pev.add_argument("--per-category", type=int, default=5, help="合成模式每類正例／負例組數（預設 5）")
    pev.add_argument("--seed", type=int, default=42, help="隨機種子（預設 42）")
    pev.add_argument("--save-suite", type=Path, default=None, help="選用：將封存後的基準組答案卷寫出至指定 JSON")
    pev.add_argument("--out", type=Path, default=None, help="選用：輸出評測報告路徑（.json 或 .md）")

    for flag_parser in [parser, *sub.choices.values()]:
        flag_parser.add_argument(
            "--allow-missing-modules",
            action="store_true",
            default=argparse.SUPPRESS,
            help="允許在缺少外掛模組時繼續執行（結果會不完整；預設直接停止並回報錯誤）",
        )

    args = parser.parse_args()

    if args.cmd == "eval":
        from .injector import generate_synthetic_suite, inject_into_chapters
        from .eval_harness import evaluate_suite, render_eval_md
        if args.suite:
            suite = json.loads(args.suite.read_text("utf-8"))
        elif args.chapters:
            chs = novel.load_novel_chapters(args.chapters)
            suite = inject_into_chapters(chs, seed=args.seed)
        else:
            suite = generate_synthetic_suite(per_category=args.per_category, seed=args.seed)
        if args.save_suite:
            args.save_suite.parent.mkdir(parents=True, exist_ok=True)
            args.save_suite.write_text(json.dumps(suite, ensure_ascii=False, indent=2), "utf-8")
        ev_res = evaluate_suite(suite)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            if args.out.suffix.lower() == ".md":
                args.out.write_text(render_eval_md(ev_res), "utf-8")
            else:
                args.out.write_text(json.dumps(ev_res, ensure_ascii=False, indent=2), "utf-8")
        print(json.dumps({
            "suite_mode": ev_res["suite_mode"],
            "suite_hash": ev_res["suite_hash"],
            "total_cases": ev_res["total_cases"],
            "counts": ev_res["counts"],
            "overall": ev_res["overall"],
            "by_category": ev_res["by_category"],
            "clean_fp_count": len(ev_res["clean_fp_ledger"]),
            "elapsed_ms": ev_res["elapsed_ms"],
        }, ensure_ascii=False, indent=2))
        return

    if args.cmd == "compare":
        from .compare import parse_panel_findings, compare_findings_to_report, render_compare_md
        findings = parse_panel_findings(args.findings)
        cmp_res = compare_findings_to_report(findings, args.report)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            if args.out.suffix.lower() == ".md":
                args.out.write_text(render_compare_md(cmp_res), "utf-8")
            else:
                args.out.write_text(json.dumps(cmp_res, ensure_ascii=False, indent=2), "utf-8")
        print(json.dumps({
            "total_panel_errors": cmp_res["total_panel_errors"],
            "caught_count": cmp_res["caught_count"],
            "missed_count": cmp_res["missed_count"],
            "recall": cmp_res["recall"],
            "diaolong_total_flags": cmp_res["diaolong_total_flags"],
            "diaolong_only_count": cmp_res["diaolong_only_count"],
            "caught": cmp_res["caught"],
            "misses": cmp_res["misses"],
            "diaolong_only": cmp_res["diaolong_only"],
        }, ensure_ascii=False, indent=2))
        return

    if args.cmd == "packets":
        from .packets import split_packets, merge_responses
        if args.action == "split":
            info = split_packets(args.path, args.split, args.out_dir, max_chapters=args.max_chapters)
        else:
            info = merge_responses(args.path, args.out)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    if args.cmd == "judge":
        from .config import load_config
        from .llm_client import judge_requests_file
        cfg = load_config(args.config)
        ai_cfg = cfg["ai"]
        out_path = args.out or (args.requests_jsonl.parent / "ai_responses.jsonl")
        info = judge_requests_file(
            args.requests_jsonl,
            out_path,
            api_base=args.api_base or ai_cfg["api_base"],
            model=args.model or ai_cfg["model"],
            api_key_env=args.api_key_env or ai_cfg["api_key_env"],
            timeout_sec=int(ai_cfg.get("timeout_sec", 120)),
            temperature=float(ai_cfg.get("temperature", 0.1)),
        )
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return

    if args.cmd == "facts":
        from .fact_sheet import build_fact_sheet
        from .r5_sentences import split_chapters
        chapters = novel.load_novel_chapters(args.path)
        sheet = build_fact_sheet(split_chapters(chapters), args.chapter, args.cap, version=args.extractor)
        text = json.dumps(sheet, ensure_ascii=False, indent=2)
        if args.out:
            args.out.write_text(text + chr(10), encoding="utf-8")
        else:
            print(text)
        return

    if args.cmd == "bible":
        _bible_command(args)
        return

    if args.cmd == "state":
        _state_command(args)
        return

    if args.cmd == "rules":
        print(json.dumps(list_rules(), ensure_ascii=False, indent=2))
        return

    if args.cmd == "tool":
        chaps = novel.load_novel_chapters(args.source)
        ctx = novel.NovelContext(chaps)
        tb = ctx.make_toolbox()
        if args.tool_name == "find_mentions":
            out = tb.find_mentions(args.arg)
        elif args.tool_name == "chapter_stats":
            out = tb.chapter_stats(int(args.arg))
        elif args.tool_name == "entity_state_at":
            out = tb.entity_state_at(int(args.arg))
        else:
            out = {"ok": tb.verify_quote(int(args.arg), args.arg2)}
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    if args.cmd == "verify":
        tb = None
        if args.source and args.source.exists():
            chaps = novel.load_novel_chapters(args.source)
            tb = novel.NovelContext(chaps).make_toolbox()
        refine_out = args.lint_json.parent / "ai_refine_requests.jsonl"
        merged = verify_and_merge_ai_responses(
            args.lint_json, args.ai_responses, toolbox=tb,
            cache_path=args.cache, out_path=args.out, refine_out_path=refine_out,
        )
        print(json.dumps({
            "severity_counts": merged["severity_counts"],
            "reported_severity_counts": merged.get("reported_severity_counts", {}),
            "statistical_note_count": merged.get("statistical_note_count", 0),
            "source_counts": merged["source_counts"],
            "hybrid_stats": merged.get("hybrid_stats", {}),
        }, ensure_ascii=False, indent=2))
        return

    missing_modules = _check_runtime_modules(args)
    if missing_modules:
        details = "\n".join(f"  - {item}" for item in missing_modules)
        if getattr(args, "allow_missing_modules", False):
            print(f"警告：以下執行模組無法載入，已依 --allow-missing-modules 繼續執行，結果可能不完整：\n{details}", file=sys.stderr)
        else:
            print(f"錯誤：以下執行模組無法載入，已停止執行：\n{details}\n請補齊缺少的檔案後重試；若確定要在缺少模組的情況下執行，請加上 --allow-missing-modules。", file=sys.stderr)
            raise SystemExit(2)

    out_dir = args.out_dir or (args.path.parent if args.path.is_file() else args.path.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "ai_cache.json"

    if args.cmd == "novel":
        chapters = novel.load_novel_chapters(args.path)
        active_seqs = None
        unchanged = 0
        if args.incremental:
            active_seqs, unchanged = compute_incremental_seqs(chapters, out_dir / ".chapter_hashes.json")
        if args.active_range:
            parts = args.active_range.split("-")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                lo, hi = int(parts[0]), int(parts[1])
                range_seqs = {c["seq"] for c in chapters if lo <= c["seq"] <= hi}
                active_seqs = range_seqs if active_seqs is None else (active_seqs & range_seqs)
        prose_sweep = bool(args.prose_sweep or os.environ.get("DIAOLONG_PROSE_SWEEP") == "1")
        enable_vectors = bool(args.vectors or os.environ.get("DIAOLONG_LEDGER_VECTORS") == "1")
        work_title = chapters[0].get("work_title", args.path.name) if chapters else args.path.name
        ctx = novel.NovelContext(
            chapters,
            active_seqs=active_seqs,
            prose_sweep=prose_sweep,
            packet_mode=args.packet_mode,
            work_id=args.path.name,
            enable_vectors=enable_vectors,
            bible=_load_bible_arg(args.bible),
            chapter_states_dir=args.chapter_states,
        )
        tb = ctx.make_toolbox()
        res = run_hybrid_checks("novel", ctx, toolbox=tb, cache_path=cache_path, token_budget=args.token_budget, packet_mode=args.packet_mode)
        if getattr(args, "pass1_ids", False):
            os.environ["DIAOLONG_PASS1_IDS"] = "1"
            os.environ["DIAOLONG_RELATION_MODE"] = getattr(args, "relation_mode", "manuscript")
        local_judge_stats = None
        if getattr(args, "judge", "none") == "local":
            from .local_judge import run_local_judge
            lj_diags, local_judge_stats = run_local_judge(ctx, model_path=getattr(args, "local_model", None), prompt_format=getattr(args, "judge_format", "auto"))
            llm_background = []
            if os.environ.get("DIAOLONG_LLM_BACKGROUND", "1") == "1":
                # Round 5: a generative Pass 2 "C" alone stays in the background record.
                for ld in lj_diags:
                    llm_background.append(ld.to_dict())
                local_judge_stats = dict(local_judge_stats or {})
                local_judge_stats["llm_background_count"] = len(llm_background)
                (out_dir / "llm_background.json").write_text(json.dumps(llm_background, ensure_ascii=False, indent=2), "utf-8")
                lj_diags = []
            for ld in lj_diags:
                ld_dict = ld.to_dict()
                res["diagnostics"].append(ld_dict)
                res["reported_issues"].append(ld_dict)
                res["severity_counts"][ld.severity] = res["severity_counts"].get(ld.severity, 0) + 1
                res["reported_severity_counts"][ld.severity] = res["reported_severity_counts"].get(ld.severity, 0) + 1
                res["source_counts"]["ai"] = res["source_counts"].get("ai", 0) + 1
        relation_stats = None
        if getattr(args, "feature_index", False):
            from .r5_pipeline import run as run_relation_pipeline, book_rows_from_sentences
            from .r5_sentences import split_chapters
            _sents = split_chapters(chapters)
            _rows = book_rows_from_sentences(_sents)
            _llm = None
            _srcs = ["feature_index", "relation_paths"]
            _rules = None
            if getattr(args, "object_state", False):
                _srcs.append("object_state")
            if getattr(args, "time_relation", False):
                _srcs.append("time_relation")
            if getattr(args, "bible", None):
                from .bible_checks import bible_contact_rules
                _rules = bible_contact_rules(args.bible)
                if _rules:
                    _srcs.append("bible_ledger")
            _rp = os.environ.get("DIAOLONG_REPLAY_LOG")
            relation_stats = run_relation_pipeline(_rows, _sents, args.relation_mode, _srcs, _llm, bible_rules=_rules)
            if getattr(args, "names_check", False):
                from .r6_names.names import NameIndex
                _nrows = [{"sid": x["sid"], "uid": x["sid"], "chapter": str(x["chapter"]), "para": str(x["para"]), "text": x["text"]} for x in _sents]
                _nmode = "live" if args.relation_mode == "writing" else "final"
                _nfind, _nstats = NameIndex().update(_nrows, _nmode, bool(getattr(args, "names_weak_review", False)))
                (out_dir / "name_trace.json").write_text(json.dumps({"stats": _nstats, "findings": _nfind}, ensure_ascii=False, indent=2), "utf-8")
            with open(out_dir / "relation_trace.jsonl", "w", encoding="utf-8") as _f:
                for _r in relation_stats["trace"]:
                    _f.write(json.dumps(_r, ensure_ascii=False) + "\n")
            relation_stats = {k: v for k, v in relation_stats.items() if k not in ("trace", "ledger")}
        if getattr(args, "deterministic", False):
            os.environ.setdefault("DIAOLONG_LLAMA_SEED", "42")
        cost_log = build_cost_log(chapters, res, unchanged_count=unchanged, active_seqs=active_seqs)
        from .continuity_v16 import canonical_content_hash
        content_payload = {
            "chapters": [{"seq": c["seq"], "paragraphs": c.get("paragraphs", [])} for c in sorted(chapters, key=lambda x: x["seq"])],
            "reported_issues": res["reported_issues"],
        }
        report = {
            "compiler": f"雕龍 (Diaolong) v{__version__}",
            "content_hash": canonical_content_hash(content_payload),
            "module": "novel",
            "work_title": work_title,
            "chapter_count": len(chapters),
            "total_chars": cost_log["total_chars"],
            "severity_counts": res["severity_counts"],
            "reported_severity_counts": res["reported_severity_counts"],
            "statistical_note_count": res["statistical_note_count"],
            "source_counts": res["source_counts"],
            "hybrid_stats": res["hybrid_stats"],
            "cost_log": cost_log,
            "depth_warning": ((res.get("hybrid_stats") or {}).get("coverage_report") or {}).get("depth_warning", ""),
            "code_format_findings": [
                d for d in res["diagnostics"]
                if d.get("code") == "N-R2-MD" or (d.get("code") == "N-ARTIFACT" and "Markdown" in (d.get("message") or ""))
            ],
            "reported_issues": res["reported_issues"],
            "statistical_notes": res["statistical_notes"],
            "diagnostics": res["diagnostics"],
        }
        (out_dir / "lint.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
        (out_dir / "cost_log.json").write_text(json.dumps(cost_log, ensure_ascii=False, indent=2), "utf-8")
        write_summaries_md(ctx.summaries, out_dir / "summaries.md", work_title)
        packet_info = None
        if getattr(args, "packet", False):
            from .review_packet import write_review_packet
            packet_info = write_review_packet(ctx, res["reported_issues"], out_dir, work_title=work_title)
        if args.write_chapter_states:
            from .chapter_state import write_chapter_states
            write_chapter_states(getattr(ctx, "chapter_states", []) or [], args.write_chapter_states)
        for stale in ("ai_requests.jsonl", "ai_tasks.jsonl"):
            if (out_dir / stale).exists() and not res["pending_ai_requests"]:
                (out_dir / stale).unlink()
        if res["pending_ai_requests"]:
            for name in ("ai_requests.jsonl", "ai_tasks.jsonl"):
                with (out_dir / name).open("w", encoding="utf-8") as f:
                    for req in res["pending_ai_requests"]:
                        f.write(json.dumps(req, ensure_ascii=False) + "\n")
        summary_out = {
            "work_title": work_title,
            "chapters": len(chapters),
            "content_hash": report["content_hash"],
            "reported_severity_counts": res["reported_severity_counts"],
            "statistical_note_count": res["statistical_note_count"],
            "cost_log": cost_log,
        }
        if relation_stats is not None:
            report["relation_index_stats"] = relation_stats
        if getattr(args, "deterministic", False) or relation_stats is not None:
            import hashlib as _hl
            manifest = {
                "deterministic": bool(getattr(args, "deterministic", False)),
                "llama_seed": os.environ.get("DIAOLONG_LLAMA_SEED"),
                "llama_threads": os.environ.get("DIAOLONG_LLAMA_THREADS", "8"),
                "llama_extra": os.environ.get("DIAOLONG_LLAMA_EXTRA", ""),
                "python_hash_seed": os.environ.get("PYTHONHASHSEED"),
                "sentence_split": "r4-sent-v1",
                "relation_mode": getattr(args, "relation_mode", None) if relation_stats is not None else None,
                "relation_sources": (relation_stats or {}).get("sources", []) if relation_stats is not None else [],
                "judge": getattr(args, "judge", "none"),
                "note": "relation index is deterministic; generative Pass 1/Pass 2 on CPU llama.cpp is not bit-stable",
            }
            (out_dir / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
            report["run_manifest"] = manifest
        if local_judge_stats is not None:
            report["local_judge_stats"] = local_judge_stats
            (out_dir / "lint.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
            summary_out["local_judge_stats"] = local_judge_stats
        if packet_info is not None:
            summary_out["review_packet"] = packet_info
        print(json.dumps(summary_out, ensure_ascii=False, indent=2))
        return

    if args.cmd == "comic":
        spec = comic.load_comic_spec(args.path, args.novel_chapter)
        visual_ref = None
        if args.bible:
            from .bible_media import build_visual_reference, handoff_to_vision_module, write_visual_reference
            _b = _load_bible_arg(args.bible)
            visual_ref = build_visual_reference(_b, args.model_sheets)
            visual_ref["vision_module"] = handoff_to_vision_module(visual_ref, args.path if args.path.is_dir() else args.path.parent)
            spec["_bible_visual_reference"] = visual_ref
            write_visual_reference(visual_ref, out_dir / "model_sheet_refs.json")
        res = run_hybrid_checks("comic", spec, cache_path=cache_path, token_budget=args.token_budget)
        report = {"compiler": f"雕龍 (Diaolong) v{__version__}", "module": "comic", "source": str(args.path), **res}
        if visual_ref is not None:
            report["bible_visual_reference"] = {"subjects": {k: len(v["model_sheets"]) for k, v in visual_ref["subjects"].items()}, "model_sheet_count": len(visual_ref["all_model_sheets"]), "missing_files": visual_ref["missing_files"], "vision_module": visual_ref["vision_module"], "file": str(out_dir / "model_sheet_refs.json")}
        if getattr(args, "comic_vision", False):
            report["comic_vision"] = _run_comic_vision(args, out_dir)
        (out_dir / "lint.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
        if res["pending_ai_requests"]:
            with (out_dir / "ai_requests.jsonl").open("w", encoding="utf-8") as f:
                for req in res["pending_ai_requests"]:
                    f.write(json.dumps(req, ensure_ascii=False) + "\n")
        print(json.dumps({"module": "comic", "severity_counts": res["severity_counts"], "hybrid_stats": res["hybrid_stats"]}, ensure_ascii=False, indent=2))
        return

    if args.cmd == "anim":
        spec = anim.load_anim_spec(args.path, args.novel_chapter)
        visual_ref = None
        if args.bible:
            from .bible_media import build_visual_reference, handoff_to_vision_module, write_visual_reference
            _b = _load_bible_arg(args.bible)
            visual_ref = build_visual_reference(_b, args.model_sheets)
            visual_ref["vision_module"] = handoff_to_vision_module(visual_ref, args.path if args.path.is_dir() else args.path.parent)
            spec["_bible_visual_reference"] = visual_ref
            write_visual_reference(visual_ref, out_dir / "model_sheet_refs.json")
        res = run_hybrid_checks("anim", spec, cache_path=cache_path, token_budget=args.token_budget)
        report = {"compiler": f"雕龍 (Diaolong) v{__version__}", "module": "anim", "source": str(args.path), **res}
        if visual_ref is not None:
            report["bible_visual_reference"] = {"subjects": {k: len(v["model_sheets"]) for k, v in visual_ref["subjects"].items()}, "model_sheet_count": len(visual_ref["all_model_sheets"]), "missing_files": visual_ref["missing_files"], "vision_module": visual_ref["vision_module"], "file": str(out_dir / "model_sheet_refs.json")}
        (out_dir / "lint.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
        if res["pending_ai_requests"]:
            with (out_dir / "ai_requests.jsonl").open("w", encoding="utf-8") as f:
                for req in res["pending_ai_requests"]:
                    f.write(json.dumps(req, ensure_ascii=False) + "\n")
        print(json.dumps({"module": "anim", "severity_counts": res["severity_counts"], "hybrid_stats": res["hybrid_stats"]}, ensure_ascii=False, indent=2))
        return


if __name__ == "__main__":
    main()
