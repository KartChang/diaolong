"""雕龍 v17 Astra Round 2：三條獨立證據檢索路線（char-bigram BM25、狀態變更事件查詢、BAAI/bge-small-zh-v1.5 向量檢索）與 RRF 融合。"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

# 狀態變更／例外事件正則（對應 Astra §2.3：轉交、取回、開鎖、治癒、照明、銘文、尺度、知情）
_STATE_EVENT_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("object_state", re.compile(r"(?:鎖進|鎖在|綁在|拴在|收進|藏在|交出|取回|開鎖|打開|取出|換回|落空|掉出|勾掉|砸|裂)")),
    ("perception_state", re.compile(r"(?:點亮|火摺子|油燈|蠟燭|漆黑|伸手不見五指|門縫|看清|紅光|暗物|聽見|悶響|數丈|幾十)")),
    ("knowledge_state", re.compile(r"(?:心聲|讀心|聽懂|秘密|不敢讓|告知|說出|驚訝|疑問|命名|暗紋|告訴)")),
    ("scale_state", re.compile(r"(?:尺許|寸許|半尺|丈餘|暴漲|濃霧|薄霧|藏身|淹沒|遮蔽)")),
    ("name_state", re.compile(r"(?:「[^」]{2,6}」|古碑|殘碑|石碑|碑文|木牌|私印|地契|刻著|蓋著)")),
    ("body_state", re.compile(r"(?:受傷|斷筋|重傷|左臂|右手|復原|癒合|治癒|服藥|運功|七日)")),
    ("time_state", re.compile(r"(?:[子丑寅卯辰巳午未申酉戌亥][初正]|時辰|過後|翌日|次日|三日後|半個月)")),
]

_ENTITY_RE = re.compile(r"「([^」]{2,8})」|([一-龥]{2,4})(?:古碑|殘碑|石碑|木牌|私印|古鏡|鐵箱|薄霧|門縫|胸前|心聲)")


def _char_bigrams(text: str) -> List[str]:
    clean = re.sub(r"[\s，。！？、「」『』：；（）—…《》·,.!?()\"']+", "", text)
    if len(clean) < 2:
        return [clean] if clean else []
    return [clean[i : i + 2] for i in range(len(clean) - 1)]


def _extract_entities(text: str) -> List[str]:
    ents = []
    for m in _ENTITY_RE.finditer(text):
        g = m.group(1) or m.group(2)
        if g and g not in ents:
            ents.append(g)
    # 亦抽常見專名候選（2-3字）
    # generic object and perception nouns only; work-specific names were removed (generalization guard)
    for kw in ("門縫", "布帶", "尺許", "薄霧", "古碑", "私印", "木牌", "古鏡", "鐵箱", "心聲"):
        if kw in text and kw not in ents:
            ents.append(kw)
    return ents


def flatten_paragraphs(chapters: Sequence[Dict[str, Any]], max_seq: int, exclude_snippet: str = "") -> List[Dict[str, Any]]:
    docs: List[Dict[str, Any]] = []
    ex = exclude_snippet.strip()[:18]
    for c in sorted(chapters, key=lambda x: x["seq"]):
        seq = c["seq"]
        if seq > max_seq:
            continue
        for pi, p in enumerate(c.get("paragraphs", []), start=1):
            if ex and ex in p:
                continue
            docs.append({"seq": seq, "para": pi, "loc": f"Ch.{seq} P.{pi}", "text": p})
    return docs


def retrieve_bm25(
    docs: Sequence[Dict[str, Any]],
    query: str,
    k: int = 5,
    k1: float = 1.5,
    b: float = 0.75,
) -> List[Dict[str, Any]]:
    """路線 1：字元 2-gram BM25 檢索（純 Python，毫秒級）。"""
    if not docs:
        return []
    q_terms = set(_char_bigrams(query))
    if not q_terms:
        return []
    doc_tfs = [Counter(_char_bigrams(d["text"])) for d in docs]
    doc_lens = [sum(tf.values()) or 1 for tf in doc_tfs]
    avgdl = sum(doc_lens) / len(doc_lens)
    N = len(docs)
    df = Counter()
    for tf in doc_tfs:
        for t in q_terms:
            if tf[t] > 0:
                df[t] += 1

    scored: List[Tuple[float, int]] = []
    for idx, tf in enumerate(doc_tfs):
        score = 0.0
        dl = doc_lens[idx]
        for t in q_terms:
            f = tf[t]
            if f == 0:
                continue
            idf = math.log(1.0 + (N - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * (f * (k1 + 1.0)) / (f + k1 * (1.0 - b + b * dl / avgdl))
        if score > 0:
            scored.append((score, idx))
    scored.sort(key=lambda x: (-x[0], docs[x[1]]["seq"], docs[x[1]]["para"]))
    return [{**docs[idx], "score": round(sc, 4), "route": "bm25"} for sc, idx in scored[:k]]


def retrieve_state_change(
    docs: Sequence[Dict[str, Any]],
    query: str,
    k: int = 5,
) -> List[Dict[str, Any]]:
    """路線 2：狀態變更與實體約束檢索（鎖定/取回/治癒/銘文/尺度/知情事件，不依賴表面詞彙重疊）。"""
    if not docs:
        return []
    q_ents = _extract_entities(query)
    q_cats = [name for name, pat in _STATE_EVENT_PATTERNS if pat.search(query)]
    # 推導相關實體別名／同類關鍵詞（例如查詢含「古碑」或「守溪」時，也查所有銘文與碑文句）
    q_bgs = set(_char_bigrams(query))

    scored: List[Tuple[float, int]] = []
    for idx, d in enumerate(docs):
        txt = d["text"]
        sc = 0.0
        # 1) 實體命中加權最高
        for e in q_ents:
            if e in txt:
                sc += 3.0
        # 2) 同類別狀態變更事件加權（即使字面詞不同，例如「綁在胸前」vs「左後腿」、「青溪」vs「守溪」）
        for name, pat in _STATE_EVENT_PATTERNS:
            if name in q_cats and pat.search(txt):
                sc += 2.2
        # 3) 若查詢沒觸發類別，給任何高風險狀態句基本分
        if not q_cats:
            for _, pat in _STATE_EVENT_PATTERNS:
                if pat.search(txt):
                    sc += 0.6
        # 4) 輕量字元重疊作平手打破
        ov = len(q_bgs & set(_char_bigrams(txt)))
        sc += min(1.5, ov * 0.15)
        if sc > 0.5:
            scored.append((sc, idx))

    scored.sort(key=lambda x: (-x[0], docs[x[1]]["seq"], docs[x[1]]["para"]))
    return [{**docs[idx], "score": round(sc, 4), "route": "state_change"} for sc, idx in scored[:k]]


class BGEDenseRetriever:
    """路線 3：BAAI/bge-small-zh-v1.5 512 維中文向量檢索（CPU 可用，按書快取向量）。"""

    def __init__(self, model_name: str = "BAAI/bge-small-zh-v1.5"):
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModel.from_pretrained(model_name)
        self.model.eval()
        self._cache: Dict[int, Any] = {}

    def _encode(self, texts: Sequence[str], batch_size: int = 32):
        all_embs = []
        with self.torch.no_grad():
            for i in range(0, len(texts), batch_size):
                batch = list(texts[i : i + batch_size])
                inp = self.tokenizer(batch, padding=True, truncation=True, max_length=256, return_tensors="pt")
                out = self.model(**inp)
                cls = out.last_hidden_state[:, 0]
                cls = self.torch.nn.functional.normalize(cls, p=2, dim=1)
                all_embs.append(cls)
        return self.torch.cat(all_embs, dim=0) if all_embs else None

    def retrieve(self, docs: Sequence[Dict[str, Any]], query: str, k: int = 5, cache_key: Optional[int] = None) -> List[Dict[str, Any]]:
        if not docs:
            return []
        if cache_key is not None and cache_key in self._cache and len(self._cache[cache_key]) == len(docs):
            doc_embs = self._cache[cache_key]
        else:
            doc_embs = self._encode([d["text"][:260] for d in docs])
            if cache_key is not None:
                self._cache[cache_key] = doc_embs
        q_emb = self._encode(["為這個句子生成表示以用於檢索相關文章：" + query[:220]])
        sims = (q_emb @ doc_embs.T)[0].tolist()
        ranked = sorted(enumerate(sims), key=lambda x: -x[1])[:k]
        return [{**docs[idx], "score": round(float(sc), 4), "route": "bge"} for idx, sc in ranked]


def rrf_fuse(route_lists: Sequence[Sequence[Dict[str, Any]]], k: int = 5, rrf_k: int = 30) -> List[Dict[str, Any]]:
    """Reciprocal Rank Fusion（RRF）融合多條獨立檢索路線。"""
    scores: Dict[str, float] = {}
    by_loc: Dict[str, Dict[str, Any]] = {}
    for rlist in route_lists:
        for rank, item in enumerate(rlist, start=1):
            loc = item["loc"]
            scores[loc] = scores.get(loc, 0.0) + 1.0 / (rrf_k + rank)
            if loc not in by_loc:
                by_loc[loc] = dict(item)
    ordered = sorted(scores.items(), key=lambda x: -x[1])[:k]
    return [{**by_loc[loc], "score": round(sc, 4), "route": "hybrid"} for loc, sc in ordered]
