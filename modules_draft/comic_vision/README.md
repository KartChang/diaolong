# comic_vision：漫畫成品圖的影像層檢查

這個模組補上雕龍漫畫檢查原本只看文字腳本的缺口，可以直接針對成品圖進行排版、文字與跨格一致性預掃，並整理出濃縮後的比較圖與判讀封包。

## 檢查流程

先用程式預掃，只把有線索的格子連同兩張全話比較圖交給視覺判讀，大幅減少需要送審的圖片數量：

1. **文字框與排版檢查**：自動定位每格下方的淺色文字框，依墨跡切出行與字。
   - 非最後一行以非標點字結尾時，列為斷行拆詞候選。
   - 句尾標點前的墨跡間距達到 18px 以上時，回報標點前多餘空白。
   - 墨跡太靠近或超出文字框左右邊界時，回報文字溢出。
   - 透過 RapidOCR（PP-OCRv4）偵測畫面內異常拉丁字元亂碼，以及無文字的空白介面面板。
   - 搭配系統安裝的 Tesseract（`chi_tra`）進行繁體字形交叉比對，降低簡繁誤判。
2. **跨格構圖一致性**：使用 Chinese-CLIP（`Xenova/chinese-clip-vit-base-patch16` 量化 ONNX）計算每格畫面向量，將相似度達到 0.93 以上的格子歸為重複構圖候選。模型檔需自行下載，詳見 `models/README.md`。
3. **固定特徵檢查清單與分拆判讀工作**：可依角色與道具定稿設定圖產生逐題檢核清單，並透過 `--trait-jobs` 拆成每份 1 至 3 格、最多 40 題的小份工作，方便分批交給視覺 AI 判讀後再合併結果。
4. **輸出比較圖與判讀封包**：
   - `contact-sheet.jpg`：全話縮圖聯絡表，方便比對構圖與角色整體外觀。
   - `detail-sheet.jpg`：原尺寸三欄細節圖，方便檢查小物件與細節走樣。
   - `judge_packets.jsonl`：未傳入線上 `judge` 回呼時，寫出所有待判讀封包。

## Python API 範例

```python
from comic_vision import analyze_comic

result = analyze_comic(
    panel_dir,                 # 內含 p01.jpg ... 的成品圖資料夾
    script_path=None,          # 對應的漫畫腳本 JSON（選用）
    model_sheet_dir=None,      # 定稿設定圖資料夾（選用）
    out_dir="./out/vision",    # 輸出 result.json、judge_packets.jsonl 與兩張比較圖
    judge=None,
    ledger_mode="flagged",     # "flagged" 只送有線索的格子；"all" 每格一包
    use_tesseract=True,
)
```

## 執行測試

```bash
python3 -m unittest discover -s modules_draft/comic_vision/tests -p 'test_*.py' -v
```
