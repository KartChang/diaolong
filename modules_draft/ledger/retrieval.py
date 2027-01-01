"""Optional local CPU Chinese semantic vector + hybrid BM25 paragraph retrieval.

Uses Xenova/bge-small-zh-v1.5 (quantized ONNX, 512-dim) via onnxruntime + tokenizers + numpy.
Persists per-work paragraph vectors in SQLite. Gracefully falls back to BM25-only if disabled
or if the model/runtime is unavailable.
"""
from __future__ import annotations

import hashlib
import math
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import numpy as np
except Exception:
    np = None  # type: ignore

MODEL_REPO = "Xenova/bge-small-zh-v1.5"
MODEL_FILE = "onnx/model_quantized.onnx"
TOKENIZER_FILE = "tokenizer.json"
MODEL_REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
EMBED_DIM = 512

_PUNCT_RE = re.compile(r"[\s\u3000，。！？、；：「」『』（）()【】《》—…·\-\*]+")


def _zh_tokens(text: str) -> List[str]:
    """Character unigrams + bigrams for Chinese BM25 (no external segmenter required)."""
    cleaned = _PUNCT_RE.sub("", text)
    if not cleaned:
        return []
    toks = list(cleaned)
    for i in range(len(cleaned) - 1):
        toks.append(cleaned[i : i + 2])
    return toks


def _text_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _jaccard_bigrams(a: str, b: str) -> float:
    sa = {a[i : i + 2] for i in range(max(0, len(a) - 1))}
    sb = {b[i : i + 2] for i in range(max(0, len(b) - 1))}
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


class _OnnxBgeEmbedder:
    """Singleton lazy-loaded CPU ONNX embedder for bge-small-zh-v1.5."""

    _instance: Optional["_OnnxBgeEmbedder"] = None
    _init_failed: Optional[str] = None

    def __init__(self, tok_path: str, model_path: str):
        import onnxruntime as ort
        import tokenizers

        self.tok = tokenizers.Tokenizer.from_file(tok_path)
        self.ctok = self.tok.compile() if hasattr(self.tok, "compile") else self.tok
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(model_path, sess_options=opts, providers=["CPUExecutionProvider"])
        self.dim = EMBED_DIM

    @classmethod
    def get(cls) -> Tuple[Optional["_OnnxBgeEmbedder"], Optional[str]]:
        if cls._instance is not None:
            return cls._instance, None
        if cls._init_failed is not None:
            return None, cls._init_failed
        if np is None:
            cls._init_failed = "numpy not installed"
            return None, cls._init_failed
        try:
            from huggingface_hub import hf_hub_download

            tok_path = hf_hub_download(MODEL_REPO, TOKENIZER_FILE, revision=MODEL_REVISION)
            model_path = hf_hub_download(MODEL_REPO, MODEL_FILE, revision=MODEL_REVISION)
            cls._instance = cls(tok_path, model_path)
            return cls._instance, None
        except Exception as e:
            cls._init_failed = f"{type(e).__name__}: {e}"
            return None, cls._init_failed

    def encode(self, texts: Sequence[str], batch_size: int = 16) -> "np.ndarray":
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        out_chunks = []
        for start in range(0, len(texts), batch_size):
            batch = [t[:480] if len(t) > 480 else (t or " ") for t in texts[start : start + batch_size]]
            encs = self.ctok.encode_batch(batch)
            maxlen = min(512, max(max(len(e.ids) for e in encs), 1))
            ids = np.zeros((len(encs), maxlen), dtype=np.int64)
            mask = np.zeros((len(encs), maxlen), dtype=np.int64)
            for i, e in enumerate(encs):
                l = min(len(e.ids), maxlen)
                ids[i, :l] = e.ids[:l]
                mask[i, :l] = e.attention_mask[:l]
            ttype = np.zeros_like(ids, dtype=np.int64)
            raw = self.sess.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": ttype})[0]
            emb = raw[:, 0, :].astype(np.float32)
            norms = np.linalg.norm(emb, axis=1, keepdims=True)
            emb = emb / np.clip(norms, 1e-12, None)
            out_chunks.append(emb)
        return np.vstack(out_chunks)


@dataclass
class PassageHit:
    chapter: int
    paragraph: int
    text: str
    score: float
    bm25_score: float = 0.0
    cosine_score: float = 0.0


class ParagraphIndex:
    """Per-work hybrid BM25 + optional local CPU vector paragraph index with SQLite persistence."""

    def __init__(self, work_id: str, enable_vectors: bool = True, db_path: Optional[Path | str] = None):
        self.work_id = work_id
        self.enable_vectors = enable_vectors
        self.db_path = Path(db_path) if db_path else None
        self.embedder: Optional[_OnnxBgeEmbedder] = None
        self.vector_error: Optional[str] = None
        self.backend = "bm25_only"
        self.embed_time_sec: float = 0.0

        if enable_vectors:
            emb, err = _OnnxBgeEmbedder.get()
            if emb is not None:
                self.embedder = emb
                self.backend = f"hybrid:{MODEL_REPO}@{MODEL_REVISION[:8]}"
            else:
                self.vector_error = err

        # In-memory corpus
        self.docs: List[Tuple[int, int, str, str]] = []  # (seq, para_idx, text, hash)
        self._doc_key_to_idx: Dict[Tuple[int, int], int] = {}
        self._doc_tokens: List[Counter] = []
        self._doc_lens: List[int] = []
        self._df: Counter = Counter()
        self._avgdl: float = 1.0
        self._vecs: Optional[Any] = None  # np.ndarray (N, D) float32
        self._world_rule_indices: List[int] = []

        if self.db_path:
            self._init_db()

    def _init_db(self) -> None:
        assert self.db_path is not None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS paragraphs (
                    work_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    para_idx INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    text_hash TEXT NOT NULL,
                    vec BLOB,
                    PRIMARY KEY (work_id, seq, para_idx)
                )"""
            )

    def _load_cached_vecs(self) -> Dict[Tuple[int, int, str], bytes]:
        if not self.db_path or not self.db_path.exists():
            return {}
        out: Dict[Tuple[int, int, str], bytes] = {}
        with sqlite3.connect(self.db_path) as conn:
            for seq, pidx, th, blob in conn.execute(
                "SELECT seq, para_idx, text_hash, vec FROM paragraphs WHERE work_id = ? AND vec IS NOT NULL",
                (self.work_id,),
            ):
                out[(seq, pidx, th)] = blob
        return out

    def index_chapters(self, chapters: Sequence[Dict[str, Any]], rule_keywords: Optional[Sequence[str]] = None) -> Dict[str, Any]:
        t0 = time.perf_counter()
        cached = self._load_cached_vecs() if self.embedder is not None else {}
        new_docs: List[Tuple[int, int, str, str]] = []
        for ch in chapters:
            seq = int(ch.get("seq", ch.get("display_position", 0)))
            paras = ch.get("paragraphs") or []
            for pi, p in enumerate(paras, 1):
                txt = (p or "").strip()
                if not txt or len(txt) < 3:
                    continue
                if (seq, pi) in self._doc_key_to_idx:
                    continue
                new_docs.append((seq, pi, txt, _text_hash(txt)))

        if not new_docs:
            return {"indexed": 0, "backend": self.backend, "elapsed_sec": 0.0}

        rk = rule_keywords or ("規矩", "規定", "法則", "鐵律", "禁令", "不能", "不得", "不要", "別回頭", "代價", "上限", "冷卻", "規則", "原則", "禁忌", "條件", "限制")
        base_idx = len(self.docs)
        for offset, (seq, pi, txt, th) in enumerate(new_docs):
            idx = base_idx + offset
            self.docs.append((seq, pi, txt, th))
            self._doc_key_to_idx[(seq, pi)] = idx
            toks = _zh_tokens(txt)
            c = Counter(toks)
            self._doc_tokens.append(c)
            self._doc_lens.append(len(toks))
            for t in c:
                self._df[t] += 1
            if any(k in txt for k in rk):
                self._world_rule_indices.append(idx)

        self._avgdl = sum(self._doc_lens) / max(len(self._doc_lens), 1)

        # Compute or load vectors
        if self.embedder is not None and np is not None:
            t_emb = time.perf_counter()
            to_embed_pos: List[int] = []
            to_embed_texts: List[str] = []
            vecs_new = np.zeros((len(new_docs), self.embedder.dim), dtype=np.float32)
            for i, (seq, pi, txt, th) in enumerate(new_docs):
                blob = cached.get((seq, pi, th))
                if blob is not None:
                    vecs_new[i] = np.frombuffer(blob, dtype=np.float32)
                else:
                    to_embed_pos.append(i)
                    to_embed_texts.append(txt)
            if to_embed_texts:
                computed = self.embedder.encode(to_embed_texts)
                for pos, vec in zip(to_embed_pos, computed):
                    vecs_new[pos] = vec
            self.embed_time_sec += time.perf_counter() - t_emb
            if self._vecs is None:
                self._vecs = vecs_new
            else:
                self._vecs = np.vstack([self._vecs, vecs_new])

            if self.db_path:
                with sqlite3.connect(self.db_path) as conn:
                    conn.executemany(
                        "INSERT OR REPLACE INTO paragraphs (work_id, seq, para_idx, text, text_hash, vec) VALUES (?, ?, ?, ?, ?, ?)",
                        [
                            (self.work_id, seq, pi, txt, th, vecs_new[i].tobytes())
                            for i, (seq, pi, txt, th) in enumerate(new_docs)
                        ],
                    )
        elif self.db_path:
            with sqlite3.connect(self.db_path) as conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO paragraphs (work_id, seq, para_idx, text, text_hash, vec) VALUES (?, ?, ?, ?, ?, NULL)",
                    [(self.work_id, seq, pi, txt, th) for (seq, pi, txt, th) in new_docs],
                )

        return {
            "indexed": len(new_docs),
            "total": len(self.docs),
            "backend": self.backend,
            "elapsed_sec": round(time.perf_counter() - t0, 4),
            "embed_sec": round(self.embed_time_sec, 4),
        }

    def _bm25_scores(self, query: str, candidate_indices: Sequence[int], k1: float = 1.5, b: float = 0.75) -> Dict[int, float]:
        q_toks = _zh_tokens(query)
        if not q_toks or not candidate_indices:
            return {}
        n_docs = len(self.docs)
        scores: Dict[int, float] = {}
        q_counts = Counter(q_toks)
        for idx in candidate_indices:
            c = self._doc_tokens[idx]
            dl = self._doc_lens[idx]
            s = 0.0
            for t in q_counts:
                tf = c.get(t, 0)
                if tf == 0:
                    continue
                df = self._df.get(t, 0)
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                s += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / self._avgdl))
            if s > 0:
                scores[idx] = s
        return scores

    def retrieve_related(
        self,
        query: str,
        before_seq: int,
        before_para: int = 999999,
        top_k: int = 2,
        min_cosine: float = 0.52,
        only_indices: Optional[Sequence[int]] = None,
    ) -> List[PassageHit]:
        """Hybrid BM25 + vector retrieval over earlier passages."""
        pool = only_indices if only_indices is not None else range(len(self.docs))
        cand_indices = [
            i for i in pool
            if self.docs[i][0] < before_seq or (self.docs[i][0] == before_seq and self.docs[i][1] < before_para)
        ]
        if not cand_indices:
            return []

        bm25 = self._bm25_scores(query, cand_indices)
        bm25_ranked = sorted(bm25.items(), key=lambda x: x[1], reverse=True)[: max(top_k * 8, 20)]
        bm25_rank = {idx: r for r, (idx, _) in enumerate(bm25_ranked, 1)}

        cos_map: Dict[int, float] = {}
        vec_rank: Dict[int, int] = {}
        if self.embedder is not None and self._vecs is not None and np is not None:
            t_e = time.perf_counter()
            q_vec = self.embedder.encode([query])[0]
            self.embed_time_sec += time.perf_counter() - t_e
            sub = self._vecs[cand_indices]
            sims = sub @ q_vec
            order = np.argsort(-sims)[: max(top_k * 8, 20)]
            for rank_i, pos in enumerate(order, 1):
                sim_val = float(sims[pos])
                if sim_val >= min_cosine:
                    d_idx = cand_indices[int(pos)]
                    cos_map[d_idx] = sim_val
                    vec_rank[d_idx] = rank_i

        # Reciprocal Rank Fusion (RRF) + cosine bonus
        all_hits = set(bm25_rank) | set(vec_rank)
        fused: List[Tuple[int, float]] = []
        for idx in all_hits:
            rrf = 0.0
            if idx in bm25_rank:
                rrf += 1.0 / (60.0 + bm25_rank[idx])
            if idx in vec_rank:
                rrf += 1.35 / (60.0 + vec_rank[idx]) + max(0.0, cos_map.get(idx, 0.0) - 0.5) * 0.05
            fused.append((idx, rrf))
        fused.sort(key=lambda x: x[1], reverse=True)

        results: List[PassageHit] = []
        for idx, sc in fused[:top_k]:
            seq, pi, txt, _ = self.docs[idx]
            results.append(
                PassageHit(
                    chapter=seq,
                    paragraph=pi,
                    text=txt,
                    score=round(sc, 5),
                    bm25_score=round(bm25.get(idx, 0.0), 4),
                    cosine_score=round(cos_map.get(idx, 0.0), 4),
                )
            )
        return results

    def retrieve_world_rules(self, query: str, before_seq: int, top_k: int = 2) -> List[PassageHit]:
        """Look up earlier world-rule / setting passages for setting violations."""
        if not self._world_rule_indices:
            return self.retrieve_related(query, before_seq=before_seq, top_k=top_k)
        return self.retrieve_related(
            query, before_seq=before_seq, top_k=top_k, min_cosine=0.48, only_indices=self._world_rule_indices
        )

    def find_reworded_restatements(
        self,
        active_seqs: Optional[set] = None,
        cos_threshold: float = 0.83,
        max_chapter_gap: int = 1,
        max_para_gap_same_ch: int = 15,
        max_results: int = 12,
    ) -> List[Dict[str, Any]]:
        """Detect semantically reworded restatements via vector cosine (low lexical overlap, high cosine)."""
        if self.embedder is None or self._vecs is None or np is None or len(self.docs) < 2:
            return []

        n = len(self.docs)
        hits: List[Dict[str, Any]] = []
        # Compare only nearby paragraphs (within max_chapter_gap) for O(N * W) speed
        for j in range(1, n):
            seq_j, pi_j, txt_j, _ = self.docs[j]
            if active_seqs is not None and seq_j not in active_seqs:
                continue
            if len(txt_j) < 18 or txt_j.startswith("【"):
                continue
            # Scan backward within window
            cand_i: List[int] = []
            for i in range(j - 1, -1, -1):
                seq_i, pi_i, txt_i, _ = self.docs[i]
                if seq_j - seq_i > max_chapter_gap:
                    break
                if seq_i == seq_j and (pi_j - pi_i) > max_para_gap_same_ch:
                    continue
                if len(txt_i) < 18 or txt_i.startswith("【"):
                    continue
                cand_i.append(i)
            if not cand_i:
                continue
            sims = self._vecs[cand_i] @ self._vecs[j]
            best_pos = int(np.argmax(sims))
            best_sim = float(sims[best_pos])
            if best_sim < cos_threshold:
                continue
            i = cand_i[best_pos]
            seq_i, pi_i, txt_i, _ = self.docs[i]
            jacc = _jaccard_bigrams(txt_i, txt_j)
            # Focus on reworded restatements (not identical boilerplate headers)
            if jacc >= 0.78:
                continue
            hits.append(
                {
                    "earlier_chapter": seq_i,
                    "earlier_paragraph": pi_i,
                    "earlier_text": txt_i,
                    "chapter": seq_j,
                    "paragraph": pi_j,
                    "text": txt_j,
                    "cosine": round(best_sim, 4),
                    "jaccard": round(jacc, 4),
                }
            )
        hits.sort(key=lambda x: x["cosine"], reverse=True)
        return hits[:max_results]
