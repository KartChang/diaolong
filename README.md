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
- `ai_requests.jsonl`：交給 AI 判讀的封包，每一章一份。封包裡有本章正文、前文帳本摘錄和程式預掃的線索。例如第 3 章的封包會同時列出「銀色鑰匙」和前文的「黃銅鑰匙」，第 4 章的封包會標出「那只信封」的量詞問題。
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
- 開發過程中的盲測樣本很小。第 11 版的召回率是 11/22，經原文核實後的精確率是 12/16。第 12 版的召回率是 4/9，對照答案卷的精確率是 4/5，經原文核實後的精確率是 5/5。第 13 版還沒有在沒看過的章節上做盲測。這些數字只能當作參考，不能當作準確率的保證。
- 部分規則是依照特定作品的寫法調整的，例如時間詞和場景詞的判斷。換一種文類或敘述習慣時，可能會多出誤報，也可能漏掉問題。
- 程式預掃會列出不少需要 AI 排除的線索，判讀時要逐條對照原文。
- 範例小說的章節比一般連載章節短，只用來示範流程。
