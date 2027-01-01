# timeline（草稿）：跨章時間線一致性候選產生器

獨立、只用 Python 標準庫。輸入一部作品的有序章節，抽出時間表達，建立帶信心值的時間線，輸出**候選**片段包給 AI 判斷。**不輸出最終判定。**
尚未接入 diaolong_pkg；本目錄以外的雕龍程式沒有修改。

## 檔案

- `timeline.py`：模組本體。
- `__init__.py`：讓 `modules_draft/timeline` 可作為套件匯入。
- `cli.py`：命令列，對一個章節資料夾依 slug 分作品執行。
- `tests/test_timeline.py`：15 個合成案例。
- `STATUS.md`、`DECISIONS.md`：進度與決策。

## API

```python
from timeline import analyze_work, analyze_directory, candidates_to_ai_requests

result = analyze_work(chapters, work_id="slug")
```

`chapters` 可為：
- diaolong raw JSON 的 dict 串列（`seq`、`chapter_title`、`paragraphs`）；
- 章節全文字串串列（支援 `[P12] 內文` 標記，或一般空行分段；標題與 metadata 行會略過）；
- `(seq, text)` 串列；
- `Chapter` 物件串列。

`load_chapter_files(paths, work_id)` 讀 `<slug>_<nn>.txt|md`，依檔名尾數排序。
`analyze_directory(dir)` 依 slug 分組，回傳 `{slug: WorkTimeline}`。

### WorkTimeline

| 欄位 | 內容 |
|---|---|
| `work_id` | 作品 slug |
| `chapters` | 章序清單 |
| `mentions` | `Mention` 串列 |
| `timeline` | `TimelinePoint` 串列（場景時間錨點） |
| `candidates` | `Candidate` 串列 |
| `stats` | 章數、段落數、各類提及數、各角色數 |

`Mention.kind`：`abs_date`（二月二日、臘月二十八、民國…年、農曆）、`weekday`、`clock`（晚上九點、二十一時四十分、23:13）、`tod`（清晨、傍晚、子時、辰時…）、`relative`（昨天、前天、隔天、第二天、當晚、三天後、三天前）、`countdown`（`29 日 23 時 59 分 58 秒`、`倒數：50:12:09`、`剩餘時間：03:00`）、`remaining`（還有四十個小時、只剩四天）、`duration`（過了兩分鐘、三十分鐘後）。

`Mention.role`：`scene`（場景時間）、`reference`、`scheduled`（告示、期限、未來日期）、`habitual`（每天、每年）、`flashback`、`dream`、`quoted_doc`（簿冊、紀錄引文）、`frozen`（停擺的鐘、鐘樓指針）、`duration`。只有 `scene` 會推動時間線。

`TimelinePoint`：`seq`、`pid`、`day_lo/day_hi`（作品內日序）、`minute_lo/minute_hi`（當日分鐘，時段詞給區間）、`label`、`confidence`、`source`。

### Candidate

| 欄位 | 內容 |
|---|---|
| `cid` | TL001… |
| `kind` | `countdown_vs_clock`、`time_backwards`、`date_backwards`、`relative_date` |
| `confidence` | 0–1，候選強度，不是判定 |
| `location` | 例如 `104 P16` |
| `related` | 相關位置 |
| `packet` | 給 AI 的片段包，≤ 400 字 |
| `question` | 給 AI 的問題 |
| `detail` | 數值細節（倒數減少秒數、場景經過區間等） |

`candidates_to_ai_requests(result)` 轉成 diaolong `AIRequest` 風格的 dict（`check_code` 為 `TL-<KIND>`，`checklist_code` 為 `H4`，`span` 為 packet），可直接併入 `ai_requests.jsonl` 流程。

## 判斷邏輯（摘要）

- **倒數與時鐘**：相鄰兩個遞減的倒數讀數視為同一倒數（讀數變大視為重置或另一個倒數）。比較倒數減少量與兩處場景時間的差；場景時段詞用區間（傍晚約 17:00–19:00）。差距需超過 60 分鐘，且倒數減少量小於場景經過下限的一半，或大於上限兩倍加 60 分鐘，才列候選。場景時間可跨章繼承（例如 103 章沒有時間標記時沿用 102 章的傍晚）。
- **時間倒退**：同一章內，段落開頭或「現在／手機」引出的場景時間比前文早 45 分鐘以上，且不是跨午夜，列候選。回憶、夢、每天、停擺的鐘、引文不列入。跨章的場景切換不據此列候選。
- **日期倒退**：場景日期早於前文場景日期，列候選。民國紀年、頁面標註日期、未來日期不推動場景日期。
- **相對日期**：對「昨天／前天／昨晚」等，取該句其餘內容的詞，在更早的章節找最早出現處作為事件錨點；錨點若是告示、或本身含「昨天／那天」等引用，略過。要求至少兩個非常見人名的共同詞。錨點日與「目前日＋相對位移」不符時列候選。
- **日序推進**：絕對日期差、隔天／第二天／三天後、跨午夜、夜裡之後的清晨、章首清晨接前章午後或夜裡。

## 命令

```bash
cd modules_draft/timeline
python3 -m unittest discover -s tests -v
python3 cli.py /path/to/chapters --out /tmp/timeline.json --packets /tmp/packets.md
```

## 限制

- 開發時只用少量章節和合成案例檢查過，還沒有在大量不同作品上驗證。
- 相對日期連結依賴詞面重疊，換句話說的事件可能連不到；日序推估錯誤會直接造成漏報或誤報。
- 時間倒退候選只由合成案例驗證。
