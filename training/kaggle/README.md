# 雕龍 v17 M4 Kaggle QLoRA 微調操作手冊

> **注意**：請先將 `dataset-metadata.json` 與 `kernel-metadata.json` 中的 `<KAGGLE_USERNAME>` 換成你的 Kaggle 使用者名稱，並確認資料集維持 **private**（勿公開原始小說文本）。

## 1. 上傳私密訓練資料集
```bash
# 確認 /workspace/diaolong-train/data 內有 train.jsonl、dev.jsonl、stats.json、dataset-metadata.json
kaggle datasets create -p /workspace/diaolong-train/data --dir-mode zip
```

## 2. 推送並執行 Kaggle GPU Notebook（T4 / P100 16GB）
```bash
kaggle kernels push -p /workspace/diaolong-train/kaggle
# 查詢訓練狀態
kaggle kernels status <KAGGLE_USERNAME>/diaolong-judge-qwen35-4b-qlora
```

- **預估 GPU 時間**：
  - `unsloth/Qwen3.5-4B`（預設）：Kaggle T4 16GB 約 **2.5–3.5 小時**（2 epochs，4,480 train / 350 dev，effective batch 16，560 steps）
  - `unsloth/Qwen3.5-2B`（備援提速版）：約 **1.3–1.8 小時**

## 3. 下載微調完成的 GGUF Q4_K_M 模型並在本機評測
```bash
mkdir -p /workspace/models/finetuned
kaggle kernels output <KAGGLE_USERNAME>/diaolong-judge-qwen35-4b-qlora -p /workspace/models/finetuned

# 直接搭配雕龍 --judge local 使用（檔名含 diaolong 自動啟用微調提示格式）
diaolong novel /path/to/chapters --judge local --local-model /workspace/models/finetuned/diaolong-judge-qwen3.5-4b-q4_k_m.gguf --out-dir /tmp/out

# 在 held-out 測試集上對照 Base vs Fine-tuned
python /workspace/diaolong-dev/scripts/eval_judge_compare.py \
  --base-model /workspace/models/Qwen3.5-4B-Q4_K_M.gguf \
  --finetuned-model /workspace/models/finetuned/diaolong-judge-qwen3.5-4b-q4_k_m.gguf
```
