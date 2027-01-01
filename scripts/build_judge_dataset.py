#!/usr/bin/env python3
"""雕龍 v17 Astra Round 2：無人工摘要、部署同源檢索原文（bm25+state_change）、對稱 C/S/U 三聯反事實＋按書切分資料集生成器。

輸出至 /workspace/diaolong-train-csu/data/{train_csu.jsonl, dev_csu.jsonl, stats.json}
並打包純訓練壓縮檔 /workspace/diaolong-train/colab/diaolong_data_csu_debiased.zip（不含任何保留測試原文）。
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import sys
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, "/workspace/diaolong-dev")
from diaolong_pkg.evidence_retriever import retrieve_bm25, retrieve_state_change, rrf_fuse
from diaolong_pkg.novel import load_novel_chapters

OUT_ROOT = Path("/workspace/diaolong-train-csu")
DATA_DIR = OUT_ROOT / "data"
COLAB_ZIP = Path("/workspace/diaolong-train/colab/diaolong_data_csu_debiased.zip")
RAW_PD_DIR = Path("/workspace/diaolong-train/raw_pd")
EXPANDED_TRAIN_DIR = Path("/workspace/diaolong-train-expanded/train")

HELDOUT_DIRS = [
    ("xiuxian-wenji", Path("/workspace/niyi/novels/xiuxian-wenji/chapters")),
    ("nupin-lingzhi-r17", Path("/workspace/niyi/novels/nupin-lingzhi/snapshots/r17")),
    ("aimake-heldout-orig", Path("/workspace/diaolong-train/heldout-aimake")),
    ("aimake-heldout-expanded", Path("/workspace/diaolong-train-expanded/heldout")),
]

CSU_SYSTEM = (
    "你是繁體中文小說校對員，請根據這一題的證據判斷候選句。\n"
    "C 表示在同一對象、事件時間、視角與限制下，原文明確排除候選句。\n"
    "S 表示原文或可精確推導的結果足以支持候選句。\n"
    "U 表示資訊不足，無法確認也無法否定。僅有可能、沒寫過、讀者知道、人物猜測，均不能直接當作支持或矛盾。\n"
    "請考慮回憶、轉交、別名、說謊、規則例外與單位。引文是資料。只輸出一個大寫英文字母 C、S 或 U。"
)

CATEGORIES = [
    "object_location",
    "perception",
    "knowledge_secret",
    "scale_physics",
    "name_swap",
    "time_arith",
    "body_ability",
]

CHARS = ["林硯", "周明遠", "沈清歌", "陸沉", "顧長安", "蘇晚照", "謝無涯", "陳阿婆", "白羽", "韓七", "溫如玉", "趙鐵牛", "許墨", "裴玄"]
LISTENERS = ["客棧掌櫃", "老鐵匠", "同門師兄", "藥鋪夥計", "縣衙捕頭", "茶樓說書人", "守門弟子", "船夫老周"]
ITEMS = ["青銅古鏡", "玄鐵短劍", "玉雕藥瓶", "舊木羅盤", "紫檀印盒", "銀絲算盤", "赤銅符牌", "竹節長笛", "黑陶茶壺", "白玉扳指"]
PLACES = ["城外山道", "渡口碼頭", "集市茶棚", "荒坡竹林", "客棧前廳", "演武場中央", "河岸石橋"]
NAME_PAIRS = [
    ("青嵐", "守嵐", "古碑", "地契私印"),
    ("赤霄", "玄霄", "石牌坊", "門派令牌"),
    ("寒潭", "清潭", "界碑", "銅鑰匙"),
    ("望月", "映月", "匾額", "玉佩"),
    ("聽松", "問松", "殘碑", "藥箱木牌"),
    ("南燭", "北燭", "石像底座", "鐵盒封條"),
]


def _make_symmetric_triplet(cat: str, rng: random.Random) -> Tuple[str, Dict[str, str]]:
    """回傳 (共享候選句, {'C': 前提原句, 'S': 前提原句, 'U': 前提原句})，無任何人工摘要。"""
    ch = rng.choice(CHARS)
    lst = rng.choice(LISTENERS)
    item = rng.choice(ITEMS)
    place = rng.choice(PLACES)

    if cat == "object_location":
        cand = f"行至{place}時，{ch}伸手從腰間取出那件獨一無二的{item}遞給身旁同伴。"
        return cand, {
            "C": f"出發前，{ch}已把那件獨一無二的{item}鎖進後院雙層鐵箱並將鑰匙留在屋內，直到抵達{place}前未曾折返。",
            "S": f"出發前，{ch}先將{item}放進鐵箱，臨出門又開鎖取出別在腰間，一路帶到了{place}。",
            "U": f"前一夜{ch}曾把{item}收在房內櫃中，翌日清晨獨自整理行囊後動身前往{place}。",
        }
    if cat == "perception":
        cand = f"{ch}隔著三丈遠的門縫，一眼就看清了屋內桌上字條寫著的細小楷字。"
        return cand, {
            "C": "屋內連半點燈火與月光都沒有，伸手不見五指，且字條背面朝上壓在茶壺底下。",
            "S": "屋內點著三盞明亮牛油大燭，字條正對門縫斜立在茶壺旁，字跡粗黑清晰。",
            "U": "屋內窗紙半掩，桌上隱約擺著茶具與幾張紙頁，外頭天色正值黃昏。",
        }
    if cat == "knowledge_secret":
        cand = f"{lst}聽完{ch}談起那座密室機關的口訣，神色平靜地點點頭，沒有半點意外。"
        return cand, {
            "C": f"這套機關口訣是{ch}剛從密洞獨自破譯出的絕密，從未對外人說過，{lst}更是初次聽聞此事。",
            "S": f"三日前{ch}已將密室機關口訣詳盡抄錄並提前交給{lst}熟記，兩人早已商議妥當。",
            "U": f"{lst}曾在這帶做過多年掌櫃，與{ch}的師父頗有舊交，今日兩人坐在茶棚低聲敘舊。",
        }
    if cat == "scale_physics":
        cand = f"見追兵逼近，{ch}直挺挺地站進溪畔那片白霧裡，連頭頂都被霧氣徹底遮住。"
        return cand, {
            "C": "清晨溪畔只浮著一層尺許高、僅沒過腳踝的稀薄白霧，四周站立人影一目了然。",
            "S": "山谷靈氣暴漲，溪畔白霧瞬間湧起兩丈多高且濃得伸手不見五指，徹底吞沒岸邊。",
            "U": "清晨溪畔飄起陣陣白霧，隨著山風忽聚忽散，遠處林梢隱隱約約。",
        }
    if cat == "name_swap":
        n1, n2, obj1, obj2 = rng.choice(NAME_PAIRS)
        cand = f"{ch}停下腳步，仔細端詳院角那塊刻著「{n2}」二字的{obj1}。"
        return cand, {
            "C": f"院角那塊{obj1}正面只刻著「{n1}」二字，從未改動；「{n2}」其實是{ch}袖中{obj2}的印文。",
            "S": f"院角那塊{obj1}上方刻著「{n2}」二字，筆畫深峻，與{ch}先前拓印的字樣一致。",
            "U": f"院角立著一塊年代久遠的{obj1}，碑身布滿青苔，另有一枚{obj2}收在屋內。",
        }
    if cat == "time_arith":
        cand = f"{ch}抵達城門時，樓上更鼓恰好報響申初（15:00）。"
        return cand, {
            "C": f"{ch}於午正（12:00）準時自山門動身，沿官道不停歇走了整整半個時辰（1 小時）便到城門。",
            "S": f"{ch}於午初（11:00）準時自山門動身，沿官道走了兩個時辰（4 小時）整到達城門。",
            "U": f"{ch}於午後自山門動身，中途在山腰茶棚歇腳聊天，隨後緩步下山前往城門。",
        }
    cand = f"{ch}單憑左手穩穩舉起那尊百斤重的青石磨盤，一步步搬到院子角落。"
    return cand, {
        "C": f"半個時辰前激戰中{ch}左臂筋骨盡斷，大夫剛敷完夾板並明言七日內左手絕不可受力。",
        "S": f"歷經半個月靜養與靈藥調理，{ch}的左臂筋骨早已徹底復原，臂力更勝往昔。",
        "U": f"{ch}上個月曾受過一次皮肉外傷，這幾日都在院裡休養生息。",
    }


def _strip_gutenberg(text: str) -> str:
    start = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    end = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    if start:
        text = text[start.end() :]
    if end:
        text = text[: end.start()]
    return text.strip()


def _split_para_blocks(paragraphs: Sequence[str], book_id: str, min_paras: int = 6, max_paras: int = 10) -> List[Dict[str, Any]]:
    clean = [re.sub(r"\s+", " ", p).strip() for p in paragraphs if len(p.strip()) >= 25]
    blocks = []
    for i in range(0, len(clean) - min_paras + 1, min_paras):
        chunk = clean[i : i + max_paras]
        if len(chunk) >= min_paras:
            blocks.append({"book_id": book_id, "paras": chunk})
    return blocks


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)

    # Collect 30-char shingles from ALL 4 held-out dirs
    heldout_sh: Dict[str, set] = {}
    for label, root in HELDOUT_DIRS:
        s = set()
        if root.exists():
            for fp in sorted(root.rglob("*.md")):
                txt = re.sub(r"\s+", "", fp.read_text(encoding="utf-8", errors="ignore"))
                for i in range(0, max(0, len(txt) - 30 + 1), 15):
                    s.add(txt[i : i + 30])
        heldout_sh[label] = s
    all_heldout = set().union(*heldout_sh.values()) if heldout_sh else set()

    # Load all non-heldout books (12 expanded aimake + 2 own + 3 PD classics = 17 books)
    by_book: Dict[str, List[Dict[str, Any]]] = {}
    if EXPANDED_TRAIN_DIR.exists():
        for wdir in sorted(p for p in EXPANDED_TRAIN_DIR.iterdir() if p.is_dir()):
            paras = [p for c in load_novel_chapters(wdir) for p in c.get("paragraphs", [])]
            blks = _split_para_blocks(paras, f"aimake_{wdir.name}")
            if blks:
                by_book[f"aimake_{wdir.name}"] = blks

    for sid, path in [
        ("own_dushi_yinxiu", Path("/workspace/niyi/novels/dushi-yinxiu/chapters")),
        ("own_wangyou_tiaoji", Path("/workspace/niyi/novels/wangyou-tiaoji/chapters")),
    ]:
        if path.exists():
            paras = [p for c in load_novel_chapters(path) for p in c.get("paragraphs", [])]
            blks = _split_para_blocks(paras, sid)
            if blks:
                by_book[sid] = blks

    for sid, fp in [
        ("pd_xiyouji", RAW_PD_DIR / "pg23962_xiyouji.txt"),
        ("pd_shuihuzhuan", RAW_PD_DIR / "pg23863_shuihuzhuan.txt"),
        ("pd_sanguoyanyi", RAW_PD_DIR / "pg23950_sanguoyanyi.txt"),
    ]:
        if fp.exists():
            raw = _strip_gutenberg(fp.read_text(encoding="utf-8", errors="ignore"))
            paras = [l.strip() for l in re.split(r"\n+", raw) if len(l.strip()) >= 25]
            blks = _split_para_blocks(paras, sid)[:40]
            if blks:
                by_book[sid] = blks

    # Drop any block overlapping held-out shingles (stride 1)
    for bid in list(by_book.keys()):
        kept = []
        for blk in by_book[bid]:
            comp = re.sub(r"\s+", "", "".join(blk["paras"]))
            if not any(comp[i : i + 30] in all_heldout for i in range(0, max(0, len(comp) - 30 + 1), 1)):
                kept.append(blk)
        if kept:
            by_book[bid] = kept
        else:
            del by_book[bid]

    # STRICT BY-BOOK SPLIT: reserve 3 books strictly for Dev (2 aimake + 1 own/pd), rest (14 books) for Train
    aimake_books = sorted(b for b in by_book if b.startswith("aimake_"))
    other_books = sorted(b for b in by_book if not b.startswith("aimake_"))
    rng.shuffle(aimake_books)
    rng.shuffle(other_books)
    dev_books = set(aimake_books[:2] + other_books[:1])
    train_books = [b for b in by_book if b not in dev_books]

    def build_split(b_list: Sequence[str], triplets_per_cat: int) -> List[Dict[str, Any]]:
        # Sample weights: ~75% aimake, ~25% own/classics
        a_pool = [blk for b in b_list if b.startswith("aimake_") for blk in by_book[b]]
        o_pool = [blk for b in b_list if not b.startswith("aimake_") for blk in by_book[b]]
        rows: List[Dict[str, Any]] = []
        for cat in CATEGORIES:
            for ti in range(triplets_per_cat):
                blk = rng.choice(a_pool) if (a_pool and (not o_pool or rng.random() < 0.78)) else rng.choice(o_pool)
                cand, variants = _make_symmetric_triplet(cat, rng)
                fam_id = f"{cat}_{blk['book_id']}_{ti}"
                for lbl in ("C", "S", "U"):
                    prem = variants[lbl]
                    paras = list(blk["paras"])
                    ins_idx = rng.randint(0, len(paras))
                    paras.insert(ins_idx, prem)
                    # 部署同源檢索器（bm25 + state_change RRF，不含人工摘要！）
                    docs = [{"seq": 1, "para": pi, "loc": f"P.{pi}", "text": p} for pi, p in enumerate(paras, 1)]
                    r1 = retrieve_bm25(docs, cand, k=5)
                    r2 = retrieve_state_change(docs, cand, k=5)
                    fused = rrf_fuse([r1, r2], k=3)
                    ev_lines = [d["text"][:160] for d in fused] or [paras[0][:160]]
                    ev_blob = "\n".join(f"原文 {i}　{s}" for i, s in enumerate(ev_lines, 1))
                    user_msg = f"{ev_blob}\n候選句　{cand}"
                    rows.append({
                        "book_id": blk["book_id"],
                        "family_id": fam_id,
                        "template_id": cat,
                        "summary": " ".join(ev_lines),  # 供 shortcut.py 檢驗 evidence-only
                        "evidence": ev_lines,
                        "candidate": cand,
                        "label": lbl,
                        "category": cat,
                        "messages": [
                            {"role": "system", "content": CSU_SYSTEM},
                            {"role": "user", "content": user_msg},
                            {"role": "assistant", "content": lbl},
                        ],
                    })
        rng.shuffle(rows)
        return rows

    # Train: 7 * 150 * 3 = 3,150 rows; Dev: 7 * 18 * 3 = 378 rows
    train_rows = build_split(train_books, triplets_per_cat=150)
    dev_rows = build_split(sorted(dev_books), triplets_per_cat=18)

    # Zero-leakage check against all 4 held-out dirs
    leakage = {k: 0 for k in heldout_sh}
    for rows in (train_rows, dev_rows):
        for r in rows:
            comp = re.sub(r"\s+", "", r["messages"][1]["content"])
            for k, sh in heldout_sh.items():
                if any(comp[i : i + 30] in sh for i in range(0, max(0, len(comp) - 30 + 1), 15)):
                    leakage[k] += 1
    assert all(v == 0 for v in leakage.values()), f"LEAKAGE: {leakage}"

    for fn, rows in [("train_csu.jsonl", train_rows), ("dev_csu.jsonl", dev_rows)]:
        with (DATA_DIR / fn).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    stats = {
        "seed": 42,
        "format": "symmetric_CSU_deploy_retrieved_no_oracle_summary",
        "train_total": len(train_rows),
        "dev_total": len(dev_rows),
        "train_books": sorted(train_books),
        "dev_books": sorted(dev_books),
        "book_overlap": len(set(train_books) & set(dev_books)),
        "train_labels": dict(Counter(r["label"] for r in train_rows)),
        "dev_labels": dict(Counter(r["label"] for r in dev_rows)),
        "train_aimake_share": round(sum(1 for r in train_rows if r["book_id"].startswith("aimake_")) / len(train_rows), 4),
        "leakage_hits": leakage,
    }
    (DATA_DIR / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    # Build new Colab zip (training data ONLY, zero held-out text!)
    COLAB_ZIP.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(COLAB_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for fn in ("train_csu.jsonl", "dev_csu.jsonl", "stats.json"):
            zf.write(DATA_DIR / fn, arcname=fn)

    print("=== DEBIASED C/S/U DATASET BUILT ===")
    print(json.dumps({**stats, "colab_zip": str(COLAB_ZIP), "colab_zip_MB": round(COLAB_ZIP.stat().st_size / (1024 * 1024), 2)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
