# 雕龍（Diaolong）

雕龍是一套檢查中文長篇小說的審稿工具，也可以檢查條漫腳本和動畫分鏡。它最主要的用途，是找出跨章節才看得出來的矛盾。例如同一把鑰匙在前面寫成黃銅，後面卻變成銀色；某一章開頭的日期比前一章更早；角色在前面已經知道一件事，後面卻寫成不知道；或者後文重述前面的台詞時，內容和原本的說法對不上。

雕龍讓程式和 AI 分工合作。程式先逐章掃描全文，整理出人物、物品、地點、日期和角色認知的紀錄，並把可疑的地方標成候選。接著程式把每一章的正文、相關的前文出處和候選整理成判讀封包，交給 AI 判斷。AI 回報的每一筆問題，程式都會回到原文逐字核對引文，引文對不上的項目不會列入報告。

## 可以檢查哪些問題

- 章節順序和日期：章號跳號、後一章開頭的日期早於前一章、同一天內時間倒退、「昨天」「前天」這類相對時間和前文對不上。
- 物品和設定：物品的材質、顏色、數量前後不一，已經損毀或用完的物品又出現，物品的持有人沒有交代就換了人。
- 角色狀態：傷勢、衣著、所在位置、等級或境界在前後章之間不合理地改變。
- 角色認知：角色明明知道某件事，後文卻寫成不知道，或宣稱第一次知道早已知道的事。
- 台詞和重述：後文引用或重述前文的台詞、信件內容時，和原文不一致。
- 作品設定集：正文和作者提供的設定集衝突，例如年齡、外貌特徵或世界規則。
- 文字和格式：台灣繁體的錯字和量詞誤用（例如量詞「只」應寫作「隻」）、簡體字、大陸用語、引號沒有閉合、重複貼上的段落，以及 Markdown 記號殘留。
- 條漫和動畫：條漫腳本、動畫分鏡的格式與一致性檢查；條漫成品圖的文字框排版、畫面文字和固定特徵檢查。

程式能直接判定的問題會寫進報告。需要理解上下文才能判斷的問題，會放進判讀封包，交給 AI 判斷。

## 系統需求

- Python 3.11 以上。
- 執行時需要 numpy、onnxruntime、huggingface-hub 和 tokenizers，安裝方式見下一節。
- 漫畫成品圖的影像檢查需要另外安裝 Pillow、RapidOCR 等套件。
- 影像檢查若要交叉比對繁體字形，需要另外安裝 Tesseract 和繁體中文語言資料。動畫擷取影格會用到 ffmpeg。
- 開發和測試環境是 Linux 上的 Python 3.13。

## 安裝

在 Linux 或 macOS 上：

```bash
git clone https://github.com/KartChang/diaolong.git
cd diaolong
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

`requirements.txt` 裡的 numpy、onnxruntime、huggingface-hub 和 tokenizers 是必要的，因為帳本與檢索模組在載入時就會用到它們。如果沒有安裝，雕龍會停止執行，並指出是哪個模組無法載入。

若要檢查漫畫成品圖，再安裝影像檢查用的套件：

```bash
python -m pip install -r requirements-optional.txt
```

`rapidocr-onnxruntime==1.4.4` 宣告只支援 Python 3.12 以下。如果你使用 Python 3.13，請改用 `python -m pip install --ignore-requires-python -r requirements-optional.txt`。這個版本在 Python 3.13 上測試過，可以正常執行。

Windows 請在 PowerShell 執行 `py -m venv .venv`，再用 `.venv\Scripts\activate` 啟用虛擬環境。後續指令中的 `python` 也可以改成 `py`。

## 準備稿件

把每一章存成一個文字檔，放在同一個資料夾。檔名請用可以排序的編號，例如 `0001.md`、`0002.md`。每個檔案的第一行可以寫章名，段落之間用空行隔開。

```markdown
# 第1章　雨夜的委託

三月三日，晚上七點。

碼頭邊的舊書店在雨裡亮著一盞黃色的燈。
```

也可以使用每一章一個 JSON 檔的格式，欄位包括 `seq`、`chapter_title` 和 `paragraphs`。

## 用範例小說從頭跑一次

`examples/sample_novel/chapters/` 是一篇原創的短篇範例〈碼頭邊的舊書店〉，共五章。裡面刻意安排了幾個跨章節的錯誤：

- 第 3 章開頭的日期是三月二日，比第 2 章開頭的三月四日更早。
- 第 1 章和第 2 章的鑰匙是黃銅做的，第 3 章卻寫成銀色鑰匙。
- 第 4 章把量詞寫成「那只信封」，應為「那隻信封」。
- 第 5 章寫「你昨天說」，但陳木生說那句話是在第 2 章，中間隔了好幾天。
- 陳木生在第 2 章說自己十年前沒來過碼頭，第 4 章父親的信卻寫他每天傍晚都會來書店。這是角色說法前後不一的例子，故事裡後來由角色自己承認。

### 第一步：程式掃描

```bash
python diaolong novel examples/sample_novel/chapters --out-dir out/sample
```

執行後，`out/sample/` 會有這些檔案：

- `lint.json`：程式直接判定的問題。範例中第 3 章的日期倒退會列為 `N-H1-ORDER` 錯誤。範例各章都不到一般連載章節的長度，所以每一章也會有一筆「章節偏短」的提示，這不是錯誤。
- `ai_requests.jsonl`（另同步輸出相容舊版流程的別名檔 `ai_tasks.jsonl`，兩者內容相同）：交給 AI 判讀的封包，每一章一份。封包裡有本章正文、前文帳本摘錄和程式預掃的線索。例如第 3 章的封包會同時列出「銀色鑰匙」和前文的「黃銅鑰匙」，第 4 章的封包會標出「那只信封」的量詞問題。
- `summaries.md`：各章的摘錄式摘要。
- `cost_log.json`：這次執行的字數與估算用量。

### 第二步：交給 AI 判讀

如果你有 OpenAI 相容的 API，可以讓雕龍直接呼叫：

```bash
export DIAOLONG_API_KEY="你的金鑰"
python diaolong judge out/sample/ai_requests.jsonl --out out/sample/ai_responses.jsonl
```

如果沒有 API，也可以把 `ai_requests.jsonl` 裡每一筆的 `question` 和 `span` 交給你平常使用的 AI，請它依照封包裡的要求回覆 JSON，再把結果整理成下一節說明的格式。範例資料夾裡附了一份事先寫好的判讀結果 `examples/sample_novel/ai_responses.sample.jsonl`，可以直接用來練習第三步：

```bash
cp examples/sample_novel/ai_responses.sample.jsonl out/sample/ai_responses.jsonl
```

### 第三步：核對 AI 的回覆

```bash
python diaolong verify out/sample/lint.json out/sample/ai_responses.jsonl --source examples/sample_novel/chapters --out out/sample/verified.json
```

`verified.json` 會合併程式判定的問題，以及通過原文核對的 AI 判斷。使用附的範例判讀結果時，會多出四筆 AI 判斷：第 3 章的日期倒退、第 3 章的鑰匙材質、第 4 章的量詞，以及第 5 章的「昨天」。如果 AI 引用的句子在原文裡找不到，該筆判斷不會合併，程式會另外寫出需要重新判讀的請求。

## AI 判讀結果的格式

`ai_responses.jsonl` 每一行是一個 JSON 物件，對應一個封包：

```json
{"content_hash": "封包的 content_hash", "check_code": "N-UNIFIED-CHUNK", "location": "Ch.3 P.1", "diagnostics": [{"code": "N-LEDGER-ITEM", "severity": "error", "location": "Ch.3 P.4", "quote_anchor": "拿出那把銀色鑰匙", "message": "第 1 章和第 2 章寫的都是黃銅鑰匙，這裡卻寫成銀色鑰匙。"}]}
```

- `content_hash` 請照抄 `ai_requests.jsonl` 中同一個封包的值。
- `quote_anchor` 必須是原文中逐字出現的句子，建議 6 到 25 個字。
- `severity` 可以是 `error`、`warning` 或 `info`。
- 某個封包沒有問題時，`diagnostics` 寫成空陣列。

`diaolong judge` 會把每個封包的問題和內容送給 API，並要求模型只回覆 JSON。它支援 OpenAI、OpenRouter、本機的 Ollama（`http://localhost:11434/v1`）或其他相容的服務。如果封包很多，可以用 `python diaolong packets split out/sample --split 3` 分成幾組，分給不同的判讀者，再用 `python diaolong packets merge out/sample/packet_groups` 合併結果。

## 設定檔

複製 `config.example.toml` 為 `config.toml`，可以設定 `diaolong judge` 使用的 API 網址和模型名稱。API 金鑰只從環境變數讀取，不要寫進設定檔。`config.toml` 已列入 `.gitignore`。

```bash
cp config.example.toml config.toml
python diaolong judge out/sample/ai_requests.jsonl --config config.toml
```

設定的優先順序是：命令列參數優先於環境變數，環境變數優先於設定檔，最後才是程式內建的預設值。相關的環境變數如下：

- `DIAOLONG_API_KEY`：API 金鑰。沒有設定時，會改讀 `OPENAI_API_KEY`。
- `DIAOLONG_API_BASE`：API 網址。
- `DIAOLONG_MODEL`：模型名稱。
- `DIAOLONG_CONFIG`：設定檔路徑。
- `DIAOLONG_LEDGER_VECTORS=1`：啟用語意向量檢索，效果和 `--vectors` 相同。
- `DIAOLONG_COMIC_VISION_MODELS`：漫畫影像模型所在的資料夾。

## 作品設定集

如果你有作品設定集，可以用 `--bible` 指定，讓雕龍把正文和設定比對：

```bash
python diaolong bible template --out bible.json
python diaolong novel examples/sample_novel/chapters --bible bible.json --out-dir out/sample-bible
```

`python diaolong bible --help` 會列出設定集的轉換、輸出和檢查指令。

## 漫畫成品圖檢查

條漫預設只檢查腳本。加上 `--comic-vision` 並指定成品圖資料夾，才會檢查圖片。成品圖的檔名請依序命名為 `p01.jpg`、`p02.jpg`。

```bash
python diaolong comic tests/fixtures/comic/comic-script.json --comic-vision --comic-panels tests/fixtures/comic/panels --out-dir out/comic
python diaolong comic tests/fixtures/comic/comic-script.json --comic-vision --trait-checklist --trait-jobs --comic-panels tests/fixtures/comic/panels --model-sheets tests/fixtures/comic/model-sheet --out-dir out/comic-traits
```

`tests/fixtures/comic/` 裡是測試用的合成圖片和腳本。影像檢查會輸出比較圖和待判讀的封包，放在輸出資料夾的 `comic_vision/` 底下。

畫面文字辨識使用的三個 PP-OCR 模型和 Chinese-CLIP 的分詞檔已經附在 `modules_draft/comic_vision/models/`。跨格構圖比對用的 Chinese-CLIP 量化模型約 191 MB，沒有放進這個儲存庫。需要這項比對時，請自行下載：

```bash
curl -L -o modules_draft/comic_vision/models/cnclip_quantized.onnx \
  https://huggingface.co/Xenova/chinese-clip-vit-base-patch16/resolve/main/onnx/model_quantized.onnx
```

這個檔案來自 Hugging Face 的 `Xenova/chinese-clip-vit-base-patch16`，原始檔名是 `onnx/model_quantized.onnx`，下載後請改名為 `cnclip_quantized.onnx`。如果模型放在別的資料夾，可以用環境變數 `DIAOLONG_COMIC_VISION_MODELS` 指定。沒有下載模型時，其他影像檢查仍可執行；呼叫構圖比對時，程式會說明缺少哪個檔案，以及要從哪裡下載。

## 第 15 版開發中（0.15.0-dev）主要改進

- 新增逐段故事日帳 `build_day_ledger`，並以 `N-RELTIME-DAY` 直接核對「昨日／前日／昨夜／前夜」所指的日子與事件實際發生的日子。
- 新增 `N-KNOW-SURNAME`：角色以「姓＋姑娘／公子」等稱呼他人，但前文對話或文字沒有交代對方姓氏。
- 新增 `N-AGE-SPAN`：往事「N 年前」加上當時幼童年齡、其後經過年數，對照設定集所寫的現今年齡。
- 新增 `N-SPACE-CONT`：同一場景中人物仍在屋內，卻寫成「退回屋內」。
- 新增 `N-REVEAL-EARLY`：提供大綱或伏筆帳時，檢查正文是否提前用肯定語氣寫出預定較晚揭曉的往事。
- 設定集目錄可讀 `outline.md`，並能解析帶編號的角色段落、冒號後的年齡，以及非 F 開頭的伏筆編號；章節目錄不再把 outline、foreshadowing、chapters-plan 等規劃檔當成正文。

## 第 16 版（0.16.0-dev）主要改進

- **6 項新增確定性規則（通用敘事模式，不針對特定作品）**：
  - `N-SHICHEN-ARITH`：解析傳統時辰（子至亥＋初／正／過半／末／交界）與耗時（「近 N 個時辰」），以 1 時辰＝2 小時核對出發、耗時與抵達是否相符。
  - `N-DAY-GAP`：偵測同章內從早晨／午後直接跳到「天色已經擦黑／入夜後」且缺少中間時間過渡的斷層。
  - `N-OBJ-LEDGER`：追蹤逐章光源（油燈↔燭火衝突）、空屋宣告與後續固定家具衝突（「空蕩蕩的某室」vs 後章出現方桌／藥櫃）、帶入衝突的工具憑空消失，以及戰後遺落清點遺漏。
  - `N-PERCEPT-COND`：在視線受限狀態（夜暗分不清顏色、濃霧、伸手不見五指）到期（提燈／天亮／霧散）前，標記旁白越界寫出的明確顏色／材質細節，以及遠距（屋脊／遠處）的「半寸／一寸」微小位移描寫。
  - `N-RULE-LEDGER`：自動抽取正文中的明示能力／器物規則（例如需皮膚接觸才可讀心、平靜時僅剩微弱雜音、某器物人耳聽不見），並核對後續場景是否違反且未交代例外。
  - `N-KNOW-TERM`：擴展無來源知識檢查至首次斷言的專有名詞與未交代來源的稱謂，並建立知識帳本（親見／被告知／推論／無來源）。
- **既有誤報修正**：
  - `N-RELTIME-DAY` 與 `N-STATE-TIME`：正確辨識章首句內的「第 N 日／第 N 天」標記，並過濾人名與泛用環境詞重疊，大幅降低跨日誤報。
  - `N-REVEAL-EARLY`：區分「斷言／推測／歧義」，排除問句與推測語氣（「究竟是…還是」「也許」「心想」等），並提高詞彙重疊門檻。
- **純內容正規化雜湊（`content_hash`）**：`lint.json` 與審稿封包先將字串轉 NFC、換行統一 LF、鍵排序並排除會變動的 metadata 欄位後再算 SHA-256；同一份稿重跑兩次雜湊完全一致，改一字即變。

### 精簡審稿封包（`--packet`）

為減少人工或 LLM 審稿員重讀全文的 token 消耗，加上 `--packet` 會在輸出目錄額外產生 `review_packet.md` 與 `review_packet.json`，內含：
1. 依信心度排序的旗標清單（每筆僅附 ±1 句最小引文、章段、規則碼與單行理由）。
2. 逐章濃縮帳本（故事日、時辰錨點、光源、攜帶／遺落物件、明示規則、專詞知識帳本）。

```bash
python diaolong novel <章節目錄> --bible <設定集目錄> --packet --out-dir <輸出目錄>
```

### 盲審控制組比對工具（`diaolong compare`）

將人工或盲審 LLM 列出的硬傷清單（JSON 或 Markdown）與雕龍 `lint.json` 比對，計算召回率、漏抓清單（新規格候選）與僅雕龍旗標：

```bash
python diaolong compare --findings panel_findings.json --report <雕龍輸出目錄> --out compare.md
```

`--findings` 支援格式：
- **JSON**：陣列元素為 `{"id": "H1", "chapters": [4], "span": "原文片段", "description": "問題簡述"}`（或單章 `"chapter": 4`）。
- **Markdown**：清單 `- [H1] ch4 「原文片段」 問題簡述`，或表格 `| id | chapter | span | description |`。

### 植入錯誤答案卷與分層評測框架（`diaolong eval`）

自動產生 6 大類（`time_shichen`、`object`、`perception`、`ability_rule`、`knowledge`、`day_gap`）的正例＋合法負例封存答案卷，或對任意乾淨小說章節做單點擾動植入，分層量測精確率、召回率、兩向定位率與乾淨章誤報率：

```bash
python diaolong eval --synthetic --per-category 5 --seed 42 --out eval_report.md
python diaolong eval --chapters <乾淨章節目錄> --seed 42 --save-suite suite.json --out eval_manuscript.md
```

## 第 14 版（0.14.0）主要改進

- **固定屬性跨章衝突主動比對（小說／條漫／動畫通用）**：新增 `N-H4-FIXED-TRAIT`、`CM-FIXED-TRAIT` 與 `AN-FIXED-TRAIT`。帳本記錄地點、門窗構造、物品材質、角色左右固定特徵與數量上限後，後文或後續分鏡只要出現同實體、同屬性的不同數值，即使沒有「以前」「上次」等提示詞，程式也會主動拉出前後原文建立高優先候選。若兩處之間出現「燒毀、重建、更換、翻修」等狀態變更事件，會自動取消該候選。
- **實體別名正規化與消歧**：區分地名與組織後綴（例如「清河縣」「清河渡口」「清河上游」「清河幫」不再混成同一個實體），同時把指示詞與「的」字結構（「那扇烘焙坊的後門」與「烘焙坊後門」）歸併到同一正規名稱。
- **硬帳／軟帳雙隊列分離與獨立預算**：將跨章設定、固定屬性、角色認知與時間線等**硬帳候選**，和文風、重述、語句通順等**軟帳提示**分開排版與計數，軟帳另設獨立壓縮上限，避免大量文風提示擠掉跨章矛盾候選。
- **相對時間換算故事天數**：`N-H4-RELTIME` 支援「昨晚」「前兩夜」「N天前」等相對時間詞，先將章節日期與跨日線索換算成故事天數再比對，天數不合時直接標出差值並提升為高優先候選。
- **排除舉證檢核與漏檢歸因**：`verify_and_merge_ai_responses` 支援檢查硬帳必查項（`required_hard_checks`）是否已附 `checked_items` 證據，未核對的項目會退回重判佇列；另新增 `diaolong_pkg/eval_utils.py`，可將漏檢項目分成「未檢索到（`not_retrieved`）」與「已檢索但誤判（`retrieved_but_misjudged`）」。
- **通用章節抓取工具**：新增 `scripts/fetch_aimake.py`，修正舊版正規表示式缺少反斜線的問題，並透過公開 API 自動更新章節清單，輸出目錄可用 `--out-dir` 或環境變數 `DIAOLONG_FETCH_OUT` 指定。
- **實務修正**：統一套件與報表版本字串為 `0.14.0`；修正無分級標頭誤觸發 `N-H6-WARN` 與仵作／修仙題材豁免；收緊物品損毀至子句層級、修為歸屬至同句角色；豁免「倒抽一口冷氣」被誤判成現代電器；過濾「退後一步」與「安靜／發抖」等雜訊；統一輸出排序確保重跑時 `content_hash` 一致；補上 `packet_expansion_ratio` 與 `queue_stats` 統計欄位。

### 選用語意向量模型（`--vectors`）

若要啟用 `--vectors` 語意向量檢索，需先將 `Xenova/bge-small-zh-v1.5`（建議固定修訂版 `75c43b069aac4d136ba6bc1122f995fedcfd2781`）下載至本機 Hugging Face 快取，檢索模組預設僅讀取本機快取：

```bash
python -c "from huggingface_hub import snapshot_download; snapshot_download('Xenova/bge-small-zh-v1.5', revision='75c43b069aac4d136ba6bc1122f995fedcfd2781', allow_patterns=['onnx/model_quantized.onnx', 'tokenizer.json', 'tokenizer_config.json', 'config.json'])"
```

## 執行測試

```bash
python -m unittest discover -s tests -v
python -m unittest discover -s modules_draft/ledger/tests -v
python -m unittest discover -s modules_draft/timeline/tests -v
python -m unittest discover -s modules_draft/comic_vision/tests -v
python -m unittest discover -s resources_draft -p 'test_*.py' -v
```

漫畫影像相關的測試需要選用套件。

## 已知限制

- 雕龍不會自己判斷所有問題。程式負責找出候選並核對引文，語意上的判斷仍然要靠 AI 或人工閱讀。
- 開發過程中的盲測樣本很小。第 11 版的召回率是 11/22，經原文核實後的精確率是 12/16。第 12 版的召回率是 4/9，對照答案卷的精確率是 4/5，經原文核實後的精確率是 5/5。第 13 版與第 14 版尚未在未見章節上完成獨立盲測（未使用的盲測視窗保留未動，待獨立答案卷與新判讀者流程執行）；第 14 版已通過 136 項單元與合成植入錯誤測試（無選用 Pillow 環境下 132 項通過、4 項影像旗標測試自動略過，涵蓋小說、條漫與動畫三種模式）。這些數字只能當作參考，不能當作準確率的保證。
- 部分規則是依照特定作品的寫法調整的，例如時間詞和場景詞的判斷。換一種文類或敘述習慣時，可能會多出誤報，也可能漏掉問題。
- 程式預掃會列出不少需要 AI 排除的線索，判讀時要逐條對照原文。
- 範例小說的章節比一般連載章節短，只用來示範流程。

### 本地 CPU 語意覆核層（`--judge local`，免費離線）

```bash
# 啟用本地 llama.cpp + Apache-2.0 GGUF 模型（預設 Qwen3-4B-Q4_K_M）進行兩階段語意覆核：
# Pass 1（逐章事實表視窗 + JSON Schema 約束）→ 逐字引文核驗 → Pass 2（引文對覆核）
diaolong novel /path/to/chapters --judge local --out-dir /path/to/out

# 指定自訂 GGUF 模型（例如 1.7B 加速對照）
diaolong novel /path/to/chapters --judge local --local-model /workspace/models/Qwen3-1.7B-Q4_K_M.gguf --out-dir /path/to/out
```
