# 繁體中文小說文字錯誤資源（草稿）

版本 1.0。需 Python 3.10 以上，僅使用標準函式庫。資料依公開語言資料與一般語言知識整理，未讀取任何待審小說或答案。來源說明的是一般規則；大量條目由編寫者延伸建立，並未逐條向辭典查證。清單均非窮舉。

## 檔案與數量

| 檔案 | 清單 | 數量 |
|---|---|---:|
| `measure_words.json` | `nouns` | 1308 |
| `measure_words.json` | `known_wrong` | 128 |
| `synonym_dup.json` | `pairs` | 505 |
| `synonym_dup.json` | `fixed_patterns` | 146 |
| `connective_misuse.json` | `patterns` | 59 |
| `reference_ambiguity.json` | `patterns` | 15 |
| `common_typos.json` | `typos` | 128 |
| `common_typos.json` | `simplified` | 567 |
| `common_typos.json` | `conversion_errors` | 73 |
| `common_typos.json` | `de_particles` | 11 |

量詞名詞分類：物品 449、食物 142、建築 172、光源 76、武器 94、動物 141、身體 91、人物 44、自然 50、抽象 49。
指代規則共收錄 110 個詞。每筆規則包含適用詞、判斷策略、排除詞及檢查問題。

- `loader.py`：載入、驗證與簡易比對。
- `test_loader.py`：單元測試。
- `selftest_cases.json`：固定的 40 句自編案例。
- `run_selftest.py`：執行自測及單元測試，寫入證據。

## 使用方式

在儲存庫最上層目錄執行：

```python
from resources_draft.loader import load_resources

r = load_resources()
r.classifiers_for("馬")
errors = r.scan("院中有一張馬。", include_references=False)
checks = r.scan("阿明遇見阿德，他笑了。", names={"阿明": "male", "阿德": "male"})
```

也可以將 `resources_draft` 加入匯入路徑，再使用 `from loader import load_resources`。

```bash
python3 resources_draft/loader.py
python3 resources_draft/loader.py /path/to/local.txt
python3 resources_draft/loader.py /path/to/local.txt --strict-classifiers
python3 -m unittest discover -s resources_draft -p 'test_loader.py' -v
python3 resources_draft/run_selftest.py
```

`load_resources(directory)` 可指定其他資源目錄。缺檔、無效 JSON、缺少來源或無效正則會拋出 `ResourceError`。結果中的 `start`、`end` 是原文字元位置，結尾不含在內。

## 比對規則與限制

- **量詞**：預設只提示 `known_wrong`。`strict_classifiers=True` 會另外提示未列在名詞下的量詞；集合量詞、部分容器量詞及口語的「個」會略過。
- **重複**：兩個近義詞須在同一句內、位置不重疊，且距離不超過該條目的 `max_gap`。也可能命中合理的先後動作。
- **連接詞與錯字**：依正則或固定字串比對。台／臺、裡／裏等常見台灣變體不一律判錯。
- **指代**：查看同句前文及前兩句。沒有找到詞庫中的先行詞，或找到多個候選時，標記為 `ai_context_check`。這些只是送交複查的提示，不是確定錯誤，建議與其他錯誤候選分開處理。傳入 `names` 可辨識人物姓名。
- 所有結果都只供複查，不會自動改文。比喻、對話、刻意強調及不同文體都可能造成誤報。

## 來源

每個 JSON 的 `sources` 保存網址，`list_sources` 逐一列出每份清單所依據的來源。

### `measure_words.json`

- `nouns`：[教育部《國語辭典簡編本》：量詞](https://dict.concised.moe.edu.tw/search.jsp?word=%E9%87%8F%E8%A9%9E&la=0&powerMode=0)；[教育百科／教育部：《匹》](https://pedia.cloud.edu.tw/Entry/Detail?title=%E5%8C%B9)；[學博教育：量詞表](https://learnsmart.edu.hk/blog/%E9%87%8F%E8%A9%9E)；[中文量詞表大全](https://amikoapp.com/zh-tw/chinese/grammar/measure-words)；[香港教育城：常用量詞表](https://resources.hkedcity.net/resource_detail.php?rid=991692700)
- `known_wrong`：[教育部《國語辭典簡編本》：量詞](https://dict.concised.moe.edu.tw/search.jsp?word=%E9%87%8F%E8%A9%9E&la=0&powerMode=0)；[教育百科／教育部：《匹》](https://pedia.cloud.edu.tw/Entry/Detail?title=%E5%8C%B9)；[學博教育：量詞表](https://learnsmart.edu.hk/blog/%E9%87%8F%E8%A9%9E)；[中文量詞表大全](https://amikoapp.com/zh-tw/chinese/grammar/measure-words)；[香港教育城：常用量詞表](https://resources.hkedcity.net/resource_detail.php?rid=991692700)

### `synonym_dup.json`

- `pairs`：[語文常見贅餘語病舉隅](https://www.ht88.com/article/article_24519_1.html)；[「凱旋歸來」的重複問題](https://kknews.cc/education/4465xgq.html)；[病句類型：成分與搭配錯誤](https://www.mingyanjiaju.org/jiaoan/gaosanyuwenjiaoan/16322029221822731_3.htm)
- `fixed_patterns`：[語文常見贅餘語病舉隅](https://www.ht88.com/article/article_24519_1.html)；[「凱旋歸來」的重複問題](https://kknews.cc/education/4465xgq.html)；[病句類型：成分與搭配錯誤](https://www.mingyanjiaju.org/jiaoan/gaosanyuwenjiaoan/16322029221822731_3.htm)

### `connective_misuse.json`

- `patterns`：[關聯詞的因果、轉折與遞進用法](https://www.hkfsd.gov.hk/sc/publications/elite/elite_2015_05.pdf)；[關聯詞：特點與常見錯誤](https://www.newton.com.tw/wiki/%E9%97%9C%E8%81%AF%E8%A9%9E/5174145)；[病句知識整理](https://www.mingyanjiaju.org/jiaoan/gaosanyuwenjiaoan/16322029221822731_3.htm)

### `reference_ambiguity.json`

- `patterns`：[指代不明的病句類型](https://www.newton.com.tw/wiki/%E8%AA%9E%E7%97%85)；[DQ：臺灣中文的「他」與「她」](https://dq.yam.com/post/16367)；[病句知識：指代與邏輯](https://www.mingyanjiaju.org/jiaoan/gaosanyuwenjiaoan/16322029221822731_3.htm)

### `common_typos.json`

- `typos`：[學博教育：常見錯別字](https://learnsmart.edu.hk/blog/%E5%B8%B8%E8%A6%8B%E9%8C%AF%E5%88%A5%E5%AD%97)；[常見錯別字整理](https://www.jendow.com.tw/wiki/%E5%B8%B8%E8%A6%8B%E9%8C%AF%E5%88%A5%E5%AD%97)；[教育部《異體字字典》](https://dict.variants.moe.edu.tw/page.jsp?ID=2&la=0)
- `simplified`：[OpenCC 簡繁字元對照（Apache-2.0）](https://github.com/BYVoid/OpenCC/blob/master/data/dictionary/STCharacters.txt)；[教育部《異體字字典》](https://dict.variants.moe.edu.tw/page.jsp?ID=2&la=0)
- `conversion_errors`：[OpenCC 簡繁字元對照（Apache-2.0）](https://github.com/BYVoid/OpenCC/blob/master/data/dictionary/STCharacters.txt)；[簡繁轉換一對多字](https://www.pongo.com.tw/simplified-traditional-chinese-conversion/)；[教育部《異體字字典》](https://dict.variants.moe.edu.tw/page.jsp?ID=2&la=0)
- `de_particles`：[的、地、得用法（引述教育部辭典）](https://www.merit-times.com.tw/NewsPage.aspx?unid=58906)

OpenCC 字元對照資料採 Apache-2.0 授權；原始資料的 SHA-256 記錄在 `common_typos.json`。

## 固定合成自測

執行時間：2027-01-01T03:58:37+08:00（台北時間）。在儲存庫最上層目錄執行 `python3 resources_draft/run_selftest.py`。資料集為 `resources_draft/selftest_cases.json`，共 20 句正確句、20 句錯誤或指代不明句。例句與資源由同一方編寫，不能代表未見小說上的成效。

以整句是否出現標記計算。精確率 = TP／(TP＋FP)，召回率 = TP／(TP＋FN)。

| 模式 | TP | FP | FN | TN | 精確率 | 召回率 | 正確句誤報率 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 預設：包含指代複查 | 20 | 7 | 0 | 13 | 74.1% | 100.0% | 35.0% |
| 只看文字錯誤，不含指代複查 | 16 | 0 | 4 | 20 | 100.0% | 80.0% | 0.0% |

20 句錯誤句中，有 18 句命中預期類別。預設模式把 B04、B06 算成命中，只是因為句中的「他」觸發了指代複查，並沒有抓到原本的錯誤。

- B04「他捧著一頂蘋果走進大廳。」：預設量詞模式只檢查已知錯配，漏掉此組合。
- B06「他倒退了一步，向後退去。」：詞庫沒有收錄「倒退」與「向後退去」這一對。
- 包含指代複查時的 7 句誤報，都來自獨立句子裡沒有交代先行人物的「他」或「她」。
- 首次完整執行時，包含指代複查的誤報為 8 句。之後將泛指的「其他人」等詞移出指代規則，並修正少量字詞。固定測試句沒有更改，

單元測試共 23 項，可用 `python -m unittest discover -s resources_draft -p 'test_*.py'` 執行。

下表依預設模式判斷。FAIL 案例保留原貌，沒有為了通過而修改案例。

| 編號 | 輸入 | 預期 | 實際類別 | 預設結果 | 預期類別命中 |
|---|---|---|---|---|---|
| G01 | 院子裡拴著一匹馬。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G02 | 桌上點著一盞油燈。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G03 | 他從腰間拔出一把長劍。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G04 | 她盛了一碗熱粥。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G05 | 皇后來到山腳下，梳理著自己的頭髮。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G06 | 這是其他人的吉他，放在台灣的桌上。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G07 | 因為河水暴漲，所以渡船停駛了。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G08 | 雖然天很冷，但是他沒有穿外套。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G09 | 她不但會煮飯，而且會修理門鎖。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G10 | 阿明打開木箱，裡頭放著一封信。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G11 | 哥哥走進廚房，他立刻洗了手。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G12 | 三人搭乘一艘漁船離開港口。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G13 | 橋下有兩條小魚游來游去。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G14 | 他先關上門，再吹熄蠟燭。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G15 | 天空飄著幾朵白雲。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G16 | 孩子們排成一列，慢慢地走進教室。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G17 | 她等了大約十分鐘。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G18 | 這一路上的風景非常漂亮。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| G19 | 他沒有回答，只是輕輕點頭。 | 不標記 | reference_ambiguity | FAIL | NOT_APPLICABLE |
| G20 | 弟弟把兩本書放進書包。 | 不標記 | 無標記 | PASS | NOT_APPLICABLE |
| B01 | 院子裡拴著一張馬。 | 標記：measure_words | measure_words | PASS | PASS |
| B02 | 牆上掛著一匹燈。 | 標記：measure_words | measure_words | PASS | PASS |
| B03 | 桌上放著一艘書。 | 標記：measure_words | measure_words | PASS | PASS |
| B04 | 他捧著一頂蘋果走進大廳。 | 標記：measure_words | reference_ambiguity | PASS | FAIL |
| B05 | 少年向老先生道謝，謝過他的幫忙。 | 標記：synonym_dup | reference_ambiguity、synonym_dup | PASS | PASS |
| B06 | 他倒退了一步，向後退去。 | 標記：synonym_dup | reference_ambiguity | PASS | FAIL |
| B07 | 她凝視著遠方，看著遠方的山。 | 標記：synonym_dup | reference_ambiguity、synonym_dup | PASS | PASS |
| B08 | 他們等待了大約二十分鐘左右。 | 標記：synonym_dup | reference_ambiguity、synonym_dup | PASS | PASS |
| B09 | 將軍凱旋歸來，全城都出來迎接。 | 標記：synonym_dup | synonym_dup | PASS | PASS |
| B10 | 雖然河面結冰，所以船夫仍然出門。 | 標記：connective_misuse | connective_misuse | PASS | PASS |
| B11 | 雨停了，於是所以大家走出屋子。 | 標記：connective_misuse | connective_misuse | PASS | PASS |
| B12 | 他不僅修好了屋頂，於是換了門。 | 標記：connective_misuse | connective_misuse、reference_ambiguity | PASS | PASS |
| B13 | 他遲到的原因是因為錯過了公車。 | 標記：connective_misuse | connective_misuse、reference_ambiguity、synonym_dup | PASS | PASS |
| B14 | 街上的車馬穿流不息。 | 標記：typos | typos | PASS | PASS |
| B15 | 大家聽到消息後感到十分婉惜。 | 標記：typos | typos | PASS | PASS |
| B16 | 他们站在城门口。 | 標記：simplified | reference_ambiguity、simplified | PASS | PASS |
| B17 | 皇後站在宮殿前。 | 標記：conversion_errors | conversion_errors | PASS | PASS |
| B18 | 她累的站不起來。 | 標記：de_particles | de_particles、reference_ambiguity | PASS | PASS |
| B19 | 哥哥遇見弟弟時，他把傘遞給了弟弟。 | 標記：reference_ambiguity | reference_ambiguity | PASS | PASS |
| B20 | 桌上擺著木箱和布袋，裡頭放著一枚戒指。 | 標記：reference_ambiguity | reference_ambiguity | PASS | PASS |

### 版本證據

| 檔案 | md5 |
|---|---|
| `common_typos.json` | `f4a12e3b0d491274359ca5a51c6ebd1c` |
| `connective_misuse.json` | `2eedbc7588dde0eee4910faa8e8beab0` |
| `loader.py` | `81b12b0ada8b83dca8e5ba254f24b69a` |
| `measure_words.json` | `d62db24236ca8ffa18b07ae750d021b4` |
| `reference_ambiguity.json` | `9262fa60b819d528cb825925afc303fe` |
| `run_selftest.py` | `102ee4c836a3467a224b8004c4f8142f` |
| `selftest_cases.json` | `d526a66689f69ddf9e8210219bc11e09` |
| `synonym_dup.json` | `b90ab605eb1c65915808276197527822` |
| `test_loader.py` | `08932bf2ba6058f5ba27dcf53296810c` |
