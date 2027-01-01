#!/usr/bin/env python3
"""雕龍 v17 M4：在 Held-Out 測試集上對照 Base GGUF vs Fine-Tuned GGUF 的召回率、精確率、乾淨章節誤報與耗時。"""
from __future__ import annotations

import argparse
import json
import sys
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, "/workspace/diaolong-dev")
from diaolong_pkg.injector import inject_semantic_into_chapters
from diaolong_pkg.local_judge import LocalLlamaServer, find_llama_server, run_local_judge
from diaolong_pkg.novel import NovelContext, load_novel_chapters


def eval_model_on_suite(
    model_path: Path,
    prompt_format: str,
    xiuxian_dir: Path,
    r17_dir: Path,
    aimake_heldout_dir: Path,
    threads: int = 8,
    include_r17: bool = True,
    include_aimake: bool = True,
) -> Dict[str, Any]:
    srv_bin = find_llama_server()
    report: Dict[str, Any] = {"model": model_path.name, "prompt_format": prompt_format, "sets": {}}

    with LocalLlamaServer(model_path, srv_bin, threads=threads, ctx_size=4096) as srv:
        def caller(sys_p, user_p, schema, max_tok):
            return srv.chat_json(sys_p, user_p, schema, max_tokens=max_tok)

        if xiuxian_dir.exists():
            chs = load_novel_chapters(xiuxian_dir)
            suite = inject_semantic_into_chapters(chs, seed=42, max_chapters=9)
            tp = fn = fp_clean = fp_pos = 0
            clean_s = 0.0
            for case in suite["cases"]:
                ak = case["answer_key"]
                active = None if not case["is_positive"] else {ak["chapter"]}
                ctx = NovelContext(case["chapters"], active_seqs=active)
                t0 = time.perf_counter()
                diags, _ = run_local_judge(ctx, model_path=model_path, prompt_format=prompt_format, chat_fn=caller)
                dt = round(time.perf_counter() - t0, 2)
                if not case["is_positive"]:
                    fp_clean = len(diags)
                    clean_s = dt
                    ch_fp_counts = [sum(1 for d in diags if d.location.startswith(f"Ch.{c['seq']} ")) for c in case["chapters"]]
                else:
                    hit = any(d.location == ak["error_loc"] for d in diags)
                    if hit:
                        tp += 1
                        fp_pos += max(0, len(diags) - 1)
                    else:
                        fn += 1
                        fp_pos += len(diags)
            tot_fp = fp_clean + fp_pos
            report["sets"]["xiuxian-wenji"] = {
                "clean_9ch_elapsed_s": clean_s,
                "clean_fp": fp_clean,
                "median_clean_fp_per_ch": statistics.median(ch_fp_counts) if ch_fp_counts else 0,
                "max_clean_fp_per_ch": max(ch_fp_counts) if ch_fp_counts else 0,
                "tp_exact": tp,
                "fn": fn,
                "fp_on_pos": fp_pos,
                "precision": round(tp / (tp + tot_fp), 4) if (tp + tot_fp) else 0.0,
                "recall": round(tp / (tp + fn), 4) if (tp + fn) else 0.0,
            }

        if include_r17 and r17_dir.exists():
            chs = load_novel_chapters(r17_dir)
            ctx = NovelContext(chs)
            t0 = time.perf_counter()
            diags, _ = run_local_judge(ctx, model_path=model_path, prompt_format=prompt_format, chat_fn=caller)
            report["sets"]["nupin-lingzhi-r17-clean"] = {
                "chapters": len(chs),
                "elapsed_s": round(time.perf_counter() - t0, 2),
                "clean_fp": len(diags),
            }

        if include_aimake and aimake_heldout_dir.exists():
            aimake_res: List[Dict[str, Any]] = []
            for wdir in sorted(p for p in aimake_heldout_dir.iterdir() if p.is_dir()):
                chs = load_novel_chapters(wdir)
                if len(chs) < 2:
                    continue
                suite = inject_semantic_into_chapters(chs, seed=42, max_chapters=len(chs))
                tp = fn = fp_clean = 0
                for case in suite["cases"]:
                    ak = case["answer_key"]
                    active = None if not case["is_positive"] else {ak["chapter"]}
                    ctx = NovelContext(case["chapters"], active_seqs=active)
                    diags, _ = run_local_judge(ctx, model_path=model_path, prompt_format=prompt_format, chat_fn=caller)
                    if not case["is_positive"]:
                        fp_clean = len(diags)
                    else:
                        if any(d.location == ak["error_loc"] for d in diags):
                            tp += 1
                        else:
                            fn += 1
                aimake_res.append({"work": wdir.name, "chapters": len(chs), "clean_fp": fp_clean, "tp_exact": tp, "fn": fn})
            report["sets"]["aimake-heldout"] = aimake_res

    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="對照 Base GGUF vs Fine-tuned GGUF 於 Held-Out 集表現")
    ap.add_argument("--base-model", required=True, help="Base GGUF 模型路徑")
    ap.add_argument("--finetuned-model", required=True, help="Fine-tuned GGUF 模型路徑")
    ap.add_argument("--xiuxian-dir", default="/workspace/niyi/novels/xiuxian-wenji/chapters")
    ap.add_argument("--r17-dir", default="/workspace/niyi/novels/nupin-lingzhi/snapshots/r17")
    ap.add_argument("--aimake-heldout-dir", default="/workspace/diaolong-train-expanded/heldout", help="預設使用擴充版 6 部 aimake 保留作品")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--skip-r17", action="store_true")
    ap.add_argument("--skip-aimake", action="store_true")
    ap.add_argument("--out", default="/workspace/diaolong-train/eval_base_vs_finetuned.json")
    args = ap.parse_args()

    base_rep = eval_model_on_suite(
        Path(args.base_model), "default", Path(args.xiuxian_dir), Path(args.r17_dir), Path(args.aimake_heldout_dir),
        threads=args.threads, include_r17=not args.skip_r17, include_aimake=not args.skip_aimake,
    )
    ft_rep = eval_model_on_suite(
        Path(args.finetuned_model), "finetuned", Path(args.xiuxian_dir), Path(args.r17_dir), Path(args.aimake_heldout_dir),
        threads=args.threads, include_r17=not args.skip_r17, include_aimake=not args.skip_aimake,
    )
    summary = {"base": base_rep, "finetuned": ft_rep}
    Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
