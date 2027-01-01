# 雕龍新一代核心模組：跨章設定帳本（Story-State Ledger）

路徑：`modules_draft/ledger/`

## 定位與解決問題
專注抓出「單看單章正常，但跨章上下文對不起來」的核心寫作問題：
1. **物件與庫存（`N-LEDGER-ITEM`）**：已消耗／遺失／毀損物件再度使用、憑空出現未取得物件、數量／外觀屬性飄移、語意別名物件衝突（例：「老刀／柴刀」vs「那柄鏽刀」）。
2. **人物狀態（`N-LEDGER-CHAR`）**：已死角色再行動、重傷未癒卻正常使用傷部、外貌左右側翻轉、親屬稱謂矛盾、角色名誤寫飄移、極短段落雙地分身。
3. **能力／數值（`N-LEDGER-ABILITY`）**：修為境界倒退或無故大跳躍、遊戲等級異常、累計數值無消耗驟降。
4. **世界觀與物理常識（`N-LEDGER-WORLD`）**：依作品類型（純修仙／都市修仙／網遊／都市）偵測時代科技出戲、違背物理常識片段，並透過向量檢索比對前文既定規則／禁令。
5. **地理與行進時間（`N-LEDGER-TRAVEL`）**：兩地距離或通勤時間前後大幅矛盾。
6. **時間線與前文指涉（`N-LEDGER-TIME`）**：自動掛接 `modules_draft/timeline/timeline.py`（若存在），並結合混合檢索核對「昨天／三天前／說過／第一頁」等前文指涉。
7. **語意換句重述（`N-LEDGER-RESTATE`）**：啟用向量時以餘弦相似度抓出字面不同但語意高度重複的近距重述。

## 架構設計原則
- **長距有效區間**：帳本事實從第 1 章起持續有效至明確變更／癒合／重新取得，第 110 章仍可與第 3 章比對。
- **明確矛盾提示封包（≤600 字元）**：每個 `AIRequest` 必含【帳本事實（附章段出處）】＋【前文檢索（BM25+向量）】＋【待審段落】，並明確要求 AI 判讀是否構成設定／連貫性矛盾。
- **可選本地 CPU 中文向量檢索**：使用 `Xenova/bge-small-zh-v1.5`（`onnx/model_quantized.onnx`，512 維，`onnxruntime` + `tokenizers` + `numpy`），每部作品持久化至 SQLite；無法載入或 `enable_vectors=False` 時自動降級為純中文 BM25。
- **預算不靜默丟包**：觸發 `max_ai_chars` 或 `max_ai_requests` 上限時，必於 `uncovered_spans` 回報未覆蓋候選。

## 接入 `diaolong_pkg` 的 API
`diaolong_pkg/novel.py` 已有 `_try_external_ledger_check(ctx)` 外掛介面：
- 使用預設的 unified 封包模式時會自動啟用帳本。legacy 模式下，設定環境變數 `DIAOLONG_ENABLE_LEDGER=1` 才會啟用。
- 設 `DIAOLONG_LEDGER_VECTORS=0` 可強制降級為純 BM25。
- 直接呼叫 Python API：
```python
from modules_draft.ledger import run_ledger_check, verify_and_merge
res = run_ledger_check("my_work", chapters, enable_vectors=True, ledger_path="out/ledger.json", index_db_path="out/idx.sqlite")
# res["ai_requests"], res["uncovered_spans"], res["stats"], res["ledger"]
```
