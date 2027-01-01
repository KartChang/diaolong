# 雕龍第七輪｜事實檢索與判讀測試

這組工具用來分辨三種情形。關鍵原句有沒有進入事實表？送給模型時是否仍然完整？證據齊全時能否辨認矛盾及合理的對照情境？

## 在專案根目錄試跑

使用 Python 3.11 以上。以下命令只用標準庫，不需模型或網路。Windows 可把 `python3` 換成 `py -3 -X utf8`。請使用尚未建立的輸出目錄。

```sh
python3 -B tools/astra_r7/run_focus.py
python3 -B tools/astra_r7/probe.py
python3 -B tools/astra_r7/test_micro.py
python3 -B tools/astra_r7/micro.py audit tools/astra_r7/demo/cases.jsonl
python3 -B tools/astra_r7/micro.py make tools/astra_r7/demo/cases.jsonl out/r7-demo --stage both
python3 -B tools/astra_r7/micro.py score out/r7-demo/private_key.jsonl tools/astra_r7/demo/mock-answers.jsonl
```

`run_focus.py` 執行目前三份事實檢索相關測試中無參數的普通測試函式，範圍限於這三份檔案。`probe.py` 會印出合成案例的選句結果。可在相同資料及字數限制下，比較修補前後的差異。

示範資料只有兩對合成案例。四種條件合計 16 格，去除重複輸入後有 10 個請求。第一對在短名單中缺少了關鍵編號，因此同一條件下的正反例輸入完全相同。`mock-answers.jsonl` 僅用於驗證計分流程。

## 如何進行配對實驗

先用 `audit` 檢查舊版凍結的事實表。以新程式重建的表需另存版本，不能拿來推斷上次判讀實際收到的內容。

| 條件 | 前文來源 | 提問方式 |
| --- | --- | --- |
| E0 | 人工核定的充分原句 | 中性問句 |
| E1 | 與 E0 相同 | 依目標句選出的狀態問題 |
| S0 | 從事實表自動選出的短名單 | 中性問句 |
| S1 | 與 S0 相同 | 與 E1 相同的狀態問題 |

先用 `make --stage reader` 跑 E0、E1，再視需要用 `--stage short` 跑 S0、S1。固定模型、提示格式、視窗與輸出上限。若要一次執行四種條件，使用 `--stage both`。相同輸入只計一次請求，對應到多格時仍須視為同一觀察。

### 準備資料

依照 `demo/cases.jsonl`，每行放一筆 UTF-8 JSON，按原稿順序給定原句。

- `case` 唯一，`pair` 標示配對。每對包含一筆 `hard`（明確互斥）或 `review`（值得人工複查），另有一筆 `quiet`（無須提醒）。`audit` 可省略 `pair` 和 `oracle_ids`。
- 用 `rows` 內嵌原句，或用 `source` 指向相對於測試檔的原文 JSONL。每句有唯一的 `sid`、整數 `chapter` 和原文 `text`。`focus` 為待核對的句子 ID。
- `sheet` 指向含 `target_chapter` 和 `entries` 的事實表 JSON。每筆須有 `sid`、`quote`，會核對原文。也可直接填 `sheet_ids`，此時僅核對 ID。
- `sufficient` 列出一組或多組充分證據。每組內各句都要齊全，任一組完整即可。排除目標句本身。`oracle_ids` 指定人工選定的前章原句，連同本章視窗應涵蓋必要線索，包括能解除疑點的證據。
- 選填的 `actual_ids` 只記錄已確認實際送達且未截斷的完整原句，含目標句。無可核對的發送記錄就省略，結果會顯示 `null`。工具無法自行確認模型端截斷。
- `short_ids` 可指定事先凍結的短名單，須為事實表的子集。省略時依目標句的雙字重疊與同章相鄰句選取。`--top` 預設 5 句。
- `mode` 預設 `chapter`，取本章目標句前後各最多 2 句，可用 `--radius` 調整。`live` 只保留本章截至目標句的片段。評估邊寫邊查時，上游的事實表也必須只用當時可見的內容。

### 判讀與計分

逐行獨立送出 `requests.jsonl` 中的完整物件，保留 `id`。勿向判讀器提供答案、配對關係、`private_key.jsonl` 或 `private_audit.json`。每個請求回傳一行 JSON。

```json
{"id":"原請求的 ID","label":"review","refs":["C01.S03","C02.S03"],"why":"右腕才剛握不穩，兩分鐘後單手提起重物，可能需要補充交代。"}
```

`pairs_both_aligned` 計算正反例都符合預期的組數。應提示的案例還須引用完整的一組證據。`indistinguishable` 標記相同輸入卻有不同預期答案的情況。理由是否成立仍需人工核對。這項實驗已指定目標句，無法據以推算全書自動找錯的召回率。

### 修補範圍與限制

- 事實表與檢索排除目標章之後的章節。第三版檢索保留不同位置的重複事件，依稿本順序輸出，並限制鄰句留在同一章。
- 第三版對同章、成對且跨句的「」、 『』及雙彎引號整組取捨。補入對話後句數可能超過 `per_entity`，仍受 `global_cap` 限制。整組超出預算時會增加 `quote_units_over_budget`。跨章對話和缺引號仍有風險。
- 保留各次事件可能增加表長。若只留首尾兩句，中間狀態仍可能遺失。請在相同預算下檢查每案的實際覆蓋。

真稿、原始請求、逐句答案及私有對照檔請留在本機。公開討論只需版本、匿名統計、可重現的合成例與待確認問題。
