# 漫畫影像檢查（comic_vision）模型下載說明

為了避免 Git 儲存庫過大，超過 20MB 的 ONNX 模型檔不納入版本控制。

## 1. 跨格重複構圖檢查：Chinese-CLIP 量化模型（約 190MB，選用）

如果需要使用 `comic_vision` 的跨格影像相似度比對，請從 Hugging Face 的 `Xenova/chinese-clip-vit-base-patch16` 下載以下兩個檔案，放進本資料夾（`modules_draft/comic_vision/models/`），或用環境變數 `DIAOLONG_COMIC_VISION_MODELS` 指定你存放的資料夾：

- `onnx/model_quantized.onnx` → 重新命名為 `cnclip_quantized.onnx`
- `tokenizer.json` → 重新命名為 `cnclip_tokenizer.json`

也可以直接用 Python 下載：

```bash
python3 -c '
import shutil
from pathlib import Path
from huggingface_hub import hf_hub_download

dst = Path("modules_draft/comic_vision/models")
dst.mkdir(parents=True, exist_ok=True)
shutil.copy2(hf_hub_download("Xenova/chinese-clip-vit-base-patch16", "onnx/model_quantized.onnx"), dst / "cnclip_quantized.onnx")
shutil.copy2(hf_hub_download("Xenova/chinese-clip-vit-base-patch16", "tokenizer.json"), dst / "cnclip_tokenizer.json")
print("下載完成：", dst)
'
```

若未下載這個模型，呼叫跨格影像向量函式時會回報明確的缺檔錯誤，其餘文字框排版檢查與比較圖產生仍可正常運作。

## 2. 畫面文字辨識：RapidOCR 與 Tesseract（選用）

- `rapidocr-onnxruntime` 安裝後會自動使用套件內建的 PP-OCRv4 模型，不需要手動下載。
- 若需要繁體字形雙重比對，請在系統層額外安裝 Tesseract 與繁體中文語言包（例如 Ubuntu／Debian：`sudo apt install tesseract-ocr tesseract-ocr-chi-tra`）。
