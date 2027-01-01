# 雕龍（Diaolong）本地語意覆核模型微調手冊（v17 M4）

本文件為完整交接手冊，供後續開發者或自動化代理人（如 Codex）在無需回溯對話紀錄的情況下，從零重現資料集建置、零洩漏檢查、免費 GPU（Colab / Kaggle）QLoRA 微調、GGUF 匯出與本機 `llama.cpp` 評測流程。

> **嚴格規範**：本文件與 Git 倉庫**絕不包含任何私人小說內文與任何 API Token／金鑰**。所有訓練資料與保留測試原文僅存於本機 `/workspace/diaolong-train*`，上傳至雲端訓練平台時必須維持 **private**。

---

## 1. 目標

雕龍的規則與帳本層（v16 + v17 M2）可穩定捕捉確定性矛盾，但對高階語意硬傷（銘文名稱錯置、秘密揭露無反應、束縛物件異地受損、物理尺度矛盾等）召回率偏低。
本階段目標是以 **免費開源 Apache-2.0 小模型（主目標 `Qwen3.5-4B`，備援 `Qwen3.5-2B`）** 搭配 QLoRA 微調，打造專用於雕龍 `--judge local` Pass 2 的本機 CPU 語意覆核器：
- 在保留集上顯著提升真實語意矛盾召回率；
- 同時維持乾淨章節低誤報（目標接近 0 FP/章），壓制過度字面解讀、合法回憶、比喻、撒謊與合理解釋造成的誤報。

---

## 2. 資料生成腳本與指令

### 2.1 預設訓練資料（推薦使用擴充現代小說版）
預設訓練資料位於 `/workspace/diaolong-train-expanded/data/`（`train.jsonl` 4,480 筆、`dev.jsonl` 350 筆、`stats.json`），已打包為不含保留集的純訓練壓縮檔：
- Colab 上傳包：`/workspace/diaolong-train/colab/diaolong_data.zip`（8.41 MB，僅含 `train.jsonl`、`dev.jsonl`、`stats.json`）。

### 2.2 基礎資料生成腳本（可重現參考）
```bash
# 位於本倉庫 scripts/build_judge_dataset.py（seed=42，7 大類別 50/50 平衡 + 硬負例）
/workspace/diaolong-venv/bin/python /workspace/diaolong-dev/scripts/build_judge_dataset.py
```
- 7 大類別（各 50% `contradiction` / 50% `consistent`）：
  1. `object_location`（物件位置／容器／持有者）
  2. `perception`（光源、距離、感官模態）
  3. `knowledge_secret`（知識來源／秘密揭露反應）
  4. `scale_physics`（尺度／物理可行性）
  5. `name_swap`（具名實體／銘文名稱錯置）
  6. `time_arith`（時辰算術／時間間隔）
  7. `body_ability`（傷勢／身體與能力限制）
- 硬負例（全數歸入 `consistent`）：合法回憶（`memory`）、角色撒謊或吹噓（`lie_bluff`）、比喻修辭（`metaphor`）、推測語氣（`hedge_guess`）、場景內合理解釋（`in_scene_explanation`）、正常跨章推進（`normal_progression`）。

### 2.3 預設資料集分布（`/workspace/diaolong-train-expanded/data/stats.json`）
- **訓練集 4,480 筆**（2,240 contradiction / 2,240 consistent，7 類各 640 筆）：
  - aimake.tw 主站現代小說（12 部作品）：**3,544 筆（79.1%）**
  - 自有非保留小說（`dushi-yinxiu`、`wangyou-tiaoji`）：**499 筆（11.1%）**
  - Project Gutenberg 公領域古典名著（《西遊記》#23962、《水滸傳》#23863、《三國志演義》#23950）：**437 筆（9.8%）**
- **開發集 350 筆**（175 / 175，7 類各 50 筆）：主站 277 筆、自有 32 筆、古典 41 筆。

---

## 3. 來源與切分規則（嚴格按整部作品切分）

1. **按整部作品切分（By Work）**：同一部作品的章節只能全部在訓練集或全部在保留集，嚴禁同書跨 split。
2. **嚴格保留測試集（Held-Out，絕不可進入訓練或開發集）**：
   - `/workspace/niyi/novels/xiuxian-wenji/chapters/`（第 1–9 章）
   - `/workspace/niyi/novels/nupin-lingzhi/snapshots/r17/`（連帶 `nupin-lingzhi` 全系列皆不進訓練，避免與 r17 重疊）
   - `/workspace/diaolong-train-expanded/heldout/`（6 部跨作者 aimake.tw 作品：`grok-bot-1214iry`、`huiwenzhen-1u8e1tr`、`shiguang-18pb2z2`、`wanle-1hhi7q3`、`xiaozhu-1h4okj1`、`yian-chen-1ax9nsw`）
   - `/workspace/diaolong-train/heldout-aimake/`（前述 6 部中的原 3 部子集）
3. **阿金盲測保留章節禁令**：**絕對不可使用阿金作品（特別是 185–189、195–199、205–209 等盲測章節）作為訓練或開發來源**。
4. **授權紀錄**：
   - Project Gutenberg 古典名著：Public Domain。
   - 自有小說：Author-owned（僅本機與私人訓練使用）。
   - aimake.tw 主站作品：已獲准用於本機私人微調，**嚴禁外流、公開或提交至 GitHub**。

---

## 4. 零洩漏檢查（Leakage Check）

每次重建或更換訓練資料後，必須以 30 字 sliding shingle 對比全部 4 個保留目錄，確認 `leakage_hits` 全為 `0` 且 `train` / `dev` 無完全相同輸入：

```bash
/workspace/diaolong-venv/bin/python - << 'EOF'
import hashlib, json, re
from pathlib import Path

DATA_DIR = Path("/workspace/diaolong-train-expanded/data")
HELDOUTS = [
    ("xiuxian-wenji", Path("/workspace/niyi/novels/xiuxian-wenji/chapters")),
    ("nupin-lingzhi-r17", Path("/workspace/niyi/novels/nupin-lingzhi/snapshots/r17")),
    ("aimake-heldout-orig", Path("/workspace/diaolong-train/heldout-aimake")),
    ("aimake-heldout-expanded", Path("/workspace/diaolong-train-expanded/heldout")),
]
shingles = {}
for name, root in HELDOUTS:
    s = set()
    if root.exists():
        for fp in sorted(root.rglob("*.md")):
            txt = re.sub(r"\s+", "", fp.read_text(encoding="utf-8", errors="ignore"))
            for i in range(0, max(0, len(txt) - 30 + 1), 15):
                s.add(txt[i : i + 30])
    shingles[name] = s

hits = {k: 0 for k in shingles}
for fn in ("train.jsonl", "dev.jsonl"):
    for line in (DATA_DIR / fn).open(encoding="utf-8"):
        comp = re.sub(r"\s+", "", json.loads(line)["messages"][1]["content"])
        for name, sh in shingles.items():
            if any(comp[i : i + 30] in sh for i in range(0, max(0, len(comp) - 30 + 1), 15)):
                hits[name] += 1
print("leakage_hits:", hits)
assert all(v == 0 for v in hits.values())
EOF
```

**實測驗證結果（2027-01-01）**：`xiuxian-wenji: 0`、`nupin-lingzhi-r17: 0`、`aimake-heldout-orig: 0`、`aimake-heldout-expanded: 0`；`train_unique=4480`、`dev_unique=350`、`train_dev_exact_overlap=0`。

---

## 5. 免費 GPU 訓練流程（Colab 優先 / Kaggle 備援）

### 5.1 Google Colab（T4 15 GB，已驗證可用，優先執行 Pilot）
1. 在瀏覽器開啟 Google Colab，選擇 **執行階段 → 變更執行階段類型 → T4 GPU**。
2. 先上傳並執行 **小規模 Pilot Notebook**：`/workspace/diaolong-train/colab/pilot.ipynb`（倉庫備份於 `training/colab/pilot.ipynb`）。
3. 將 `/workspace/diaolong-train/colab/diaolong_data.zip` 上傳至 `/content/diaolong_data.zip`（Notebook 內亦有自動上傳視窗）。
4. 依序執行所有儲存格（約 **30–45 分鐘**）：
   - 先跑 Zero-Shot Base 在 350 筆 Dev 上的逐類分數；
   - 抽取 **602 筆平衡 Pilot 樣本**（7 類 × 2 標籤 × 43 筆，seed=42）跑 2 epochs QLoRA；
   - 印出 **Base vs Pilot 逐類 Acc/P/R/FP 對照表**與 **GO / STOP 決策閘**（依 #646 建議：若 ΔF1 < +0.05 或誤報惡化即停止，不盲目放大資料）；
   - 若為 **GO**，自動匯出 `diaolong-judge-pilot-qwen3.5-4b-q4_k_m.gguf`，並可透過 `files.download` 下載或同步存至 Google Drive 專屬資料夾 **`MyDrive/妮依/diaolong/`**（嚴禁觸碰 Drive 內其他 AI 的資料夾）。
5. Pilot 回本機通過 Unseen Held-Out 驗證後，才改跑完整版 `/workspace/diaolong-train/colab/full.ipynb`（4,480 筆，2 epochs，約 **2.5–3.5 小時**）。

### 5.2 Kaggle GPU（T4 / P100 16 GB，備援）
- Kaggle CLI 路徑：`/workspace/kaggle-venv/bin/kaggle`
- 憑證位置：`~/.kaggle/access_token`（**切勿印出或提交其內容**）。
- **目前狀態注意**：新註冊帳號在 Kaggle 上可能暫時被限制無法執行 GPU Notebook（account too new），待帳號解鎖後再使用以下指令：

```bash
# 1. 將 dataset-metadata.json 與 kernel-metadata.json 中的 <KAGGLE_USERNAME> 替換為實際帳號（維持 private）
# 2. 上傳私密資料集（使用擴充版資料）
cp /workspace/diaolong-train/kaggle/dataset-metadata.json /workspace/diaolong-train-expanded/data/
/workspace/kaggle-venv/bin/kaggle datasets create -p /workspace/diaolong-train-expanded/data --dir-mode zip

# 3. 推送並執行 GPU Kernel
/workspace/kaggle-venv/bin/kaggle kernels push -p /workspace/diaolong-train/kaggle
/workspace/kaggle-venv/bin/kaggle kernels status <KAGGLE_USERNAME>/diaolong-judge-qwen35-4b-qlora

# 4. 下載輸出的 GGUF Q4_K_M
mkdir -p /workspace/models/finetuned
/workspace/kaggle-venv/bin/kaggle kernels output <KAGGLE_USERNAME>/diaolong-judge-qwen35-4b-qlora -p /workspace/models/finetuned
```

---

## 6. 基座模型選擇與零樣本比較（為什麼選 Qwen3.5-4B）

在 8 核 CPU（Sapphire Rapids，15 GB RAM，無 GPU）搭配 `llama.cpp b13880`（原生支援 `qwen35` hybrid Gated DeltaNet，無需升級）之實測：

| 模型（Apache-2.0, Q4_K_M） | 檔案大小 | CPU Prefill (`pp512`) | CPU Decode (`tg128`) | `xiuxian-wenji` 9 章耗時 | `xiuxian-wenji` 乾淨 9 章誤報 | `xiuxian-wenji` 植入 Recall |
|---|---:|---:|---:|---:|---:|---:|
| `Qwen3-4B-Q4_K_M` | 2.32 GiB | 210.34 tok/s | 13.21 tok/s | 690.71s | 7 | 25.0% (1/4) |
| `Qwen3.5-4B-Q4_K_M` | 2.54 GiB | 160.37 tok/s | 7.05 tok/s | 758.13s | **0** | 0.0% (0/4) |

**選用理由**：
- `Qwen3.5-4B` 在 9 章乾淨小說上達成 **0 誤報**（大幅優於 `Qwen3-4B` 的 7 筆誤報），且 Pass 1 在全部 4 類語意正例都已成功撈出逐字候選（3/1/3/1 筆），只是零樣本 Pass 2 過於保守而全部刷掉；這正是 QLoRA 微調 Pass 2 最能發揮效果的理想起點。
- 若本機 CPU 速度吃緊，可在 Notebook 將 `DIAOLONG_BASE_MODEL` 改為 `unsloth/Qwen3.5-2B` 作為提速備援。

---

## 7. 超參數與 GPU 時間預估（T4 15–16 GB）

- 量化與框架：Unsloth 4-bit NF4 QLoRA（自動回退 `peft + bitsandbytes + trl`）
- LoRA 設定：`r=16`, `lora_alpha=32`, `lora_dropout=0.0`
- Target modules（涵蓋 Attention 與 Gated DeltaNet）：`q_proj, k_proj, v_proj, o_proj, gate_proj, up_proj, down_proj, in_proj_qkvz, in_proj_ba, out_proj`
- 序列長度：`max_seq_length=2048`；優化器：`paged_adamw_8bit`；`lr=2e-4`（cosine, warmup 5%）；`fp16=True`
- **預估時間（T4）**：
  - **Pilot（602 筆，2 epochs，batch=2×4=8，~150 steps + 兩次 350 筆 Dev 評測）**：**約 30–45 分鐘**
  - **Full（4,480 筆，2 epochs，batch=2×8=16，~560 steps）**：**約 2.5–3.5 小時**（`Qwen3.5-2B` 約 1.3–1.8 小時）

---

## 8. GGUF 匯出與本機 `llama.cpp` 執行

Notebook 訓練完成後會透過 `model.save_pretrained_gguf(..., quantization_method="q4_k_m")` 產出合併後單檔 GGUF（放至 `/workspace/models/finetuned/`）。本機直接以 `--judge local` 呼叫：

```bash
# 檔名含 diaolong 或 judge 時，--judge-format auto 會自動切換為微調訓練一致的 Prompt 格式
diaolong novel /path/to/chapters \
  --judge local \
  --local-model /workspace/models/finetuned/diaolong-judge-pilot-qwen3.5-4b-q4_k_m.gguf \
  --judge-format auto \
  --out-dir /tmp/diaolong-out
```

---

## 9. 評測指令與事前固定評估表

### 9.1 Base vs Fine-Tuned 對照指令
```bash
/workspace/diaolong-venv/bin/python /workspace/diaolong-dev/scripts/eval_judge_compare.py \
  --base-model /workspace/models/Qwen3.5-4B-Q4_K_M.gguf \
  --finetuned-model /workspace/models/finetuned/diaolong-judge-pilot-qwen3.5-4b-q4_k_m.gguf \
  --out /workspace/diaolong-train/eval_pilot_vs_base.json
```
此腳本會分開輸出 3 組完全未見過之 Held-Out 結果（`xiuxian-wenji`、`nupin-lingzhi/r17` 乾淨基線、`diaolong-train-expanded/heldout` 6 部跨作者作品），並附帶每章誤報中位數（`median_clean_fp_per_ch`）與最大值（`max_clean_fp_per_ch`）。

### 9.2 事前固定結果紀錄表（Dev / Unseen / Clean FP 分開回報）

| 模型版本 | Dev 350 (Acc / P / R / FP) | Unseen `xiuxian-wenji` (Exact R / P) | Unseen `aimake` 6 部 (Exact R / Clean FP) | Clean 9 章誤報（`xiuxian` / `r17`） | 9 章 CPU 耗時 |
|---|---|---|---|---|---|
| `Qwen3-4B` Base (zero-shot) | — | 25.0% (1/4) / 11.1% | TBD | 7 / TBD | 690.71s |
| `Qwen3.5-4B` Base (zero-shot) | TBD (Pilot Cell 4) | 0.0% (0/4) / 0.0% | TBD | **0** / TBD | 758.13s |
| `Qwen3.5-4B` Pilot (602 筆) | **TBD** | **TBD** | **TBD** | **TBD** | **TBD** |
| `Qwen3.5-4B` Full (4,480 筆) | **TBD** | **TBD** | **TBD** | **TBD** | **TBD** |

---

## 10. 已知弱點與實作陷阱

1. **合成錯誤過於模板化**：目前 4,480 筆資料改善了上下文多樣性（79% 主站現代小說），但矛盾與硬負例仍由程式模板生成，真實編輯抓出的隱性文學硬傷（如 G1–G6）樣本仍極少；因此 **Dev 分數上升不代表 Unseen 真實錯誤一定改善**，必須以本機 Held-Out 驗證為準。
2. **Pass 1 漏撈上限**：微調的是 Pass 2 覆核器；若 Pass 1 未能把可疑句子撈進候選清單，Pass 2 再強也無法召回。後續可依討論區 #646 建議，讓小模型主動尋找反證並區分「遮蔽／附著位置／秘密揭露」帳本，資訊不足時輸出「不判」。
3. **Colab 15 GB 記憶體與斷線**：切勿把 `per_device_train_batch_size` 調大於 2 或關閉 `use_gradient_checkpointing='unsloth'`，否則 T4 容易 OOM；匯出 ~2.5 GB GGUF 時優先使用 Google Drive 同步（`MyDrive/妮依/diaolong/`），避免瀏覽器直下中斷。
4. **`llama-server` CPU 參數**：本機執行 `llama-server` 時務必維持 `-np 1 -c 4096 --reasoning-budget 0` 與 `chat_template_kwargs: {"enable_thinking": false}`，否則多 slot 或思考鏈會大幅拖慢 CPU 速度與吃光 15 GB RAM。

---

## 11. 外部審查建議與採納（6.3 Astra，2027-01-01 第一輪實測）

外部審查文件（`/workspace/diaolong-notes/astra/advice.md`）與診斷包（`shortcut.py`、42 題三聯對照 `probe.py`）已完成第一輪實測，所有執行紀錄存於 `/workspace/diaolong-v17/astra-round1/`。

### 11.1 捷徑檢測（`shortcut.py`）與資料生成器修正
- **原擴充二分類資料（`/workspace/diaolong-train-expanded/data/{train,dev}.jsonl`）**：
  - `majority`：**50.0%**
  - **`candidate`-only**：**100.0%（350/350）** — 嚴重模板捷徑（模型不看前文即可靠候選句措辭 100% 猜中標籤！）
  - `summary`-only：**61.71%**
  - `book_id` 交集：**16/16**（原本按視窗切分而非按書切分）
- **修正方案（已寫入 `scripts/build_judge_dataset.py`）**：
  - 改採**對稱 C/S/U 三聯反事實生成**（同一組 C/S/U 共用**完全相同的候選句**，僅替換上下文中的前文前提）＋**嚴格按書切分**（`book_id` 交集 = 0、`family_id` 交集 = 0）。
  - 複測 `shortcut.py` 結果（`/workspace/diaolong-v17/astra-round1/shortcut_debiased_csu.txt`）：`majority` **33.33%**、**`candidate`-only 降至 33.33%（完全消除候選句捷徑！）**、`book_id` 交集 **0**。
  - *(注：`summary`-only 仍為 100%，印證 Astra §3.2 提醒——訓練與推論不應直接送入人工前提摘要，應改以實際檢索原文輸入。)*

### 11.2 42 題 C/S/U 三聯對照探針（`probe.py`，`--reasoning off`）

| 模型 | 總答對 (/42) | `C_and_S_both` (/14) | `C_S_U_all` (/14) | `S_to_C` (/14) | `U_to_C` (/14) | `invalid` | 42 題總耗時 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `Qwen3.5-4B-Q4_K_M` | **21** | **6** | **1** | **0** | **3** | 0 | 42.5s |
| `Qwen3-4B-Q4_K_M` | **21** | **6** | **1** | **0** | 4 | 0 | 36.0s |
| `mDeBERTa-v3-base-mnli-xnli` | 19 | 3 | 0 | 3 | 6 | 0 | 5.8s |
| `Erlangshen-Roberta-110M-NLI` | 19 | 3 | 0 | 6 | 10 | 0 | **1.9s** |
| `Qwen3.5-2B-Q8_0`（`pp512` 231.3 / `tg128` 12.2 tok/s） | 18 | 0 | 0 | 12 | 9 | 0 | 16.6s |

### 11.3 失敗歸因重播（Replay A 人工充分證據 vs Replay B 實際檢索，`Qwen3.5-4B` C/S/U，共 17 題）

| 題組（`/workspace/diaolong-v17/astra-round1/replays_ab.jsonl`） | 題數 | Replay A 通過 | Replay B 通過 | 第一個失敗點分布 |
|---|---:|---:|---:|---|
| 靈獸醫館 `r16` 真實編輯錯（G1–G6） | 6 | **0/6** | 2/6 | `A_judge_error`: 6（且 B 檢索 6/6 未命中關鍵前文） |
| `xiuxian-wenji` 語意植入錯（4 類） | 4 | **2/4** | 3/4 | `PASS_AB`: 1（`name_swap`）、`A_judge_error`: 2、`B_evidence_noise`: 1 |
| `xiuxian-wenji` 舊誤報（Qwen3-4B 7 筆） | 7 | **6/7** | 5/7 | `PASS_AB`: 5、`A_judge_error`: 1（FP3）、`B_retrieval_miss`: 1（FP1） |

**核心診斷**：
1. 在真實編輯錯（G1–G6）上，**Replay A（判官）與 Replay B（檢索）雙雙失敗**（A 僅 0/6，且字元重疊檢索 6/6 漏掉最短充分原文）。
2. 在顯性語意植入與舊誤報上，單純把 Prompt 換成 **C/S/U 三分類**就讓 Replay A 立即從 0/4 升至 **2/4**、同時消滅 **6/7 舊誤報**；其餘失誤來自判官（A）與檢索雜訊（B）。

### 11.4 審查項目採納／暫緩清單
- **已採納**：
  1. 執行 `shortcut.py` 並修正資料生成器（對稱 C/S/U 三聯反事實 + 按書切分，消除 100% 候選句捷徑）。
  2. 完成 5 模型（含 `Qwen3.5-2B-Q8_0`、`Erlangshen-110M`、`mDeBERTa-v3`）42 題 `probe.py` 實測。
  3. 完成 17 題 Replay A/B 失敗歸因紀錄。
  4. 更新 Colab `pilot.ipynb` 與 `full.ipynb` 為 Astra §5 規格：**`Qwen3.5-2B` 優先、16-bit LoRA (`load_in_4bit=False`)、`r=16/alpha=16`、`lr=1e-4`、1 epoch、列印 Gated DeltaNet 命中層、30-step 起跑檢查、僅回答區間 loss (`train_on_responses_only`)、C/S/U 格式、同高精度底模匯出 Q8_0 與 Q4_K_M**。
- **暫緩（下一輪執行）**：
  1. **Replay C（含自動摘要）與 Replay D（全書端到端去重）**：待先建立 `bge-small-zh-v1.5` 獨立檢索＋狀態變更查詢後一併跑完對照。
  2. **以每 100 章誤報預算（5 / 10 / 20）定門檻**：需累積更多乾淨章節與自然候選後標定。
  3. **Colab 正式開跑微調**：須先將既有擴充資料以對稱 C/S/U 方式重產並移除 oracle 摘要欄位，再啟動 16-bit LoRA。

### 11.5 Astra §7 實驗對照表（已填入第一輪實測）

| 版本 | 候選命中 n/N | 完整證據@5 n/N | 人工證據判對 (Replay A) | 已知真錯命中 (Replay D) | 誤報/100章 | 複查/100章 | 秒/章 P50、P95 |
|---|---|---|---|---|---|---|---|
| 現行系統（`Qwen3-4B` 二分類） | 待補 | 4/10 (r16 0/6, xiu 4/4) | — | 1/10（r16 0/6, xiu 1/4） | 77.8（xiu 7/9章） | — | ~76.7s（9章 690.7s） |
| 現行系統（`Qwen3.5-4B` 二分類） | 待補 | 4/10 (r16 0/6, xiu 4/4) | — | 0/10（r16 0/6, xiu 0/4） | **0.0**（xiu 0/9章） | — | ~84.2s（9章 758.1s） |
| `Qwen3.5-4B` C/S/U 三分類（Replay A/B） | — | 4/10（evB: r16 0/6, xiu 4/4） | **2/10 真錯、6/7 舊誤報** | 待測 | 待測 | 待測 | ~1.0s/pair（probe 42題 42.5s） |
| 加獨立檢索（`bge-small-zh`）及狀態變更查詢 | 待測 | 待測 | 待測 | 待測 | 待測 | 待測 | 待測 |
| 再加中文 NLI（`Erlangshen-110M`）分流 | 待測 | 待測 | 3/14 組（probe 42題 1.9s） | 待測 | 待測 | 待測 | ~0.045s/pair |
| 再加微調小模型（`Qwen3.5-2B` 16-bit LoRA）複判 | 待測 | 待測 | 待測 | 待測 | 待測 | 待測 | ~0.39s/pair（2B Q8_0） |

---

## 12. 6.3 Astra 第二輪實測（多路線檢索、去捷徑 C/S/U 資料集與 Erlangshen-110M CPU 微調）

所有執行紀錄與輸出檔存於 `/workspace/diaolong-v17/astra-round2/`。

### 12.1 去捷徑對稱 C/S/U 資料集（無人工摘要、部署同源檢索、嚴格按書切分）
- 路徑：`/workspace/diaolong-train-csu/data/{train_csu.jsonl, dev_csu.jsonl, stats.json}`
- 新 Colab 壓縮包（純訓練資料，不含保留原文）：**`/workspace/diaolong-train/colab/diaolong_data_csu_debiased.zip`**（**0.89 MB**）
- 規模與切分：**3,150 train**（1,050 C / 1,050 S / 1,050 U，77.4% 主站現代小說，14 本書）+ **378 dev**（126 / 126 / 126，3 本未見書）；**`book_id` 交集 = 0**、**`family_id` 交集 = 0**、全部 4 組保留集 30 字 shingle 零洩漏 **0 / 0 / 0 / 0**。
- `shortcut.py` 實測（`/workspace/diaolong-v17/astra-round2/shortcut_csu_v2.txt`）：
  - `majority`：**0.3333**
  - **`candidate`-only**：**0.3333**（候選句捷徑 100% 消除！）
  - `evidence`-only（對應 `summary` 欄）：**1.0000**（誠實紀錄：雖已移除人工摘要並改採部署同源檢索原文，但因 7 類合成前提模板本身用字仍具區辨性，字元 n-gram 仍可辨識前提模板；因此微調成效**絕不可只看 Dev 分數**，必須以完全未見的 Astra 42 題 `probe.py` 與真實小說 Replays A/B 為準）。

### 12.2 三路線獨立檢索實測（`diaolong_pkg/evidence_retriever.py`）
在 10 題已知真錯（靈獸醫館 `r16` G1–G6 共 6 題 + `xiuxian-wenji` 語意植入 4 題）與 7 題舊誤報上之實測（`/workspace/diaolong-v17/astra-round2/retrieval_and_replay_b.json`）：

| 檢索路線 | 完整證據 @3 | 完整證據 @5（r16 / xiu） | 完整證據 @10 | 檢索耗時 (17題) | Replay B 命中 (`Qwen3.5-4B`) | Replay B 舊誤報 | LLM 耗時 |
|---|---:|---|---:|---:|---|---:|---:|
| `bm25`（字元 2-gram） | 6/10 | 7/10（3/6, 4/4） | 8/10 | **0.067s** | 3/10（r16 0/6, xiu 3/4） | **1/7** | 47.4s |
| `state_change`（狀態變更事件） | 5/10 | 6/10（2/6, 4/4） | 7/10 | **0.041s** | 3/10（r16 1/6, xiu 2/4） | **1/7** | 59.9s |
| `bge`（`BAAI/bge-small-zh-v1.5`） | 5/10 | 7/10（**4/6**, 3/4） | 7/10 | 22.075s | 2/10（r16 1/6, xiu 1/4） | **1/7** | 59.1s |
| **`hybrid`（RRF 三路線融合）** | **8/10** | **8/10（4/6, 4/4）** | **8/10** | +0.001s | 3/10（r16 1/6, xiu 2/4） | 2/7 | 59.7s |

**關鍵結論**：三路線 RRF 融合將完整證據 @3 從第一輪的 4/10 一舉推升至 **8/10（r16 真實錯 4/6、xiuxian 4/4）**，檢索瓶頸已大幅緩解，目前主要瓶頸集中在**判官層**。

### 12.3 本機免費 CPU 微調 `Erlangshen-Roberta-110M-NLI`（3 類 C/S/U）
- 訓練設定：平衡抽樣 630 筆去捷徑 C/S/U 資料（7 類 × 3 標籤 × 30 筆）、`lr=2e-5`、有效 batch 16、`max_len=256`、2 epochs，**8 核 CPU 耗時 364.2s（6.1 分鐘）**，權重存於本機 `/workspace/models/erlangshen-110m-diaolong-csu/`。
- 實測對照（`/workspace/diaolong-v17/astra-round2/erlangshen_cpu_ft.json`）：

| 模型 | Astra 42 題 `probe.py`（對 / `C&S` / `CSU` / `S→C` / `U→C` / 耗時） | Dev 378 準確率（`S→C` / `U→C`） | Replay A（r16 / xiu / 舊FP） | Replay B（r16 / xiu / 舊FP） |
|---|---|---|---|---|
| `Erlangshen-110M` Base | 19/42 | 3/14 | 0/14 | 6 | 10 | 2.73s | 48.15%（51 / 65） | 0/6 | 3/4 | 1/7 | 1/6 | 2/4 | 1/7 |
| **`Erlangshen-110M` CPU FT (C/S/U)** | **21/42 | 5/14 | 2/14 | 5 | 8 | 1.21s** | **98.68%（0 / 4）** | **0/6 | 2/4 | 0/7** | 0/6 | 2/4 | 1/7 |

**核心發現**：
1. 僅用 6 分鐘 CPU 微調的 110M 模型，在**完全未見的 Astra 42 題 `probe.py`** 上將 `C_S_U_all` 從 `0/14` 提升至 **`2/14`（超越未微調 `Qwen3.5-4B` 與 `Qwen3-4B` 的 `1/14`！）**，總分達 `21/42` 且速度比 4B 快 **35 倍（1.21s vs 42.5s）**，Replay A 舊誤報降至 **`0/7`**。
2. 但真實編輯錯 `r16` G1–G6 仍為 `0/6`，證實**單靠合成模板資料無法教會細膩文學多跳推理**。

### 12.4 更新後 Astra §7 實驗對照表

| 版本 | 候選命中 n/N | 完整證據@5 n/N | 人工證據判對 (Replay A) | 已知真錯命中 (Replay B/D) | 誤報/100章 | 複查/100章 | 秒/章或單筆耗時 |
|---|---|---|---|---|---|---|---|
| 現行系統（`Qwen3-4B` 二分類） | 待補 | 4/10 (r16 0/6, xiu 4/4) | — | D: 1/10 (r16 0/6, xiu 1/4) | 77.8（xiu 7/9章） | — | ~76.7s/章 |
| 現行系統（`Qwen3.5-4B` 二分類） | 待補 | 4/10 (r16 0/6, xiu 4/4) | — | D: 0/10 (r16 0/6, xiu 0/4) | **0.0**（xiu 0/9章） | — | ~84.2s/章 |
| 加獨立檢索（`bm25+state_change+bge` RRF）＋`Qwen3.5-4B` C/S/U | — | **8/10（r16 4/6, xiu 4/4）** | 2/10 真錯、6/7 舊誤報 | B: 3/10（r16 1/6, xiu 2/4） | 舊FP 2/7（bm25 1/7） | 待測 | 檢索 0.1s (bm25+sc) / 22s (bge) + ~3.5s/題 |
| 加 CPU 微調 `Erlangshen-110M` C/S/U 分流 | — | **8/10（hybrid）** | 2/10 真錯、**7/7 舊誤報過關 (0/7 FP)**；probe **2/14 CSU** | B: 2/10（xiu 2/4）、舊FP 1/7 | 待全書測 | 待測 | **~0.029s/題**（probe 42題 1.21s） |
| 再加 `Qwen3.5-2B` 16-bit LoRA Pilot（Colab 待跑） | 待測 | 8/10（hybrid） | 待測（目標 probe CSU > 2/14） | 待測 | 待測 | 待測 | ~0.39s/題（2B Q8_0） |

---

## 13. Colab Qwen3.5-2B 16-bit LoRA 試訓紀錄與踩過的坑（2027-01-01）

### 13.1 目前的 Colab 上傳包
- `/workspace/diaolong-train/colab/diaolong_data.zip`：內含 `train_csu.jsonl`（3,150 筆）、`dev_csu.jsonl`（378 筆）、`stats.json`、`probe_cases.jsonl`（42 題）、`probe_gold.jsonl`（42 題答案）。
- 探針兩檔是 6.3 Astra 診斷包的公開合成題（`cases.jsonl`、`gold.jsonl` 改名），只用於診斷，**不進訓練**。
- 壓縮包不含任何保留測試集（held-out）小說原文；`stats.json` 的 `leakage_hits` 四組皆為 0。
- 重建方式：解開 `diaolong_data_csu_debiased.zip`，加入改名後的探針兩檔，再以 Python `zipfile` 打包（本機沒有 `zip` 指令）。

### 13.2 Notebook 流程（`training/colab/pilot.ipynb`、`training/colab/full.ipynb`）
1. 安裝 Unsloth 與相依套件（版本條件加引號），並嘗試安裝 `causal-conv1d`（失敗不中止）。
2. 載入並解開 `/content/diaolong_data.zip`；Pilot 依類別與標籤平衡抽取約 600 筆，Full 使用全部 3,150 筆。
3. 以 16-bit 載入 `unsloth/Qwen3.5-2B`，並取出多模態 Processor 內的文字 tokenizer。
4. **訓練前**：定義 Astra 42 題探針的輸入組合與計分（與 `probe.py` 相同），用原版模型跑探針與 Dev 逐類分數。這一步在 LoRA 與 30-step 起跑檢查之前。
5. 套用 LoRA、30-step 起跑檢查、正式訓練 1 epoch；`SFTConfig` 設 `packing=False`，並列印實際的 `packing` 與 `gradient_accumulation_steps`。
6. **訓練後**：用完全相同的提示與格式再跑探針與 Dev 逐類分數。
7. 匯出 GGUF（Pilot 只匯出 Q4_K_M；Full 匯出 Q8_0 與 Q4_K_M），寫出 `/content/diaolong_results.json` 並完整印出，接著依序呼叫 `google.colab.files.download` 下載結果 JSON、Q4_K_M GGUF，每次印出 `DOWNLOAD STARTED <path>`。Drive 同步預設關閉（`SAVE_TO_DRIVE = False`），失敗也不影響下載。

探針計分欄位與 `probe.py score` 相同：`correct`/42、`C_and_S_both_correct`/14、`C_S_U_all_correct`/14、`S_to_C`、`U_to_C`、`invalid_or_missing`、混淆矩陣。參考點：CPU 微調 `Erlangshen-110M` 為 21/42、CSU 全對 2/14；零樣本 `Qwen3.5-2B` Q8 為 18/42、CSU 全對 0/14。Dev 分數因 evidence-only 捷徑仍在而偏高，不能當作能力指標。

### 13.3 踩過的坑
1. **GGUF 匯出路徑**：`save_pretrained_gguf(sub, ...)` 並不會寫到 `<sub>` 底下的子目錄。Unsloth 的 GGUF 目錄是 `save_directory` 的**同層**目錄（`unsloth/save.py` 的 `_gguf_output_directory` 回傳 `f"{save_directory}_gguf"`），所以 `sub=/content/gguf_export/q4_k_m` 時，檔案落在 `/content/gguf_export/q4_k_m_gguf/*.gguf`。`c4d2557` 雖然改成遞迴 glob，但仍只搜尋 `sub`（`/content/gguf_export/q4_k_m/`）底下，因此這一輪 `exported_gguf` 仍是空陣列，自動下載沒有觸發；GGUF 是事後從 Colab 檔案面板手動下載的。修正見 §14.4。
2. **閒置斷線遺失檔案**：上一輪訓練成功、GGUF 也寫出了，但 Colab 閒置太久自動斷線，`/content` 全部清空，模型與成績一起消失。現在最後一格會自動下載結果 JSON 與 Q4_K_M；執行期間仍須保持分頁開啟，看到下載詢問要允許。
3. **packing 改變梯度累積**：Unsloth 預設開啟 packing，上一輪把 `gradient_accumulation_steps` 從 16 改成 5。現在明確設定 `packing=False`，並在建立 trainer 後印出實際值，開跑前要確認是 16。
4. **多模態 Processor 與文字 tokenizer**：Qwen3.5 是可看圖的多模態模型，`FastLanguageModel.from_pretrained` 回傳的是 Processor，直接拿來算 token 長度會出錯。修正見 commit `427662b`：改用 `processor.tokenizer`，必要時補上 `chat_template`。
5. **fp16 轉 fp32**：T4 沒有原生 BF16，Unsloth 為了 Qwen3.5 的數值穩定可能改用 fp32 運算，速度因此變慢。載入時維持 `dtype=None`，不要強迫全程純 FP16；以起跑檢查印出的每步秒數判斷速度。
6. **缺少 `causal_conv1d`**：沒有這個加速核心時，Qwen3.5 的 Gated DeltaNet 會退回較慢的 PyTorch 實作，訓練仍能跑但明顯變慢。安裝格曾加回 `pip install causal-conv1d --no-build-isolation`，但 Colab 上會從原始碼編譯，卡住超過 20 分鐘；`9e4fba1` 已把這行註解掉（跳過安裝）。本輪試訓就是在沒有 `causal-conv1d` 的情況下完成的，速度可以接受。
7. **安裝版本條件沒加引號**：`6a6bb4a` 重寫 Notebook 時，把 `b2d85eb` 加上的引號、`trl`/`torchao` 版本限制與 `causal-conv1d` 安裝都拿掉了，未加引號的 `>=` 會被 shell 當成輸出導向。本次已全部加回。
8. **LoRA 目標層名稱**：上一輪（舊資料）曾有兩組目標層名稱對不上而沒被訓練到。開跑前要看印出的 `Matched LoRA target_modules`，確認涵蓋預期的層。
9. **Drive 掛載失敗**：`drive.mount` 需要互動授權，在無人操作時會失敗；因此改為預設關閉的選項，結果以瀏覽器下載為準。

---

## 14. Colab Qwen3.5-2B 16-bit LoRA 試訓結果與本機 CPU 複測（2027-01-01）

### 14.1 訓練設定與 Colab 端結果
- 模型：`unsloth/Qwen3.5-2B`，16-bit LoRA（`load_in_4bit=False`），Pilot 平衡抽樣 588 筆去捷徑 C/S/U 資料，1 epoch，共 37 步，`packing=False`，`gradient_accumulation_steps=16`，`max_seq_len=1024`。
- 起跑檢查 loss 0.1225；正式訓練 `train_loss` **0.0206**。
- Dev 378 筆準確率：訓練前 **0.4524** → 訓練後 **0.9974**。Dev 仍有 evidence-only 捷徑（§12.1），這個分數只代表模型學會了合成模板，**不能當作能力指標**。
- Astra 42 題探針（Colab T4，訓練用的同一套提示）：

| Colab 探針 | 答對 (/42) | `C&S` 皆對 (/14) | `CSU` 全對 (/14) | `S→C` | `U→C` | 無效 |
|---|---:|---:|---:|---:|---:|---:|
| 訓練前（原版 Qwen3.5-2B） | 18 | 0 | 0 | 13 | 9 | 0 |
| 訓練後（Pilot LoRA） | **27** | **7** | **5** | **2** | **3** | 0 |

- 結果 JSON 的 `exported_gguf` 為空陣列（匯出路徑問題，見 §14.4）。GGUF 由 Colab 檔案面板手動下載，原始檔名 `Qwen3.5-2B.Q4_K_M.gguf`（1,322,981,952 bytes）。
- 匯出時視覺投影層（vision projector / mmproj）轉換失敗；本任務只用文字，不影響使用。
- 本機存放位置（不進 Git）：
  - `/workspace/models/finetuned/qwen35-2b-diaolong-csu-Q4_K_M.gguf`
  - `/workspace/models/finetuned/qwen35-2b-diaolong-csu-results.json`

### 14.2 本機 CPU 複測（llama.cpp b13880，Q4_K_M）
提示格式：訓練資料的 system 訊息與 Astra 探針 `GUIDE` 完全相同，使用者訊息為「原文 N　…／候選句　…」，回答一個字母 C、S 或 U。因此本機複測直接用 `probe.py` 與 Replay A 的 C/S/U 提示。

> **注意**：目前 `diaolong --judge local --judge-format finetuned` 用的是舊版二分類格式（`FINETUNED_JUDGE_SYSTEM` ＋【上下文視窗】【事實表摘要】【待覆核片段】，輸出 JSON `contradiction`/`consistent`），而且模型檔名含 `diaolong` 時 `--judge-format auto` 也會選到這個格式。這與本輪 C/S/U 訓練格式**不一致**，接入雕龍主流程前必須先把 Pass 2 改成 C/S/U 提示。

| 模型 | 42 題答對 | `C&S` (/14) | `CSU` 全對 (/14) | `S→C` | `U→C` | 42 題耗時 |
|---|---:|---:|---:|---:|---:|---:|
| `Qwen3.5-2B` Q8_0 零樣本 | 18 | 0 | 0 | 12 | 9 | 17.5s |
| `Erlangshen-110M` CPU 微調 | 21 | 5 | 2 | 5 | 8 | 1.2s |
| **`Qwen3.5-2B` C/S/U LoRA Q4_K_M（本輪）** | **27** | **8** | **5** | **3** | **4** | **18.2s** |

- 本機 Q4_K_M 與 Colab 的總分相同（27/42、CSU 全對 5/14），但 42 題中有 4 題答案不同（量化與推論環境差異），`C&S` 為 8 對 7、`S→C` 3 對 2、`U→C` 4 對 3。
- 速度：微調後 2B Q4_K_M 每題約 0.43s，與零樣本 2B 相當，約為 `Erlangshen-110M` 的 15 倍時間。

Replay A（人工給足證據）與 r16 真實編輯錯。Replay A 的題目有兩種建法，分開列出：
- 「第一輪建法」：`astra-round1/run_replays_ab.py`，r16 每題最多給 2 段前文，並帶 `[Ch.x P.y]` 位置標記。
- 「第二輪建法」：`astra-round2/train_erlangshen_cpu.py`，r16 每題只給 1 段前文，不帶位置標記；`Erlangshen-110M` 的基準數字來自這個建法。
- 兩種建法的 xiuxian 植入錯與 7 筆舊誤報內容相同。

| 模型 | Replay A r16 G1–G6 抓到 | Replay A xiuxian 植入錯抓到 | Replay A 舊誤報被判 C |
|---|---|---|---|
| `Erlangshen-110M` CPU 微調（第二輪建法） | 0/6 | 2/4 | 0/7 |
| `Qwen3.5-2B` Q8_0 零樣本，第一輪建法 | 2/6（其中 G4 候選句為空，見下） | 3/4 | 4/7 |
| `Qwen3.5-2B` Q8_0 零樣本，第二輪建法 | 3/6 | 3/4 | 4/7 |
| **本輪 LoRA，第一輪建法** | **1/6（G5）** | **2/4** | **0/7** |
| **本輪 LoRA，第二輪建法** | **2/6（G3、G5）** | **2/4** | **0/7** |

- 17 題 Replay A 耗時：本輪 LoRA 第一輪建法 10.5s、第二輪建法 9.4s；零樣本 2B 分別為 10.1s、9.1s。
- **G4 題目本身有缺陷**：目前 `nupin-lingzhi/snapshots/r16` 第 7 章找不到關鍵詞「門縫」（第一輪紀錄的位置就是 `Ch.7 P.?`），所以 G4 的候選句是空字串。零樣本 2B 在第一輪建法把這個空題判成 C，不能算抓到。G4 在任何模型上的結果都不宜解讀。
- 解讀：微調讓 42 題探針明顯進步（18 → 27，CSU 全對 0 → 5），也把零樣本 2B 的舊誤報 4/7 降到 0/7；但在 xiuxian 植入錯上從 3/4 退到 2/4，r16 真實錯也沒有比零樣本 2B 更好（第二輪建法 2/6 對 3/6）。它確實第一次在 r16 上判出 C（G5；第二輪建法另有 G3），但零樣本 2B 同樣判出 G5，所以還不能說微調讓模型學會了真實文學錯誤。

### 14.3 視覺投影層警告
GGUF 匯出時 vision projector 轉換失敗，下載回來的是純文字模型（299 個張量，無 mmproj）。雕龍只做文字判斷，直接使用即可；若日後要處理漫畫或動畫畫面，需另外處理 mmproj。

### 14.4 匯出修正
- `training/colab/pilot.ipynb` 與 `training/colab/full.ipynb`（同步到 `/workspace/diaolong-train/colab/`）：匯出後改從 `/content/gguf_export` 整棵遞迴尋找 `*.gguf`，排除 F16 與 mmproj，再依量化名稱（`q4_k_m`、`q8_0`）挑選；檔名不含量化名稱時，改取位於 `<量化名>_gguf` 目錄的檔案。
- 下載步驟若發現 `exported` 為空，會直接在 `/content/gguf_export` 底下遞迴找 Q4_K_M，找到就把路徑寫回 `exported_gguf`、重寫並重新下載結果 JSON，再下載 GGUF。
- 已用模擬目錄（`q4_k_m_gguf/`、`q8_0_gguf/` 與 F16、mmproj 檔）驗證：Pilot 正確挑出 Q4_K_M；Full 分別挑出 Q8_0 與 Q4_K_M，不會互相拿錯。

### 14.5 下一步建議
1. 先不要直接跑 Full（3,150 筆合成資料）。Dev 0.9974 與 evidence-only 捷徑顯示，合成資料主要教會模型辨認模板；真實錯誤上沒有優於零樣本。
2. 優先整理自然錯誤資料：從歷次編輯意見與修改前後版本抽出真實矛盾，並用「正常續寫後抽查」或跨版本拼接產生較自然的錯誤，再做小規模試訓。
3. 修正 G4 題目（補回候選句或改用可定位的關鍵詞），並把 r16 逐題結果固定下來，避免空題影響 0/6 或 n/6 的判讀。
4. 把雕龍 `--judge local` 的 Pass 2 提示改成 C/S/U 格式後，再做全書端到端評估。

## 15. G4 題目修正、Pass 2 改用 C/S/U 格式、自然錯誤資料與捷徑稽核（2027-01-01）

本節只記錄流程與數字，不含小說原文。自然錯誤資料只存在本機，不進 Git、不公開。本輪沒有進行任何訓練。

### 15.1 G4 回放題修正
- 原因：r16 第 7 章的原文已把舊詞改寫，原本用來定位的關鍵詞不存在，所以 G4 的候選句是空字串。
- 修正：改用 r16／r17 審稿紀錄指出的錯誤段落定位，G4 現在位於 Ch.7 P.4，候選句為該段完整段落（143 字）。第一輪建法的證據為同章前兩段（含位置標記），第二輪建法的證據為其中一段（不含位置標記）。
- 修正後重跑 Replay A（人工給足證據）：

| 模型 | 建法 | r16 G1–G6 抓到 | G4 判定 | xiuxian 植入錯 | 舊誤報被判 C |
|---|---|---|---|---|---|
| C/S/U LoRA Q4_K_M | 第一輪 | 1/6（G5） | S | 2/4 | 0/7 |
| C/S/U LoRA Q4_K_M | 第二輪 | 3/6（G3、G4、G5） | C | 2/4 | 0/7 |
| 零樣本 2B Q8_0 | 第一輪 | 2/6（G4、G5） | C | 3/4 | 4/7 |
| 零樣本 2B Q8_0 | 第二輪 | 4/6（G1、G4、G5、G6） | C | 3/4 | 4/7 |

- 修正前，零樣本 2B 第一輪建法把空的 G4 判成 C，當時已註明不能算抓到；修正後它在有內容的 G4 上仍判 C。LoRA 只在第二輪建法抓到 G4。
- 已知缺陷：G1 的關鍵詞命中同章一個只有 5 字的短段落，候選句不是真正的錯誤句。本輪沒有修改 G1。

### 15.2 Pass 2 改用 C/S/U 訓練格式
- `--judge-format finetuned` 現在使用與 C/S/U 訓練資料、Astra 探針完全相同的 system 訊息；使用者訊息逐行列出「原文 N　…」，最後一行為「候選句　…」；模型只回答一個字母，只有 C 會保留為矛盾。
- 舊版二分類 JSON 格式保留為 `--judge-format finetuned-binary`。
- `auto`：模型檔名含 `csu` 時選 C/S/U 格式；其餘檔名含 `diaolong` 或 `judge` 時選舊二分類格式；其他情況用 `default`。
- 修正一個參數註冊位置錯誤：`--judge-format` 原本只掛在 `anim` 子命令下，`novel` 與 `comic` 無法使用。現在三個子命令都接受此參數。
- Astra 第三輪規則：前文引句無法在原文或事實表中定位（搜尋落空）時，C/S/U 格式直接判 U，不呼叫模型，也不會報成矛盾。統計欄位新增 `prior_quote_miss` 與 `csu_no_evidence_forced_u`。已加單元測試。
- 測試：`unittest discover -s tests` 共 161 項，3 項失敗。這 3 項是漫畫角色特徵測試，缺少 `rapidocr_onnxruntime`，在修改前的版本也同樣失敗，與本輪修改無關。

### 15.3 端到端測試（held-out 的 xiuxian-wenji 第 1–9 章，CPU）
指令：`diaolong novel <輸入> --judge local --local-model <C/S/U LoRA Q4_K_M> --judge-format auto`。統計中的 `prompt_format` 皆為 `finetuned`，表示 auto 正確選到 C/S/U 格式。植入錯使用既有的語意植入案例，錯誤位置都在植入段落。

| 案例 | 植入錯誤位置 | 是否抓到 | 本地裁判 C 旗標數 | 牆鐘時間 |
|---|---|---|---:|---:|
| 乾淨原稿 | — | — | 6 | 270.0s |
| 名稱錯置 | Ch.2 P.34 | 否 | 7 | 349.3s |
| 秘密無人反應 | Ch.1 P.32 | 否 | 4 | 222.9s |
| 鎖住物件受損 | Ch.1 P.32 | 否 | 12 | 281.0s |
| 尺度矛盾 | Ch.1 P.32 | 是 | 9 | 571.7s |

- 植入錯召回：1/4。
- 乾淨原稿上有 6 個本地裁判 C 旗標，另有 1 個規則警告（物件去向）。這些旗標看起來是誤報，但尚未逐條人工判定。
- 每個案例都另外有同一個規則警告。
- 尺度矛盾案例中有 1 次前文引句定位失敗，依新規則判為 U。
- 結論：Pass 2 格式已對齊，但 Pass 1 仍要求同一個微調模型輸出 JSON 候選，而它沒有針對這種輸出訓練過。端到端召回偏低、誤報偏多，目前不適合當作可用的全書檢查器。

### 15.4 自然錯誤資料（本機 `/workspace/diaolong-train-natural/`）
依 Astra 第三輪 §3，每一列都記錄來源欄位 `source`，並以 `synthetic` 標示是否為合成資料。來源分為：修訂差異 `revision_diff`、系統分歧 `system_disagreement`、隨機抽查 `random_spot_check`、交叉拼接 `cross_splice`、舊設定殘留 `stale_setting`、刻意刪除橋接句 `deliberate_bridge_deletion`。交叉拼接與舊設定殘留都算合成資料。

- 每一列都依內容判定 C、S 或 U，不預設拼接一定是錯的。原本標成 C 的拼接列中，有 16 列的左右詞其實指不同對象或不同時刻，或人物可以移動，因此改判為 U。
- 保留真實錯誤率，不強迫三類平均分配。三類對稱的舊 triplet 只保留作為合成對照。
- 切分依作品：都市隱修與靈獸醫館 r12–r16 為 train，網遊調劑為 dev。
- 與 held-out 文本共享 30 字片段的列已剔除，共 150 列，其中 148 列是靈獸醫館修訂列。剔除後，xiuxian-wenji、靈獸醫館 r17 與 aimake held-out 作品的重疊都是 0。阿金盲測段沒有使用。

| 來源 | 審核列數 | 剔除後保留 | 保留列標籤 C/S/U | 去重後真實錯誤 |
|---|---:|---:|---|---:|
| 修訂差異 | 386 | 238 | 10 / 223 / 5 | 10 列，約 8 個不同錯誤（同一錯誤在不同版本重複出現） |
| 系統分歧 | 0 | 0 | — | 0（本輪未蒐集） |
| 隨機抽查 | 48 | 46 | 0 / 45 / 1 | 0 |
| 交叉拼接（合成） | 129 | 129 | 29 / 43 / 57 | 不計入真實錯誤 |
| 舊設定殘留（合成） | 12 | 12 | 2 / 4 / 6 | 不計入真實錯誤 |
| 刻意刪除橋接句 | 0 | 0 | — | 0（本輪未製作） |

- 自然來源（修訂差異＋隨機抽查）共 284 列，其中 C 10 列，真實錯誤率約 3.5%。修訂差異本身偏向被編輯挑出的句子，這個比率不能直接當成全書錯誤率。
- 保留列：train 229 列（C 18 / S 193 / U 18），dev 196 列（C 23 / S 122 / U 51）。只看自然來源：train 193 列（C 6 / S 181 / U 6），dev 91 列（C 4 / S 87 / U 0）。
- 目標是 100–200 組 triplet 加 300–500 個自然候選。目前可靠的真實錯誤只有 10 列，遠低於目標。先前整理的 311 個自然候選大多是自動啟發式標籤，沒有逐筆人工確認，因此不列入本輪已審核資料。
- 錯誤類別（保留的修訂差異 C 列）：感知 3、傷勢 3、時間 1、身體部位 1、知情範圍 1、溫度 1。

### 15.5 捷徑稽核（Astra 第三輪 `audit.py`）
證據欄使用實際送入模型的文字，也就是使用者訊息中以「原文 N　」開頭的各行。

| 資料 | 多數類 | 證據形狀 | 重疊＋形狀 | 只看候選句 | 只看證據 | 證據＋打亂訓練標籤（seed 91） |
|---|---:|---:|---:|---:|---:|---:|
| 本輪已審核 train→dev（含合成） | 0.622 | 0.622 | 0.597 | 0.622 | 0.622 | 0.622 |
| 舊 C/S/U 合成資料，加上「原文 N　」前綴 | 0.333 | 0.474 | 0.624 | 0.333 | **1.000** | 0.307 |
| 舊 C/S/U 合成資料，原始證據文字 | 0.333 | 0.474 | 0.733 | 0.333 | **1.000** | 0.312 |

- 本輪資料的各項探針都等於多數類基準，平衡準確率 0.333。只看證據無法預測標籤，但也因為 S 佔多數，這個結果不能證明資料沒有其他捷徑。只看自然來源時，dev 沒有 U，`audit.py` 會拒絕執行（兩集合須涵蓋相同的至少兩類標籤）。
- 舊 C/S/U 合成資料只看證據仍是 1.000，evidence-only 捷徑確實存在。
- `audit.py` 另外警告：舊資料 train 與 dev 有 30 個相同的證據文字、36 個相同的證據＋候選句組合。資料內也有重複列（train 534、dev 24）。
- 打亂訓練標籤的對照，種子 1、7、13、42、91、123、2027：
  - 本輪資料：7 次都是 0.622，平衡準確率 0.333。
  - 舊合成資料：準確率介於 0.230 與 0.360 之間。
- 舊版 `shortcut.py` 只讀 `candidate` 與 `summary`，不讀 `evidence`。驗證方式：拿掉 `summary` 後，它只跑候選句；把 `summary` 換成固定字串後，summary 探針從 1.000 降到 0.333。
- 不過舊 C/S/U 資料的 `summary` 就是各段證據以空格串接的文字（train 3150/3150、dev 378/378 完全相同），所以先前「只看證據 100%」的數字實際上就是證據文字的結果，數值本身成立。問題在工具：如果 `summary` 不是證據，舊工具的結果就不能當成證據探針。

### 15.6 是否可以進行第二次 Colab 試訓
目前不建議。理由：
- 可靠的真實錯誤太少（10 列），而且 dev 的自然來源沒有 U。
- 合成資料仍有 evidence-only 捷徑。
- 端到端召回只有 1/4，乾淨文本上有多個疑似誤報。

另外，第二次試訓還需要先補系統分歧與刻意刪除橋接句這兩個來源，並修正 G1。

## 16. Astra 第三輪：63 題雙向對照探針與六案逐步診斷（2027-01-01）

本輪沒有訓練，也沒有改判斷邏輯。含小說原文的紀錄只留在本機 `/workspace/diaolong-v17/astra-round3/`，不進 repo。

### 16.1 新增腳本

- `scripts/run_nli_probe.py MODEL_DIR OUT.jsonl [CASES.jsonl]`：用 encoder NLI 模型跑 C/S/U 探針。證據各段依清單順序接成前提，候選句當假設。標籤依模型自身的 `id2label` 對應（contradiction→C、entailment→S、neutral→U）。題號只寫進輸出。
- `scripts/compose_subclaims.py`：把小題答案（yes／no／unknown）依事先寫好的判斷規則合成 C／S／U。規則都不成立時回 U。不用最高矛盾分數、多數決或分數連乘。`tests/test_compose_subclaims.py` 有 5 個測試，已通過。

### 16.2 63 題探針

| 模型 | correct/63 | 固定前文全對/21 | 固定候選全對/21 | 九格全對/7 |
|---|---:|---:|---:|---:|
| Erlangshen-110M 原版 | 20 | 0 | 0 | 0 |
| Erlangshen-110M C/S/U 微調 | 23 | 1 | 1 | 0 |
| Qwen3.5-2B Q8 零樣本 | 21 | 0 | 0 | 0 |
| Qwen3.5-2B C/S/U LoRA Q4_K_M | 30 | 0 | 3 | 0 |

零樣本 2B 在 63 題中有 55 題答 C，S 一題都沒選。

舊 42 題逐題翻轉：110M 原版 19 → 微調 21，錯→對 5、對→錯 3（三題都是 U 被改判成 S）。2B 原版 18 → 微調 27，錯→對 14、對→錯 5。

### 16.3 G1 回放題修正

舊回放題的 G1 候選句是第八章只有 5 字的「守溪」。段落（私印印文）。已改為章末寫「守溪」古碑的 Ch.8 P.41。另外，G2 舊候選句取到介紹名字的段落，不是她說出心聲內容的 Ch.5 P.27；六案診斷已改用正確段落。

### 16.4 六案結論

- 只看系統可見原文重標：只有 G1 是明文互斥的 C。G2、G4、G5 屬設定常識，G3 屬缺交代，G6 屬文學不自然；這五案重標為 U，另列「銜接待查」，編輯原本的重大標籤保留。
- G1：人工前提加程式合成得到 C。110M 拆成四個小題全對，合成也是 C。但直接看整段時，110M 判 U、2B LoRA 判 S。id2label、前提與假設順序都正確，關鍵字沒有被截掉，候選句也沒有混進證據。
- 混合檢索前五名命中必要證據：G1 0/2、G2 1/2、G3 0/2、G4 0/2、G5 0/1、G6 1/2。帳本事件抽取沒有涵蓋六案相關事實。
- 端到端：第一階段沒有提名六案的錯誤句，最終警報也不在六案位置。兩次執行的第一階段提名不同（32 筆與 25 筆）。
- 增量更新與全量重算的差異比對：尚未實作。

## 17. Astra 第四輪：可回放提名、特徵索引、證據分包與模型前檢查（2027-01-02）

本輪沒有訓練，模型維持原樣。完整回報在本機 `/workspace/diaolong-v17/astra-round4/REPORT-for-Astra.md`，不納入版控。

### 程式

- `local_judge.py`：環境變數 `DIAOLONG_LLAMA_SEED` 會傳給 llama-server 的 `--seed`；`DIAOLONG_REPLAY_LOG` 會把每一筆 Pass 1 提名寫成 JSONL，包含非逐字丟棄、去重、沒有前文、超過上限、例外與已判讀的項目，以及 Pass 2 輸入。只記錄，不改變判斷。
- `feature_index.py`：全文特徵索引，擷取引號文字、碑刻與紀錄用語、印文、命名動詞與重刻。原文、物件名詞、屬性、有效時間、敘述者、來源句分開記錄；指涉不確定時保留多個可能連結。稱呼與同物件碑文不同時提名，規則不含作品名稱、章號或案例 ID。
- `evidence_packs.py`：同章前兩段與同段其他句子作為局部上下文；長距離證據分成原始設定、狀態變化、解除條件，各附來源；證據依 token 預算拆包，候選句保持完整，超過預算時標記而不截斷。
- `relation_checks.py`：比較物件、屬性、時間、敘事層，記錄缺少項目；程式比較字串與數量。高風險且有具體風險的候選，即使模型判 S 也保留複查；模型判 C 但程式未證明時列複查；沒有引用支持句的 S 降為 U；沒有具體風險的 U 保持安靜。確定矛盾與編輯複查使用分開的預算。
- `tests/test_round4.py`：15 項合成測試，全部通過。全套測試 181 項中有 3 項失敗，都是條漫特徵旗標測試，在本輪修改前的提交也同樣失敗。

### 結果摘要

- 同一程式、seed 42 回放 r16 三次：提名 27、24、25 筆，警報 6、4、3 筆。第一個差異在 Pass 1 提名（第一章）。凍結第 1 次提名後重播 Pass 2 兩次，20 筆中仍有差異，後半段也不穩定。
- 六案句命中：只有生成模型提名時為 1、0、0（第 1 次的 G3 只是同一句，關係不符）；聯集特徵索引後為 2、1、1，新增的是 G1，且處置為複查。
- 證據三階段：充分證據進入前 K、實際入模、結論引用，都是 1/6，只有 G1。
- 63 題重算：2B LoRA 固定前文 0/21、固定候選 3/21，更正第三輪寫反的地方。
- 2B 零樣本：C、S、U 在聊天模板後都是不帶空白的單一 token。直接複述仍輸出 C，是模型偏好，不是標籤讀取錯誤。
- 110M：G1 在不截斷的 512 版仍判 U；G4 在 256 時候選句尾被截。
- 舊模板負對照重新切分後，110M 微調在驗證集仍為 162/163，因為 156/163 列與訓練證據相似度至少 0.9。
- 跨書泛化尚未驗證。

## 18. Astra 第五輪：確定性、模型前防護、關係路徑、能力帳本與 A/B/C 實驗（2027-01-02）

本輪沒有訓練，沿用現有模型。詳細數字在本機報告，不放進版本庫；本節不含小說原文。

### 18.1 新增內容

- `diaolong_pkg/r5_evidence.py`、`r5_scout.py`：第五輪附包的證據防護與原型索引。scout 預設不啟用，因為它多出的複查都是無效的。
- `diaolong_pkg/relation_paths.py`：information_source、naming_order、visual_access、coverage_contact、concealment_scale 五條提名路徑，以及實驗 B 用的 `retrieve()`。判斷依據是關係與實體條件，沒有寫入案例句 ID。
- `diaolong_pkg/ability_ledger.py`：能力、限制與解除帳本。條件支持就安靜；缺少接觸條件回 U 並交複查；明文全程隔離且無例外時回 C。
- `diaolong_pkg/state_checks.py`：同一物件唯一顯示值的確定性檢查，用於時鐘對照。
- `diaolong_pkg/pass1_ids.py`：Pass 1 只從可見句 ID 白名單選 current_sid、prior_sid 與關係碼，引文由程式回填。邊寫模式逐段前綴送出。
- `diaolong_pkg/r5_pipeline.py`：合併各路提名，套用防護，記錄 raw_ranked、removed、selected、seen、cited，並在顯示時合併同一句。
- `diaolong_pkg/local_judge.py`：Pass 2 之前擋下自證配對；可用 `DIAOLONG_PASS1_IDS=1` 啟用句 ID 模式。
- CLI：`--feature-index`、`--relation-mode writing|manuscript`、`--pass1-ids`、`--deterministic`。`--deterministic` 固定 `--seed 42`，並寫出 `run_manifest.json`。生成模型單獨判 C 的結果預設寫入 `llm_background.json`，不顯示；設 `DIAOLONG_LLM_BACKGROUND=0` 可恢復舊行為。
- 測試：`tests/test_round5.py`，全部使用合成句子。

### 18.2 確定性

- 8 緒下，第一章 Pass 1 在提示快取 keep／off／on、停用連續批次、固定批次大小時都仍不同；cache_n 為 0 時也不同。Pass 2 的 C07.S13 也會在 C、S 之間變動。
- `-t 1 -tb 1` 下，第一章 Pass 1 在提示快取 keep 與 on 時，AAA 三次相同，ABA 的兩次 A 也相同；但 cache off 的 AAA 三次答案都不同（cache_n 全為 0）。Pass 2 的 C07.S13 在單緒 cache off 的 ABA 中，同一請求先回 S、插入另一請求後回 C。因此執行緒數不是全部原因，單緒也不能保證生成結果重現。差異集中在每次重新計算完整提示的 cache off 條件，但這只是相關現象，原因仍未確認。先前第 1、2 章切片在單緒下三次提名數是 3、1、1，也不一致。
- 固定索引三次輸出雜湊相同，邊寫 6 筆、完稿 8 筆複查。

### 18.3 結果摘要

- 防護：實際送入內容的自證、邊寫未來句、截斷候選、引用未見句都是 0。
- 實驗 A：邊寫擴充索引命中 G1、G2、G4、G5；完稿命中 G1 到 G6。兩模式各有 2 筆無效複查。
- 實驗 B：人工指定候選與關係碼後，邊寫 4 個應複查案、完稿 6 案都取到充分原文。
- 實驗 C：合成時鐘與接觸對照全部符合預期；天然修訂錯誤 10 列（8 個事件）全部回 U。
- 新作品 6 回：系統 0 筆提名，人工標註有 2 處人名用字問題。
- 舊微調獨立性：原始訓練清單沒有找到；重建的 588 列與重新切分驗證集有 67／163 列母情節重疊，獨立性未確認。


## 19. 自訂第一輪：真實錯誤回歸集、標籤計分判定、設定檔帳本與泛化檢查（2027-01-02）

本輪是自行規劃，不是外部指示。沒有訓練，沿用現有模型。回歸集、分數與報告只留在本機，不進版本庫；本節不含小說原文。

### 19.1 新增內容

- `diaolong_pkg/label_score.py`：Pass 2 改用一次前向計算，比較下一個 token 為 C、S、U 的對數機率，並記錄 margin 與 confidence。這是實驗用工具，沒有接成預設判定，原因見 19.3。
- `diaolong_pkg/bible_ledger.py`：從 `--bible` 指向的目錄或檔案旁的 outline.md、foreshadowing.md、bible.md 抽出能力與限制、物件去向、秘密與知情者、時間軸，並保留來源檔與行號。時間軸樣式同時接受阿拉伯數字與中文數字的「第 N 天／日」。
- `diaolong_pkg/bible_checks.py`：只用設定檔中「接觸後才能感知」的條件句。候選句若是動物心聲的敘述，而同場景前 6 句沒有接觸事件，就提名複查；沒有可引用的前文時保持安靜。經 `--bible` 接入 `r5_pipeline` 的 `bible_ledger` 來源。
- `diaolong_pkg/evidence_retriever.py`：移除作品專有的人名與部位詞。這個模組不在關係路徑流程內。
- 測試：`tests/test_self_round1.py`，全部使用合成句子。

### 19.2 產品指標

- 回歸集 134 筆，來自四部作品的編輯或讀者確認錯誤。保留集是四部作品 2027-01-02 的輪次，共 40 筆（硬矛盾 19、編輯或合理性 21）；調參集 94 筆（硬矛盾 43、編輯 51）。切分在看任何系統輸出之前凍結。
- 現行流程（固定索引加關係路徑）在保留集上，硬矛盾與編輯問題的逐句命中都是 0。調參集硬矛盾命中 4／43，都是先前已調過的案例。
- 顯示出來但不在任何已收錄錯誤位置的複查，每 100 章約 33（邊寫）與 47（完稿）。這是上限，因為顯示項可能是未收錄的真實問題，沒有逐筆人工判定。
- 關係流程每章約 0.005 秒，不呼叫模型。
- 因此對未見過的已確認錯誤，估計可省下的 LLM 校對 token 是 0。

### 19.3 標籤計分

- probe42：標籤計分 23／42，同一次執行的生成判定也是 23／42，105 題中兩者逐題相同。先前存檔的生成結果是 27／42。
- probe63：標籤計分 31／63，同次生成 31／63，先前存檔 30／63。
- 回歸集中有證據句的 23 筆都在調參集：硬矛盾判成 C 的是 3／15，編輯問題 4／8，兩種判定逐題相同。
- 重現性：同一凍結的 r16 Pass 2 輸入跑 3 次，快取開與關各一組，20 筆中有 4 筆的標籤在重複之間改變，其中有 margin 高達約 4.5 的翻轉。所以低 margin 改判 U 不能消除不穩定。單題 AAA／ABA 也會翻轉。結論：不把標籤計分設為預設判定。

### 19.4 設定檔帳本

- 四部作品都沒有獨立的 bible、characters、settings 檔；設定寫在 outline.md 與 foreshadowing.md。
- 只有一部作品的大綱有符合「接觸才能感知」的條件句。接入後只在兩個早期版本各多 1 筆複查，召回不變，保留集仍是 0。每 100 章的非命中複查由 33.2 變 33.8（邊寫）、47.3 變 47.9（完稿）。
- 物件、秘密、時間軸條目已抽出，但還沒有寫成檢查規則。

### 19.5 泛化

- 關係路徑的光線與遮蔽詞表含「星光」「門縫」，這兩個詞也出現在一個已調案例。它們是通用的光源與縫隙詞，同列還有月光、燈光、窗縫、縫隙等。
- 拿掉這兩個詞後重跑：已調案例仍命中，保留集召回仍是 0，未調過的新作品仍是 0 筆提名；但另外多出複查，每 100 章非命中複查升到 35.0（邊寫）與 49.1（完稿）。因此保留這兩個通用詞，並記錄這個取捨。

## 20. 第六輪：凍結基準、天然錯誤失敗點、無效複查條件與時間關係（2027-01-02）

本輪沒有訓練。確定性擴充索引仍是預設。寬鬆 scout 維持關閉。生成提名與生成判定只作選配實驗。本節不含小說原文。回歸集與報告只留在本機。

### 20.1 基準

- 標籤 `baseline-r6` 指向 `a638ef5`。
- 基準上，r16 邊寫 4/4、完稿 6/6。134 筆回歸集的保留集逐句命中為 0/40。

### 20.2 條件修正

- `relation_paths.py`：濃霧變濃之後，只陳述看不見的句子不再當成遮蔽尺度衝突。
- 同一場景在最後一次黑暗描述之後已經點燈或有日光時，不再把近處細節當成暗處視線問題。黑暗詞與燈光詞分開判斷。
- 修正後 r16 兩個無效複查不再顯示，G1 到 G6 仍在。沒有用句子位置封鎖。

### 20.3 三個欄位

- 關係流程每筆紀錄增加 `text_relation`、`rule_check`、`author_outcome`。
- 帳本判定「條件相符」時，若原本的 S 只表示符合限制，文字關係改記 null，規則檢查記「相符」。
- 未提名沒有紀錄，不記成 U。跳過的文字關係是 null。

### 20.4 人名與時間

- `diaolong_pkg/r6_names/`：接入第六輪人名索引，相對匯入。`--names-check` 預設關閉；弱候選預設不顯示。`--names-weak-review` 才顯示弱候選。
- 補上姓氏「苟」、職稱前綴，以及「諫曰」這類發話。新作品的兩處人名仍未提名：一處是姓氏用字不同，一處是單字名且沒有獨立人物編號。
- `diaolong_pkg/time_relation.py`：把時辰與經過時間換成區間，區間不相交才提名；章首是清晨而後來聲稱已過完一上午，且中間沒有更晚的時段，也提名。`--time-relation` 預設關閉。
- 測試：`tests/test_round6.py`，全部使用合成句子。

## 21. 盲標驗收與物件狀態關係（2027-01-02）

沒有訓練。物件狀態關係預設關閉，用 `--object-state` 開啟。本節不含小說原文。盲標結果只留在本機。

### 21.1 盲標

- 兩部當代作品，各第 1 到 4 章，連續章節。標註者是沒有上下文的模型，用時 280 秒。
- 原始標註 9 筆：確定矛盾 4、編輯連續性 5。核對原文後，確定矛盾 4 筆成立；連續性 5 筆中，存疑 4、無效 1。
- 凍結基準與目前 main，以及加上人名檢查或時間關係，都沒有命中這些位置。作品 A 顯示 1 筆不在標註位置的視線複查，作品 B 沒有顯示。

### 21.2 物件狀態

- `diaolong_pkg/object_state.py`：同一章、同一物件，記錄持有或攜帶方式。手提與背著互相衝突時提名。放下、取出等明確改變會結束前一段狀態。
- 合上之後再翻開、熄滅之後再點亮，視為正常變化，不提名。
- 一句裡有多個物件時，不把狀態動詞歸給其中一個。人名用詞裡的「劍士」不當成劍。
- 調參集新增 1 筆有效命中。保留集新增 0。盲標兩部作品與 r16 沒有新增。舊命中沒有消失。
- 測試：`tests/test_round6_object.py`。

## 22. 事實表實驗（2027-01-02）

沒有訓練。本節不含小說原文。審稿包、答案與結果只留在本機。

### 22.1 抽取器

- `diaolong facts <章節目錄> --chapter N --cap 1500`：從目標章之前的章節抽出事實條目，每筆附句號 ID 與原句。
- 第一版只收有表面標記的句子：對白、動作、時間、序數、物件位置、名稱、能力與規則。
- 第二版（`--extractor 2`，預設）把跨句延續的引號也算成對白，並標出說話者；另收狀態句、數量、序數與位置。排序加上長句重複的加分，同一段引號一起選入。
- 第三版 `diaolong_pkg/fact_retrieval.py`：依目標章提到的人名、別名、物件、地點與重複詞，取前文所有相關句子，按實體分組，去掉近似重複，保留第一次出現與最近一次狀態。可設每個實體的句數上限、全表字數上限，以及是否帶前後句。
- 測試：`tests/test_fact_sheet.py`、`tests/test_fact_retrieval.py`，全部使用合成句子。

### 22.2 結果

- 盲測 A、B 第 2–4 章：前文全文抓到 4/4 筆確定矛盾，事實表抓到 3/4。事實表 token 約為前文全文的 60%。
- 保留集 12 筆跨章案例的事實表涵蓋率：開發資料上選定的策略 3/12，表長為前文的 12.3%；每實體 2 句 6/12，30.3%；每實體 5 句 9/12，48.2%；不設上限 10/12，86.9%。
- 用每實體 5 句建立保留集審稿包，審稿命中 0/12，多報 5。核對原文後，多報有效 1、存疑 3、無效 1。
- 審稿包 token 502,692，同樣章節的前文全文審稿包 1,004,469。
- 保留集沒有前文全文對照，因此無法區分事實表漏證據與審稿者本身的限制。
