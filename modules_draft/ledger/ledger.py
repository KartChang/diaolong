"""High-level Story-State Ledger engine & diaolong_pkg pluggable integration API."""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .checkers import run_continuity_checks
from .extractor import build_ledger
from .judge import export_ai_requests, load_ai_responses, verify_and_merge
from .retrieval import ParagraphIndex
from .schema import StoryLedger


def run_ledger_check(
    work_id: str,
    chapters: Sequence[Dict[str, Any]],
    *,
    work_title: str = "",
    genre_override: Optional[str] = None,
    active_seqs: Optional[set] = None,
    enable_vectors: bool = True,
    ledger_path: Optional[Path | str] = None,
    index_db_path: Optional[Path | str] = None,
    max_ai_chars: Optional[int] = None,
    max_ai_requests: Optional[int] = None,
    include_timeline_plugin: bool = True,
    include_vector_restate: bool = True,
) -> Dict[str, Any]:
    """End-to-end Stage 1: build/update ledger + index paragraphs + emit ranked AI continuity packets."""
    t0 = time.perf_counter()
    existing = StoryLedger.load(ledger_path) if (ledger_path and Path(ledger_path).exists()) else None
    ledger = build_ledger(
        work_id=work_id,
        chapters=chapters,
        work_title=work_title,
        genre_override=genre_override,
        existing_ledger=existing,
    )
    if ledger_path:
        ledger.save(ledger_path)

    index = ParagraphIndex(work_id=work_id, enable_vectors=enable_vectors, db_path=index_db_path)
    idx_stats = index.index_chapters(chapters)

    check_res = run_continuity_checks(
        ledger=ledger,
        chapters=chapters,
        index=index,
        active_seqs=active_seqs,
        max_ai_chars=max_ai_chars,
        max_ai_requests=max_ai_requests,
        include_timeline_plugin=include_timeline_plugin,
        include_vector_restate=include_vector_restate,
    )
    elapsed = round(time.perf_counter() - t0, 4)
    check_res["stats"]["cpu_wall_sec"] = elapsed
    check_res["stats"]["embed_sec"] = round(index.embed_time_sec, 4)
    check_res["stats"]["index_stats"] = idx_stats
    check_res["stats"]["ledger_stats"] = ledger.stats()
    return {
        "ledger": ledger,
        "index": index,
        **check_res,
    }


def check_h4_ledger(ctx: Any, *, force: bool = False) -> Tuple[List[Any], List[Any]]:
    """Pluggable hook for diaolong_pkg/novel.py (_try_external_ledger_check).

    Opt-in via env DIAOLONG_ENABLE_LEDGER=1 (or force=True) so existing pre-recorded
    regression suites remain unaffected until explicitly enabled.
    """
    if not force and os.environ.get("DIAOLONG_ENABLE_LEDGER") != "1":
        return [], []

    # Import diaolong_pkg.core types lazily
    import sys
    rc_root = str(Path(__file__).resolve().parent.parent.parent)
    if rc_root not in sys.path:
        sys.path.insert(0, rc_root)
    from diaolong_pkg.core import AIRequest, Diagnostic

    enable_vec = os.environ.get("DIAOLONG_LEDGER_VECTORS", "1") != "0"
    res = run_ledger_check(
        work_id=getattr(ctx, "work_id", "novel"),
        chapters=ctx.chapters,
        active_seqs=getattr(ctx, "active_seqs", None),
        enable_vectors=enable_vec,
    )
    diags = [Diagnostic(**d) for d in res["diagnostics"]]
    reqs = [
        AIRequest(
            request_id=r["request_id"],
            check_code=r["check_code"],
            checklist_code=r["checklist_code"],
            module=r["module"],
            priority=r["priority"],
            location=r["location"],
            span=r["span"],
            question=r["question"],
            tool_context=r.get("tool_context", {}),
            allowed_tools=r.get("allowed_tools", []),
            content_hash=r["content_hash"],
            est_tokens=r["est_tokens"],
        )
        for r in res["ai_requests"]
    ]
    return diags, reqs


check_continuity = check_h4_ledger
