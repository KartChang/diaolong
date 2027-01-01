#!/usr/bin/env python3
"""雕龍 v17 M4（防捷徑修正版）：生成對稱 C/S/U 三聯反事實微調資料集（同候選句配對 C/S/U 三種前文 + 按書切分 + 零洩漏驗證）。

修正重點（回應 6.3 Astra shortcut.py 發現之 100% candidate-only 捷徑與 book_id 重疊）：
1. 每組三聯題使用「完全相同的候選句（candidate）」，僅替換上下文中的前文前提為 C（矛盾）/ S（有據支持）/ U（證據不足）。
   -> candidate-only 準確率強制壓回隨機基準（~33.3%），杜絕模型只看候選句模板猜標籤。
2. 嚴格按書切分（book_id 交集 = 0）：Dev 書目完全不出現於 Train。
3. 保留 7 大類別平衡與 30 字 shingle 零洩漏驗證。
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

sys.path.insert(0, "/workspace/diaolong-dev")
from diaolong_pkg.novel import load_novel_chapters

TRAIN_ROOT = Path("/workspace/diaolong-train")
OUT_DIR = Path("/workspace/diaolong-v17/astra-round1/debiased_csu")
RAW_PD_DIR = TRAIN_ROOT / "raw_pd"
AIMAKE_TRAIN_DIR = TRAIN_ROOT / "aimake-train"

HELDOUT_DIRS = [
    ("xiuxian-wenji", Path("/workspace/niyi/novels/xiuxian-wenji/chapters")),
    ("nupin-lingzhi-r17", Path("/workspace/niyi/novels/nupin-lingzhi/snapshots/r17")),
    ("aimake-heldout-orig", TRAIN_ROOT / "heldout-aimake"),
    ("aimake-heldout-expanded", Path("/workspace/diaolong-train-expanded/heldout")),
]

CSU_SYSTEM = (
    "你是繁體中文小說校對員，請根據這一題的上下文與事實摘要判斷待覆核候選句。\n"
    "C 表示在同一對象、事件時間、視角與限制下，原文明確排除候選句。\n"
    "S 表示原文或可精確推導的結果足以支持候選句。\n"
    "U 表示資訊不足，無法確認也無法否定。僅有可能、沒寫過、人物猜測，均不能直接當作支持或矛盾。\n"
    "請只輸出一個大寫英文字母：C、S 或 U。"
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


def _make_symmetric_triplet(cat: str, rng: random.Random) -> Tuple[str, Dict[str, Tuple[str, str]]]:
    """回傳 (共享候選句, {'C': (前提, 摘要), 'S': (前提, 摘要), 'U': (前提, 摘要)})。三類共用完全相同候選句！"""
    ch = rng.choice(CHARS)
    lst = rng.choice(LISTENERS)
    item = rng.choice(ITEMS)
    place = rng.choice(PLACES)

    if cat == "object_location":
        cand = f"行至{place}時，{ch}伸手從腰間取出那件獨一無二的{item}遞給身旁同伴。"
        return cand, {
            "C": (f"出發前，{ch}已把那件獨一無二的{item}鎖進後院雙層鐵箱並將鑰匙留在屋內，直到抵達{place}前未曾折返。", f"物件狀態：{item}鎖於後院鐵箱中未取出"),
            "S": (f"出發前，{ch}先將{item}放進鐵箱，臨出門又開鎖取出別在腰間，一路帶到了{place}。", f"物件狀態：{item}出發前已取出別於腰間"),
            "U": (f"前一夜{ch}曾把{item}收在房內櫃中，翌日清晨獨自整理行囊後動身前往{place}。", f"物件狀態：前夜{item}在房內，翌日整理行囊細節未明"),
        }
    if cat == "perception":
        cand = f"{ch}隔著三丈遠的門縫，一眼就看清了屋內桌上字條寫著的細小楷字。"
        return cand, {
            "C": ("屋內連半點燈火與月光都沒有，伸手不見五指，且字條背面朝上壓在茶壺底下。", "光源條件：屋內漆黑無光且字條反扣"),
            "S": ("屋內點著三盞明亮牛油大燭，字條正對門縫斜立在茶壺旁，字跡粗黑清晰。", "光源條件：屋內燭火明亮且字條正對門縫"),
            "U": ("屋內窗紙半掩，桌上隱約擺著茶具與幾張紙頁，外頭天色正值黃昏。", "光源條件：黃昏窗紙半掩，屋內照明細節未明"),
        }
    if cat == "knowledge_secret":
        cand = f"{lst}聽完{ch}談起那座密室機關的口訣，神色平靜地點點頭，沒有半點意外。"
        return cand, {
            "C": (f"這套機關口訣是{ch}剛從密洞獨自破譯出的絕密，從未對外人說過，{lst}更是初次聽聞此事。", f"知情狀態：{lst}事先完全不知密室口訣"),
            "S": (f"三日前{ch}已將密室機關口訣詳盡抄錄並提前交給{lst}熟記，兩人早已商議妥當。", f"知情狀態：{lst}三日前已得知並熟記口訣"),
            "U": (f"{lst}曾在這帶做過多年掌櫃，與{ch}的師父頗有舊交，今日兩人坐在茶棚低聲敘舊。", f"知情狀態：{lst}與師門有舊交，是否知悉口訣未明"),
        }
    if cat == "scale_physics":
        cand = f"見追兵逼近，{ch}直挺挺地站進溪畔那片白霧裡，連頭頂都被霧氣徹底遮住。"
        return cand, {
            "C": ("清晨溪畔只浮著一層尺許高、僅沒過腳踝的稀薄白霧，四周站立人影一目了然。", "尺度條件：白霧僅尺許高（沒過腳踝）"),
            "S": ("山谷靈氣暴漲，溪畔白霧瞬間湧起兩丈多高且濃得伸手不見五指，徹底吞沒岸邊。", "尺度條件：濃霧高達兩丈以上，伸手不見五指"),
            "U": ("清晨溪畔飄起陣陣白霧，隨著山風忽聚忽散，遠處林梢隱隱約約。", "尺度條件：溪畔有白霧飄散，高度與濃度未明"),
        }
    if cat == "name_swap":
        n1, n2, obj1, obj2 = rng.choice(NAME_PAIRS)
        cand = f"{ch}停下腳步，仔細端詳院角那塊刻著「{n2}」二字的{obj1}。"
        return cand, {
            "C": (f"院角那塊{obj1}正面只刻著「{n1}」二字，從未改動；「{n2}」其實是{ch}袖中{obj2}的印文。", f"銘文紀錄：{obj1}刻「{n1}」，{obj2}刻「{n2}」"),
            "S": (f"院角那塊{obj1}上方刻著「{n2}」二字，筆畫深峻，與{ch}先前拓印的字樣一致。", f"銘文紀錄：{obj1}刻「{n2}」"),
            "U": (f"院角立著一塊年代久遠的{obj1}，碑身布滿青苔，另有一枚{obj2}收在屋內。", f"銘文紀錄：院角有舊{obj1}，刻字內容尚未交代"),
        }
    if cat == "time_arith":
        cand = f"{ch}抵達城門時，樓上更鼓恰好報響申初（15:00）。"
        return cand, {
            "C": (f"{ch}於午正（12:00）準時自山門動身，沿官道不停歇走了整整半個時辰（1 小時）便到城門。", "時間紀錄：午正（12:00）出發，耗時半個時辰"),
            "S": (f"{ch}於午初（11:00）準時自山門動身，沿官道走了兩個時辰（4 小時）整到達城門。", "時間紀錄：午初（11:00）出發，耗時兩個時辰"),
            "U": (f"{ch}於午後自山門動身，中途在山腰茶棚歇腳聊天，隨後緩步下山前往城門。", "時間紀錄：午後出發，中途歇腳時長未明"),
        }
    # body_ability
    cand = f"{ch}單憑左手穩穩舉起那尊百斤重的青石磨盤，一步步搬到院子角落。"
    return cand, {
        "C": (f"半個時辰前激戰中{ch}左臂筋骨盡斷，大夫剛敷完夾板並明言七日內左手絕不可受力。", "身體狀態：左臂剛斷筋上夾板，七日內不可受力"),
        "S": (f"歷經半個月靜養與靈藥調理，{ch}的左臂筋骨早已徹底復原，臂力更勝往昔。", "身體狀態：左臂已完全康復，臂力充足"),
        "U": (f"{ch}上個月曾受過一次皮肉外傷，這幾日都在院裡休養生息。", "身體狀態：曾受外傷休養中，目前左臂恢復程度未明"),
    }


def _strip_gutenberg(text: str) -> str:
    start = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    end = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    if start:
        text = text[start.end() :]
    if end:
        text = text[: end.start()]
    return text.strip()


def _split_windows(paragraphs: Sequence[str], book_id: str, min_chars: int = 500, max_chars: int = 900) -> List[Dict[str, str]]:
    windows: List[Dict[str, str]] = []
    buf: List[str] = []
    cur_len = 0
    for p in paragraphs:
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) < 20:
            continue
        if cur_len + len(p) > max_chars and cur_len >= min_chars:
            windows.append({"book_id": book_id, "text": "\n".join(buf)})
            buf, cur_len = [p], len(p)
        else:
            buf.append(p)
            cur_len += len(p)
    if cur_len >= min_chars:
        windows.append({"book_id": book_id, "text": "\n".join(buf)})
    return windows


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)

    # Collect heldout shingles (30-char)
    heldout_sh = set()
    for _, root in HELDOUT_DIRS:
        if root.exists():
            for fp in sorted(root.rglob("*.md")):
                txt = re.sub(r"\s+", "", fp.read_text(encoding="utf-8", errors="ignore"))
                for i in range(0, max(0, len(txt) - 30 + 1), 15):
                    heldout_sh.add(txt[i : i + 30])

    # Load by-book windows
    by_book: Dict[str, List[Dict[str, str]]] = {}
    for sid, path in [
        ("own_dushi_yinxiu", Path("/workspace/niyi/novels/dushi-yinxiu/chapters")),
        ("own_wangyou_tiaoji", Path("/workspace/niyi/novels/wangyou-tiaoji/chapters")),
    ]:
        if path.exists():
            paras = [p for c in load_novel_chapters(path) for p in c.get("paragraphs", [])]
            by_book[sid] = _split_windows(paras, sid)

    if AIMAKE_TRAIN_DIR.exists():
        for wdir in sorted(p for p in AIMAKE_TRAIN_DIR.iterdir() if p.is_dir()):
            paras = [p for c in load_novel_chapters(wdir) for p in c.get("paragraphs", [])]
            by_book[f"aimake_{wdir.name}"] = _split_windows(paras, f"aimake_{wdir.name}")

    for sid, fp in [
        ("pd_xiyouji", RAW_PD_DIR / "pg23962_xiyouji.txt"),
        ("pd_shuihuzhuan", RAW_PD_DIR / "pg23863_shuihuzhuan.txt"),
        ("pd_sanguoyanyi", RAW_PD_DIR / "pg23950_sanguoyanyi.txt"),
    ]:
        if fp.exists():
            raw = _strip_gutenberg(fp.read_text(encoding="utf-8", errors="ignore"))
            paras = [l.strip() for l in re.split(r"\n+", raw) if len(l.strip()) >= 25]
            by_book[sid] = _split_windows(paras, sid)[:100]

    # Filter out any window overlapping heldout shingles
    for bid in list(by_book.keys()):
        clean_w = []
        for w in by_book[bid]:
            comp = re.sub(r"\s+", "", w["text"])
            if not any(comp[i : i + 30] in heldout_sh for i in range(0, max(0, len(comp) - 30 + 1), 1)):
                clean_w.append(w)
        if clean_w:
            by_book[bid] = clean_w
        else:
            del by_book[bid]

    # STRICT BY-BOOK SPLIT: 2 books reserved strictly for dev, rest for train -> book_id overlap == 0!
    book_ids = sorted(by_book.keys())
    rng.shuffle(book_ids)
    dev_books = set(book_ids[:2])
    train_books = [b for b in book_ids if b not in dev_books]

    def build_split(b_list: Sequence[str], triplets_per_cat: int) -> List[Dict[str, Any]]:
        pool = [w for b in b_list for w in by_book[b]]
        rows: List[Dict[str, Any]] = []
        for cat in CATEGORIES:
            for ti in range(triplets_per_cat):
                w = rng.choice(pool)
                cand, variants = _make_symmetric_triplet(cat, rng)
                fam_id = f"{cat}_{w['book_id']}_{ti}"
                for lbl in ("C", "S", "U"):
                    prem, summ = variants[lbl]
                    ctx = (prem + "\n" + w["text"])[:1000]
                    user_msg = f"【上下文視窗】\n{ctx}\n\n【事實表摘要】\n{summ}\n\n【待覆核片段】\n{cand}"
                    rows.append({
                        "book_id": w["book_id"],
                        "family_id": fam_id,
                        "template_id": cat,
                        "summary": summ,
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

    train_rows = build_split(train_books, triplets_per_cat=60)   # 7 * 60 * 3 = 1,260 balanced C/S/U rows
    dev_rows = build_split(sorted(dev_books), triplets_per_cat=15)  # 7 * 15 * 3 = 315 balanced C/S/U rows

    for fn, rows in [("train_csu.jsonl", train_rows), ("dev_csu.jsonl", dev_rows)]:
        with (OUT_DIR / fn).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"Built symmetric C/S/U dataset: train={len(train_rows)} (books={len(train_books)}), dev={len(dev_rows)} (books={len(dev_books)}, overlap=0)")


if __name__ == "__main__":
    main()
