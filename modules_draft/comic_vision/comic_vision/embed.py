"""本機 CPU 影像向量（Chinese-CLIP ViT-B/16 量化 ONNX）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Sequence

import numpy as np
from PIL import Image

import os

def _model_dir() -> Path:
    env = os.environ.get("DIAOLONG_COMIC_VISION_MODELS")
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parent.parent / "models"

MODEL_DIR = _model_dir()
_SESSION = None
_VOCAB = None
_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
_STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)


def available() -> bool:
    d = _model_dir()
    return (d / "cnclip_quantized.onnx").is_file() and (d / "cnclip_tokenizer.json").is_file()


def _session():
    global _SESSION
    if _SESSION is None:
        model_path = _model_dir() / "cnclip_quantized.onnx"
        if not model_path.is_file():
            raise FileNotFoundError(
                f"找不到 Chinese-CLIP 模型檔：{model_path}\n"
                "請從 Hugging Face（Xenova/chinese-clip-vit-base-patch16）下載 "
                "onnx/model_quantized.onnx 並命名為 cnclip_quantized.onnx，"
                "以及 tokenizer.json 命名為 cnclip_tokenizer.json，放進 "
                f"{_model_dir()}（或設定環境變數 DIAOLONG_COMIC_VISION_MODELS 指向模型資料夾）。"
            )
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 4
        _SESSION = ort.InferenceSession(str(model_path), so, providers=["CPUExecutionProvider"])
    return _SESSION


def _vocab():
    global _VOCAB
    if _VOCAB is None:
        tok_path = _model_dir() / "cnclip_tokenizer.json"
        if not tok_path.is_file():
            raise FileNotFoundError(
                f"找不到 Chinese-CLIP 分詞檔：{tok_path}\n"
                "請從 Hugging Face（Xenova/chinese-clip-vit-base-patch16）下載 "
                f"tokenizer.json 並命名為 cnclip_tokenizer.json，放進 {_model_dir()}。"
            )
        _VOCAB = json.loads(tok_path.read_text("utf-8"))["model"]["vocab"]
    return _VOCAB


def _encode(text: str) -> List[int]:
    v = _vocab()
    ids = [101]
    for ch in text.lower():
        if ch.isspace():
            continue
        ids.append(v.get(ch, 100))
    ids.append(102)
    return ids[:52]


def _prep(im: Image.Image) -> np.ndarray:
    im = im.convert("RGB").resize((224, 224), Image.BICUBIC)
    x = (np.asarray(im).astype(np.float32) / 255.0 - _MEAN) / _STD
    return x.transpose(2, 0, 1)


def embed_images(images: Sequence[Image.Image], batch: int = 16) -> np.ndarray:
    s = _session()
    outs = []
    ids = np.zeros((1, 4), dtype=np.int64)
    ids[0, 0] = 101
    ids[0, 1] = 102
    for k in range(0, len(images), batch):
        px = np.stack([_prep(i) for i in images[k:k + batch]])
        e = s.run(None, {"input_ids": ids, "attention_mask": (ids > 0).astype(np.int64), "pixel_values": px})[3]
        outs.append(e / np.linalg.norm(e, axis=1, keepdims=True))
    return np.concatenate(outs) if outs else np.zeros((0, 512), dtype=np.float32)


def embed_texts(texts: Sequence[str]) -> np.ndarray:
    s = _session()
    enc = [_encode(t) for t in texts]
    L = max(len(e) for e in enc)
    ids = np.zeros((len(enc), L), dtype=np.int64)
    mask = np.zeros((len(enc), L), dtype=np.int64)
    for i, e in enumerate(enc):
        ids[i, :len(e)] = e
        mask[i, :len(e)] = 1
    px = np.zeros((1, 3, 224, 224), dtype=np.float32)
    e = s.run(None, {"input_ids": ids, "attention_mask": mask, "pixel_values": px})[2]
    return e / np.linalg.norm(e, axis=1, keepdims=True)
