"""Unified retrieval & cross-chapter consistency pipeline for 雕龍.

Supports ablations across:
- bm25: keyword-only retrieval
- hybrid_rrf: BM25 + ONNX dense (bge-small-zh-v1.5) + RRF
- hybrid_rerank: Hybrid RRF + ONNX cross-encoder reranker (bge-reranker-base)
- temporal_graph: Entity-Item-Location-Stat-Rule Temporal Knowledge Graph
- hybrid_rerank_nli: Hybrid+Rerank candidate retrieval + ONNX Chinese NLI contradiction filter
- combined: Temporal Graph + Hybrid+Rerank+NLI -> compact AI review packets
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .hybrid import DocChunk, HybridRetriever, OnnxCrossEncoderReranker, OnnxDenseEmbedder
from .nli_filter import OnnxChineseNLI
from .temporal_graph import GraphAlert, TemporalStoryGraph

# Cue words that signal a cross-chapter state claim worth verifying via Hybrid+Rerank+NLI
_STATE_CLAIM_RE = re.compile(
    r"(?:從未|從沒|剛換|全新|絲毫無損|完好無損|早已|早就|連續|一口氣|其實是|明明|竟然|突然從|那件|那把|那只|那張|Lv.d+)"
)


@dataclass
class ConsistencyPacket:
    source: str  # temporal_graph | hybrid_rerank_nli
    alert_type: str
    chapter_seq: int
    para_idx: int
    anchor_chapter_seq: Optional[int]
    anchor_para_idx: Optional[int]
    summary: str
    target_excerpt: str
    anchor_excerpt: str
    score: float
    packet_chars: int = 0

    def __post_init__(self) -> None:
        self.packet_chars = len(self.summary) + len(self.target_excerpt) + len(self.anchor_excerpt) + 40


class RetrievalConsistencyEngine:
    """End-to-end local CPU retrieval + temporal graph + NLI consistency engine."""

    def __init__(
        self,
        use_dense: bool = True,
        use_reranker: bool = True,
        use_nli: bool = True,
        num_threads: int = 4,
    ) -> None:
        self.timing: Dict[str, float] = {}
        t0 = time.perf_counter()
        self.embedder = OnnxDenseEmbedder(num_threads=num_threads) if use_dense else None
        self.timing["load_embedder_s"] = time.perf_counter() - t0

        t1 = time.perf_counter()
        self.reranker = OnnxCrossEncoderReranker(num_threads=num_threads) if use_reranker else None
        self.timing["load_reranker_s"] = time.perf_counter() - t1

        t2 = time.perf_counter()
        self.nli = OnnxChineseNLI(num_threads=num_threads) if use_nli else None
        self.timing["load_nli_s"] = time.perf_counter() - t2

        self.retriever = HybridRetriever(embedder=self.embedder, reranker=self.reranker)
        self.graph = TemporalStoryGraph(embedder=self.embedder)

    def index_chapters(self, docs: Sequence[DocChunk]) -> None:
        self.retriever.index(docs)
        self.timing.update(self.retriever.timing)

    def run_temporal_graph(self, docs: Sequence[DocChunk]) -> List[ConsistencyPacket]:
        t0 = time.perf_counter()
        alerts: List[GraphAlert] = self.graph.build_and_check(docs)
        self.timing["temporal_graph_s"] = time.perf_counter() - t0
        return [
            ConsistencyPacket(
                source="temporal_graph",
                alert_type=a.alert_type,
                chapter_seq=a.chapter_seq,
                para_idx=a.para_idx,
                anchor_chapter_seq=a.anchor_chapter_seq,
                anchor_para_idx=a.anchor_para_idx,
                summary=a.summary,
                target_excerpt=a.evidence,
                anchor_excerpt=a.anchor_evidence,
                score=a.confidence,
            )
            for a in alerts
        ]

    def run_nli_contradiction_scan(
        self,
        docs: Sequence[DocChunk],
        min_rerank_score: float = 0.18,
        min_nli_contra: float = 0.55,
        top_k: int = 3,
    ) -> List[ConsistencyPacket]:
        """Scan state-claim paragraphs against prior chapters using Hybrid+Rerank + Chinese NLI."""
        if self.nli is None:
            return []
        t0 = time.perf_counter()
        min_ch = min(d.chapter_seq for d in docs)
        candidates: List[Tuple[DocChunk, DocChunk, float]] = []

        for d in docs:
            if d.chapter_seq <= min_ch + 1 or len(d.text) < 16:
                continue
            if not _STATE_CLAIM_RE.search(d.text):
                continue
            hits = self.retriever.search_hybrid(
                d.text,
                top_k=top_k,
                pool_k=15,
                max_chapter_seq=d.chapter_seq - 1,
                use_reranker=(self.reranker is not None),
            )
            for anchor, r_score in hits:
                if r_score >= min_rerank_score:
                    candidates.append((anchor, d, r_score))

        if not candidates:
            self.timing["nli_scan_s"] = time.perf_counter() - t0
            return []

        # Split anchor into sentences too so sentence-level NLI gets its best shot
        expanded: List[Tuple[DocChunk, DocChunk, float, str]] = []
        for a, cur, r_score in candidates:
            sents = [s.strip() for s in re.split(r"[。！？!?\n]+", a.text) if len(s.strip()) >= 8]
            if not sents:
                sents = [a.text[:260]]
            for s in sents[-3:]:  # last 3 sentences of anchor paragraph
                expanded.append((a, cur, r_score, s[:240]))
        pairs = [(s, cur.text[:240]) for _, cur, _, s in expanded]
        nli_res = self.nli.predict(pairs, batch_size=16)
        packets: List[ConsistencyPacket] = []
        best_per_target: Dict[Tuple[int, int], ConsistencyPacket] = {}

        for (anchor, cur, r_score, _sent), nli in zip(expanded, nli_res):
            if nli.contradiction >= min_nli_contra and nli.contradiction > nli.entailment:
                key = (cur.chapter_seq, cur.para_idx)
                pkt = ConsistencyPacket(
                    source="hybrid_rerank_nli",
                    alert_type="nli-contradiction",
                    chapter_seq=cur.chapter_seq,
                    para_idx=cur.para_idx,
                    anchor_chapter_seq=anchor.chapter_seq,
                    anchor_para_idx=anchor.para_idx,
                    summary=(
                        f"Ch.{cur.chapter_seq} P{cur.para_idx} 與前文 Ch.{anchor.chapter_seq} P{anchor.para_idx} "
                        f"語意矛盾（rerank={r_score:.2f}, NLI contra={nli.contradiction:.2f}）"
                    ),
                    target_excerpt=cur.text[:160],
                    anchor_excerpt=anchor.text[:160],
                    score=nli.contradiction,
                )
                if key not in best_per_target or pkt.score > best_per_target[key].score:
                    best_per_target[key] = pkt

        packets = sorted(best_per_target.values(), key=lambda p: (p.chapter_seq, p.para_idx))
        self.timing["nli_scan_s"] = time.perf_counter() - t0
        self.timing["nli_pairs_scored"] = len(pairs)
        return packets

    def run_combined(self, docs: Sequence[DocChunk]) -> List[ConsistencyPacket]:
        g_pkts = self.run_temporal_graph(docs)
        n_pkts = self.run_nli_contradiction_scan(docs)
        # Merge, preferring temporal_graph when both hit the same (chapter_seq, para_idx)
        by_loc: Dict[Tuple[int, int], ConsistencyPacket] = {}
        for p in g_pkts:
            by_loc[(p.chapter_seq, p.para_idx)] = p
        for p in n_pkts:
            key = (p.chapter_seq, p.para_idx)
            if key not in by_loc:
                by_loc[key] = p
        return sorted(by_loc.values(), key=lambda p: (p.chapter_seq, p.para_idx))
