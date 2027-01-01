"""Hybrid retrieval (BM25 + ONNX Dense Embedding + RRF + ONNX Cross-Encoder Reranker).

Zero PyTorch dependency: runs purely on numpy + onnxruntime + tokenizers + huggingface_hub.
"""
from __future__ import annotations

import math
import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer


_PUNCT_RE = re.compile(r"""[\s\u3000，。！？、；：「」『』（）()【】《》—…·.,!?;:'"\-\n\r\t]+""")
_ALNUM_RE = re.compile(r"[A-Za-z0-9_.]+")


def tokenize_zh(text: str) -> List[str]:
    """Lightweight Chinese + alphanumeric tokenizer (unigrams + bigrams + alnum tokens)."""
    tokens: List[str] = []
    for seg in _PUNCT_RE.split(text):
        if not seg:
            continue
        # Extract alphanumeric tokens (e.g. Lv.40)
        for m in _ALNUM_RE.finditer(seg):
            tokens.append(m.group(0).lower())
        cjk = _ALNUM_RE.sub("", seg)
        n = len(cjk)
        for i in range(n):
            tokens.append(cjk[i])
            if i + 1 < n:
                tokens.append(cjk[i : i + 2])
            if i + 2 < n:
                tokens.append(cjk[i : i + 3])
    return tokens


@dataclass
class DocChunk:
    doc_id: str
    chapter_seq: int
    para_idx: int
    text: str
    chapter_title: str = ""


class BM25Index:
    """Pure-Python Okapi BM25 over Chinese n-gram + alnum tokens."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.docs: List[DocChunk] = []
        self.doc_freqs: List[Counter] = []
        self.doc_lens: List[int] = []
        self.avgdl: float = 0.0
        self.idf: Dict[str, float] = {}

    def build(self, docs: Sequence[DocChunk]) -> None:
        self.docs = list(docs)
        self.doc_freqs = []
        self.doc_lens = []
        df: Counter = Counter()
        for d in self.docs:
            toks = tokenize_zh(d.text)
            tf = Counter(toks)
            self.doc_freqs.append(tf)
            self.doc_lens.append(len(toks))
            for t in tf:
                df[t] += 1
        n = len(self.docs)
        self.avgdl = (sum(self.doc_lens) / n) if n else 1.0
        self.idf = {
            t: math.log(1.0 + (n - freq + 0.5) / (freq + 0.5))
            for t, freq in df.items()
        }

    def search(
        self,
        query: str,
        top_k: int = 10,
        max_chapter_seq: Optional[int] = None,
        exclude_doc_ids: Optional[set] = None,
    ) -> List[Tuple[int, float]]:
        q_toks = tokenize_zh(query)
        if not q_toks or not self.docs:
            return []
        scores: List[Tuple[int, float]] = []
        for idx, doc in enumerate(self.docs):
            if max_chapter_seq is not None and doc.chapter_seq > max_chapter_seq:
                continue
            if exclude_doc_ids and doc.doc_id in exclude_doc_ids:
                continue
            tf = self.doc_freqs[idx]
            dl = self.doc_lens[idx]
            score = 0.0
            for t in q_toks:
                f = tf.get(t, 0)
                if not f:
                    continue
                idf = self.idf.get(t, 0.0)
                denom = f + self.k1 * (1.0 - self.b + self.b * dl / self.avgdl)
                score += idf * (f * (self.k1 + 1.0)) / denom
            if score > 0.0:
                scores.append((idx, score))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]



def _pad_encodings(encs, max_length: int, pad_id: int = 0) -> Tuple[np.ndarray, np.ndarray]:
    trimmed_ids = [list(e.ids[:max_length]) for e in encs]
    trimmed_mask = [list(e.attention_mask[:max_length]) for e in encs]
    max_len = max((len(x) for x in trimmed_ids), default=1)
    ids = np.full((len(encs), max_len), pad_id, dtype=np.int64)
    mask = np.zeros((len(encs), max_len), dtype=np.int64)
    for i, (row_i, row_m) in enumerate(zip(trimmed_ids, trimmed_mask)):
        n = len(row_i)
        ids[i, :n] = row_i
        mask[i, :n] = row_m
    return ids, mask


class OnnxDenseEmbedder:
    """ONNX int8 Chinese dense embedder (default: Xenova/bge-small-zh-v1.5, 24 MB)."""

    def __init__(
        self,
        repo_id: str = "Xenova/bge-small-zh-v1.5",
        onnx_file: str = "onnx/model_int8.onnx",
        max_length: int = 256,
        num_threads: int = 4,
    ) -> None:
        self.repo_id = repo_id
        self.onnx_file = onnx_file
        self.max_length = max_length
        model_path = hf_hub_download(repo_id=repo_id, filename=onnx_file, local_files_only=True)
        tok_path = hf_hub_download(repo_id=repo_id, filename="tokenizer.json", local_files_only=True)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = num_threads
        opts.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.sess.get_inputs()}
        raw_tok = Tokenizer.from_file(tok_path)
        self.tok = raw_tok.compile() if hasattr(raw_tok, "compile") else raw_tok

    def encode(self, texts: Sequence[str], batch_size: int = 32) -> np.ndarray:
        if not texts:
            return np.zeros((0, 512), dtype=np.float32)
        outs: List[np.ndarray] = []
        for i in range(0, len(texts), batch_size):
            batch = list(texts[i : i + batch_size])
            encs = self.tok.encode_batch(batch)
            ids, mask = _pad_encodings(encs, self.max_length, pad_id=0)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            last_hidden = self.sess.run(None, feed)[0]
            cls = last_hidden[:, 0, :].astype(np.float32)
            norms = np.linalg.norm(cls, axis=1, keepdims=True)
            norms = np.maximum(norms, 1e-12)
            outs.append(cls / norms)
        return np.vstack(outs)


class OnnxCrossEncoderReranker:
    """ONNX int8 Cross-Encoder Reranker (default: Xenova/bge-reranker-base, 279 MB)."""

    def __init__(
        self,
        repo_id: str = "Xenova/bge-reranker-base",
        onnx_file: str = "onnx/model_int8.onnx",
        max_length: int = 384,
        num_threads: int = 4,
    ) -> None:
        self.repo_id = repo_id
        self.onnx_file = onnx_file
        self.max_length = max_length
        model_path = hf_hub_download(repo_id=repo_id, filename=onnx_file, local_files_only=True)
        tok_path = hf_hub_download(repo_id=repo_id, filename="tokenizer.json", local_files_only=True)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = num_threads
        opts.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.input_names = {i.name for i in self.sess.get_inputs()}
        raw_tok = Tokenizer.from_file(tok_path)
        self.tok = raw_tok.compile() if hasattr(raw_tok, "compile") else raw_tok

    def score_pairs(self, pairs: Sequence[Tuple[str, str]], batch_size: int = 16) -> List[float]:
        if not pairs:
            return []
        scores: List[float] = []
        for i in range(0, len(pairs), batch_size):
            batch = list(pairs[i : i + batch_size])
            encs = self.tok.encode_batch(batch)
            ids, mask = _pad_encodings(encs, self.max_length, pad_id=1)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            logits = self.sess.run(None, feed)[0].reshape(-1)
            probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -20.0, 20.0)))
            scores.extend(float(p) for p in probs)
        return scores


def rrf_fuse(
    ranked_lists: Sequence[Sequence[Tuple[int, float]]],
    k: int = 60,
    weights: Optional[Sequence[float]] = None,
) -> List[Tuple[int, float]]:
    """Reciprocal Rank Fusion (Cormack et al., 2009)."""
    w = list(weights) if weights is not None else [1.0] * len(ranked_lists)
    fused: Dict[int, float] = {}
    for lst, weight in zip(ranked_lists, w):
        for rank, (doc_idx, _score) in enumerate(lst, start=1):
            fused[doc_idx] = fused.get(doc_idx, 0.0) + weight / (k + rank)
    out = list(fused.items())
    out.sort(key=lambda x: x[1], reverse=True)
    return out


class HybridRetriever:
    """Combines BM25 + ONNX Dense + RRF + optional ONNX Cross-Encoder Reranker."""

    def __init__(
        self,
        embedder: Optional[OnnxDenseEmbedder] = None,
        reranker: Optional[OnnxCrossEncoderReranker] = None,
    ) -> None:
        self.bm25 = BM25Index()
        self.embedder = embedder
        self.reranker = reranker
        self.docs: List[DocChunk] = []
        self.embeddings: Optional[np.ndarray] = None
        self.timing: Dict[str, float] = {}

    def index(self, docs: Sequence[DocChunk]) -> None:
        self.docs = list(docs)
        t0 = time.perf_counter()
        self.bm25.build(self.docs)
        self.timing["bm25_index_s"] = time.perf_counter() - t0
        if self.embedder is not None:
            t1 = time.perf_counter()
            self.embeddings = self.embedder.encode([d.text for d in self.docs])
            self.timing["dense_index_s"] = time.perf_counter() - t1

    def search_bm25(
        self,
        query: str,
        top_k: int = 5,
        max_chapter_seq: Optional[int] = None,
        exclude_doc_ids: Optional[set] = None,
    ) -> List[Tuple[DocChunk, float]]:
        hits = self.bm25.search(query, top_k=top_k, max_chapter_seq=max_chapter_seq, exclude_doc_ids=exclude_doc_ids)
        return [(self.docs[i], s) for i, s in hits]

    def search_dense(
        self,
        query: str,
        top_k: int = 10,
        max_chapter_seq: Optional[int] = None,
        exclude_doc_ids: Optional[set] = None,
    ) -> List[Tuple[int, float]]:
        if self.embedder is None or self.embeddings is None or not self.docs:
            return []
        q_vec = self.embedder.encode([query])[0]
        sims = self.embeddings @ q_vec
        results: List[Tuple[int, float]] = []
        for idx, doc in enumerate(self.docs):
            if max_chapter_seq is not None and doc.chapter_seq > max_chapter_seq:
                continue
            if exclude_doc_ids and doc.doc_id in exclude_doc_ids:
                continue
            results.append((idx, float(sims[idx])))
        results.sort(key=lambda x: x[1], reverse=True)
        return results[:top_k]

    def search_hybrid(
        self,
        query: str,
        top_k: int = 5,
        pool_k: int = 20,
        max_chapter_seq: Optional[int] = None,
        exclude_doc_ids: Optional[set] = None,
        use_reranker: bool = False,
    ) -> List[Tuple[DocChunk, float]]:
        bm25_hits = self.bm25.search(query, top_k=pool_k, max_chapter_seq=max_chapter_seq, exclude_doc_ids=exclude_doc_ids)
        dense_hits = self.search_dense(query, top_k=pool_k, max_chapter_seq=max_chapter_seq, exclude_doc_ids=exclude_doc_ids)
        fused = rrf_fuse([bm25_hits, dense_hits], k=60, weights=[1.0, 1.2])[:pool_k]
        if not use_reranker or self.reranker is None or not fused:
            return [(self.docs[i], s) for i, s in fused[:top_k]]
        pairs = [(query, self.docs[i].text) for i, _ in fused]
        rerank_scores = self.reranker.score_pairs(pairs, batch_size=4)
        max_rrf = max((s for _, s in fused), default=1.0) or 1.0
        reranked = sorted(
            [(fused[j][0], 0.35 * (fused[j][1] / max_rrf) + 0.65 * rerank_scores[j]) for j in range(len(fused))],
            key=lambda x: x[1],
            reverse=True,
        )
        return [(self.docs[i], s) for i, s in reranked[:top_k]]
