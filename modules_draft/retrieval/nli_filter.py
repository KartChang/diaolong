"""Local Chinese NLI Contradiction Filter via ONNX quantized mDeBERTa-v3-base-xnli.

Model: MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7 (MIT, ~339 MB quantized ONNX).
Label mapping from config.json: 0=entailment, 1=neutral, 2=contradiction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer


@dataclass
class NLIResult:
    entailment: float
    neutral: float
    contradiction: float

    @property
    def label(self) -> str:
        vals = [("entailment", self.entailment), ("neutral", self.neutral), ("contradiction", self.contradiction)]
        return max(vals, key=lambda x: x[1])[0]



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


class OnnxChineseNLI:
    """CPU-friendly Chinese NLI contradiction scorer."""

    def __init__(
        self,
        repo_id: str = "MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7",
        onnx_file: str = "onnx/model_quantized.onnx",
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

    def predict(self, pairs: Sequence[Tuple[str, str]], batch_size: int = 16) -> List[NLIResult]:
        """Score (premise, hypothesis) pairs."""
        if not pairs:
            return []
        results: List[NLIResult] = []
        for i in range(0, len(pairs), batch_size):
            batch = list(pairs[i : i + batch_size])
            encs = self.tok.encode_batch(batch)
            ids, mask = _pad_encodings(encs, self.max_length, pad_id=0)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self.input_names:
                feed["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            logits = self.sess.run(None, feed)[0]
            shifted = logits - np.max(logits, axis=1, keepdims=True)
            exp = np.exp(shifted)
            probs = exp / np.sum(exp, axis=1, keepdims=True)
            for row in probs:
                results.append(NLIResult(float(row[0]), float(row[1]), float(row[2])))
        return results
