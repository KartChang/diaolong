# 跨章混合檢索模組（retrieval）

這個模組提供雕龍在長篇小說跨章核對時使用的混合檢索能力，結合字面 BM25、時間圖譜與可選的本機 CPU 中文語意向量檢索。

## 核心元件

- `hybrid.py`：BM25（中文字元 unigram + bigram，不需額外分詞套件）與 `Xenova/bge-small-zh-v1.5`（512 維量化 ONNX）的 Reciprocal Rank Fusion（RRF）混合檢索。未安裝向量套件或無法下載模型時，會自動退回純 BM25 模式。
- `temporal_graph.py`：依章節順序建立實體與事件的時間關聯索引，縮小跨章比對範圍。
- `nli_filter.py`：可選的自然語言推論過濾器，用於在檢索結果進入 AI 封包前排除明顯無關的候選段落。
- `pipeline.py`：串接上述步驟的統一查詢介面。

## 模型下載說明

啟用向量檢索（`--vectors` 或環境變數 `DIAOLONG_LEDGER_VECTORS=1`）時，首次執行會透過 `huggingface_hub` 從 Hugging Face 下載 `Xenova/bge-small-zh-v1.5` 的量化 ONNX 模型（`onnx/model_quantized.onnx`）與分詞檔（`tokenizer.json`），並快取在本機 Hugging Face 快取目錄。若在離線環境使用，只需不加 `--vectors`，系統就會以純 BM25 運作。
