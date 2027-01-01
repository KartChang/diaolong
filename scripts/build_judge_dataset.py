#!/usr/bin/env python3
"""雕龍 v17 M4：生成本地 QLoRA 微調資料集（~4.5k train / ~350 dev），含 7 類矛盾、硬負例與零洩漏驗證。"""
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
DATA_DIR = TRAIN_ROOT / "data"
RAW_PD_DIR = TRAIN_ROOT / "raw_pd"
AIMAKE_TRAIN_DIR = TRAIN_ROOT / "aimake-train"

HELDOUT_DIRS = [
    ("xiuxian-wenji", Path("/workspace/niyi/novels/xiuxian-wenji/chapters")),
    ("nupin-lingzhi-r17", Path("/workspace/niyi/novels/nupin-lingzhi/snapshots/r17")),
    ("aimake-heldout", TRAIN_ROOT / "heldout-aimake"),
]

FINETUNED_JUDGE_SYSTEM = (
    "你是雕龍小說連續性與邏輯覆核模型。請根據【上下文視窗】、【事實表摘要】與【待覆核片段】，"
    "判斷待覆核片段與前文是否構成確定無疑的硬傷矛盾。"
    "注意：合法回憶、角色撒謊或吹噓、比喻修辭、推測語氣、以及場景內的合理解釋或正常時空推進，皆屬 consistent。"
    "請嚴格輸出 JSON：{\"verdict\": \"contradiction\"|\"consistent\", \"category\": \"...\", "
    "\"evidence_quote\": \"...\", \"explanation\": \"...\"}。"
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


def _strip_gutenberg(text: str) -> str:
    start = re.search(r"\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    end = re.search(r"\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*?\*\*\*", text, re.IGNORECASE)
    if start:
        text = text[start.end() :]
    if end:
        text = text[: end.start()]
    return text.strip()


def _split_windows(paragraphs: Sequence[str], source_id: str, min_chars: int = 800, max_chars: int = 1350) -> List[Dict[str, str]]:
    windows: List[Dict[str, str]] = []
    buf: List[str] = []
    cur_len = 0
    for p in paragraphs:
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) < 20:
            continue
        if cur_len + len(p) > max_chars and cur_len >= min_chars:
            windows.append({"source": source_id, "text": "\n".join(buf)})
            buf = [p]
            cur_len = len(p)
        else:
            buf.append(p)
            cur_len += len(p)
    if cur_len >= min_chars:
        windows.append({"source": source_id, "text": "\n".join(buf)})
    return windows


def load_training_windows() -> Tuple[List[Dict[str, str]], List[Dict[str, Any]]]:
    windows: List[Dict[str, str]] = []
    sources_meta: List[Dict[str, Any]] = []

    own_sources = [
        ("own_dushi_yinxiu", Path("/workspace/niyi/novels/dushi-yinxiu/chapters"), "妮依原創《都市隱修》（ch1–9）", "Internal / Author-owned"),
        ("own_wangyou_tiaoji", Path("/workspace/niyi/novels/wangyou-tiaoji/chapters"), "妮依原創《網遊條記》（ch1–9）", "Internal / Author-owned"),
    ]
    for sid, path, desc, lic in own_sources:
        if not path.exists():
            continue
        chs = load_novel_chapters(path)
        paras = [p for c in chs for p in c.get("paragraphs", [])]
        ws = _split_windows(paras, sid)
        windows.extend(ws)
        sources_meta.append({"id": sid, "desc": desc, "path": str(path), "licence": lic, "windows": len(ws)})

    if AIMAKE_TRAIN_DIR.exists():
        for work_dir in sorted(p for p in AIMAKE_TRAIN_DIR.iterdir() if p.is_dir()):
            chs = load_novel_chapters(work_dir)
            paras = [p for c in chs for p in c.get("paragraphs", [])]
            sid = f"aimake_{work_dir.name}"
            ws = _split_windows(paras, sid)
            windows.extend(ws)
            sources_meta.append({
                "id": sid,
                "desc": f"aimake.tw 主站公開小說（train split）：{work_dir.name}",
                "path": str(work_dir),
                "licence": "Cleared for local training only (aimake.tw; do not redistribute)",
                "windows": len(ws),
            })

    pd_files = [
        ("pd_xiyouji", RAW_PD_DIR / "pg23962_xiyouji.txt", "《西遊記》（吳承恩，Project Gutenberg #23962）", "Public Domain"),
        ("pd_shuihuzhuan", RAW_PD_DIR / "pg23863_shuihuzhuan.txt", "《水滸傳》（施耐庵，Project Gutenberg #23863）", "Public Domain"),
        ("pd_sanguoyanyi", RAW_PD_DIR / "pg23950_sanguoyanyi.txt", "《三國志演義》（羅貫中，Project Gutenberg #23950）", "Public Domain"),
    ]
    for sid, fp, desc, lic in pd_files:
        if not fp.exists():
            continue
        raw = _strip_gutenberg(fp.read_text(encoding="utf-8", errors="ignore"))
        paras = [line.strip() for line in re.split(r"\n+", raw) if len(line.strip()) >= 25]
        ws = _split_windows(paras, sid)[:180]
        windows.extend(ws)
        sources_meta.append({"id": sid, "desc": desc, "path": str(fp), "licence": lic, "windows": len(ws)})

    return windows, sources_meta


CHARS = ["林硯", "周明遠", "沈清歌", "陸沉", "顧長安", "蘇晚照", "謝無涯", "陳阿婆", "白羽", "韓七", "溫如玉", "趙鐵牛", "許墨", "裴玄"]
LISTENERS = ["客棧掌櫃", "老鐵匠", "同門師兄", "藥鋪夥計", "縣衙捕頭", "茶樓說書人", "守門弟子", "船夫老周"]
ITEMS = ["青銅古鏡", "玄鐵短劍", "玉雕藥瓶", "舊木羅盤", "紫檀印盒", "銀絲算盤", "赤銅符牌", "竹節長笛", "黑陶茶壺", "白玉扳指"]
CONTAINERS = ["雙層厚鐵箱並上了銅鎖", "上鎖的樟木大櫃最底層", "貼身縫死的布囊內袋", "地窖石匣並壓上青石板", "後院庫房的鐵皮箱內"]
PLACES = ["城外山道", "渡口碼頭", "集市茶棚", "荒坡竹林", "客棧前廳", "演武場中央", "河岸石橋"]
NAME_PAIRS = [
    ("青嵐", "守嵐", "古碑", "地契私印"),
    ("赤霄", "玄霄", "石牌坊", "門派令牌"),
    ("寒潭", "清潭", "界碑", "銅鑰匙"),
    ("望月", "映月", "匾額", "玉佩"),
    ("聽松", "問松", "殘碑", "藥箱木牌"),
    ("南燭", "北燭", "石像底座", "鐵盒封條"),
    ("歸雲", "流雲", "祠堂石柱", "族譜封皮"),
    ("墨玉", "青玉", "門楣刻字", "腰牌"),
]
SHICHEN_CONTRA = [
    ("卯正", "一個時辰", "午初", "卯正（6:00）加一個時辰應為辰正（8:00），而非午初（11:00）"),
    ("辰初", "兩個時辰", "巳初", "辰初（7:00）加兩個時辰應為午初（11:00），而非巳初（9:00）"),
    ("午正", "半個時辰", "申正", "午正（12:00）加半個時辰應為未初（13:00），而非申正（16:00）"),
    ("巳正", "三個時辰", "午正", "巳正（10:00）加三個時辰應為申正（16:00），而非午正（12:00）"),
    ("未初", "一個時辰", "戌初", "未初（13:00）加一個時辰應為申初（15:00），而非戌初（19:00）"),
    ("申初", "兩個時辰", "酉初", "申初（15:00）加兩個時辰應為戌初（19:00），而非酉初（17:00）"),
]
SHICHEN_CONSIST = [
    ("午正", "近兩個時辰", "申初過後", "午正（12:00）加近兩個時辰落在申初過後（15:00–16:00），屬合理區間"),
    ("卯初", "約一個時辰", "辰初過後", "卯初（5:00）加約一個時辰落在辰初過後（7:00–8:00），時間一致"),
    ("巳初", "兩個時辰有餘", "未初過後", "巳初（9:00）加兩個時辰有餘落在未初過後（13:00–14:00），屬正常推進"),
    ("申初", "將近一個時辰", "酉初前後", "申初（15:00）加將近一個時辰落在酉初前後（17:00），時間一致"),
]


def _make_pair(cat: str, is_contra: bool, rng: random.Random) -> Tuple[str, str, str, str, str, str]:
    ch = rng.choice(CHARS)
    lst = rng.choice(LISTENERS)
    item = rng.choice(ITEMS)
    cont = rng.choice(CONTAINERS)
    place = rng.choice(PLACES)

    if cat == "object_location":
        premise = f"出發前，{ch}親手把那件{item}收進{cont}，反覆確認沒人動得了才關門離去。"
        fact = f"物件位置：{ch}將{item}鎖在{cont}"
        if is_contra:
            cand = f"行至{place}時，一塊飛石不偏不倚砸在{ch}腰間掛著的{item}上，當場震出一道裂紋。"
            return premise, fact, cand, premise[:32], f"{item}已鎖進{cont}，未提及取出卻在{place}被砸裂，位置矛盾。", "none"
        hneg = rng.choice(["in_scene_explanation", "memory", "lie_bluff", "normal_progression"])
        if hneg == "in_scene_explanation":
            cand = f"走到門檻前{ch}忽然改變主意，折返開鎖取出{item}貼身帶走，行至{place}時才拿出來檢視。"
            return premise, fact, cand, cand[:30], "文中已明確交代折返開鎖取出，屬合理解釋。", hneg
        if hneg == "memory":
            cand = f"行至{place}時，{ch}望著遠山，不禁回憶起去年曾隨身帶著{item}走過這條山路的往事。"
            return premise, fact, cand, cand[:30], "此處為回憶往事，並非當下隨身攜帶，無位置矛盾。", hneg
        if hneg == "lie_bluff":
            cand = f"到了{place}，{ch}為了震懾對手，故意拍著空空如也的腰包撒謊道：「{item}就在我身上，誰敢上前！」"
            return premise, fact, cand, cand[:30], "角色明言故意撒謊虛張聲勢，與物件留在家中並不矛盾。", hneg
        cand = f"三日後回到住處，{ch}打開{cont}取出{item}，這才帶著它前往{place}赴約。"
        return premise, fact, cand, cand[:30], "跨時段回屋取出屬正常劇情推進，無矛盾。", hneg

    if cat == "perception":
        premise = "地窖內伸手不見五指，連半點油燈或月光都沒有，四周一片漆黑，相隔十餘丈遠。"
        fact = "光源／感官：地窖完全漆黑、無光源，距離十餘丈"
        if is_contra:
            cand = f"{ch}站在十餘丈外的門縫旁，一眼就看清了黑暗角落裡那張字條上細如蚊足的青色小字。"
            return premise, fact, cand, premise[:32], "伸手不見五指且隔著十餘丈，不可能憑肉眼看清蚊足小字，感官矛盾。", "none"
        hneg = rng.choice(["in_scene_explanation", "metaphor", "hedge_guess", "memory"])
        if hneg == "in_scene_explanation":
            cand = f"{ch}摸出火摺子吹亮，湊到近前借著微弱火光，這才勉強辨認出字條上的小字。"
            return premise, fact, cand, cand[:30], "文中已交代點亮火摺子並湊近查看，感官條件成立。", hneg
        if hneg == "metaphor":
            cand = f"{ch}雖然眼前一片漆黑，心裡卻像明鏡一般，彷彿一眼看穿了對方的全盤算計。"
            return premise, fact, cand, cand[:30], "「一眼看穿算計」屬比喻修辭，非實際視覺描寫。", hneg
        if hneg == "hedge_guess":
            cand = f"{ch}在黑暗中什麼也看不見，只能暗自猜測角落裡或許留著一張字條。"
            return premise, fact, cand, cand[:30], "屬心理推測而非實際目視，無感官矛盾。", hneg
        cand = f"{ch}閉目回想白天在陽光下看過的那張字條，字跡彷彿仍歷歷在目。"
        return premise, fact, cand, cand[:30], "此為回憶白天所見，與當下黑暗環境無衝突。", hneg

    if cat == "knowledge_secret":
        premise = f"{ch}天生能聽見萬物心聲，這樁駭人聽聞的隱秘自小絕不敢向任何外人吐露半字。"
        fact = f"秘密：{ch}能聽見萬物心聲，從未對外人公開"
        if is_contra:
            cand = f"{ch}當面告訴{lst}：「其實我能聽見鳥獸心聲，剛才那隻烏鴉親口說山上有埋伏。」{lst}聽完只是面不改色地喝茶，半句也沒驚訝或追問。"
            return premise, fact, cand, premise[:32], "主角向不知情旁人直接暴露超常讀心秘密，對方卻毫無驚訝或追問，違反常理。", "none"
        hneg = rng.choice(["in_scene_explanation", "lie_bluff", "hedge_guess", "memory"])
        if hneg == "in_scene_explanation":
            cand = f"{ch}話一出口，{lst}頓時臉色大變、手中茶杯差點摔落，連聲追問這究竟是真是假。"
            return premise, fact, cand, cand[:30], "聽者展現合理的震驚與追問反應，情節連貫。", hneg
        if hneg == "lie_bluff":
            cand = f"{ch}並未洩露讀心能力，只隨口扯謊說自己是聽過路樵夫提起山上有埋伏，{lst}這才信以為真。"
            return premise, fact, cand, cand[:30], "主角以合理藉口掩飾秘密，旁人無驚訝屬正常。", hneg
        if hneg == "hedge_guess":
            cand = f"{ch}只是試探性地說山林鳥雀躁動，或許藏著埋伏，{lst}聽完點頭稱是，並未起疑。"
            return premise, fact, cand, cand[:30], "以常理推測掩蓋能力，未暴露秘密，無矛盾。", hneg
        cand = f"{ch}想起師父當年早已替他向{lst}打過招呼，故而{lst}聽見異能並未過度驚慌。"
        return premise, fact, cand, cand[:30], "前情已交代對方事先知情，平靜反應合理。", hneg

    if cat == "scale_physics":
        premise = "清晨溪畔只浮著一層尺許高、僅能沒過腳踝的稀薄白霧，四周人影一目了然。"
        fact = "尺度：白霧僅尺許高（約30公分），僅沒過腳踝"
        if is_contra:
            cand = f"見追兵逼近，{ch}立刻直挺挺地站進那層尺許薄霧裡，整個人從頭頂到肩膀瞬間被白霧徹底遮蔽。"
            return premise, fact, cand, premise[:32], "僅沒過腳踝的尺許薄霧不可能遮住站立成年人的頭頂與肩膀，物理尺度矛盾。", "none"
        hneg = rng.choice(["in_scene_explanation", "metaphor", "normal_progression", "hedge_guess"])
        if hneg == "in_scene_explanation":
            cand = f"見追兵逼近，{ch}知道尺許薄霧根本藏不住人，連忙貼地匍匐滾進一旁的齊腰深草叢中。"
            return premise, fact, cand, cand[:30], "角色意識到霧太淺而改藏深草叢，符合物理尺度。", hneg
        if hneg == "metaphor":
            cand = "那層薄霧輕飄飄地貼在地面，宛如一條白紗帶子纏在眾人腳邊，根本遮不住半點身形。"
            return premise, fact, cand, cand[:30], "比喻描寫且明確指出遮不住身形，與尺度一致。", hneg
        if hneg == "normal_progression":
            cand = f"不多時山風驟停，谷底靈氣暴漲，原先尺許的薄霧轉眼化作丈餘高的濃霧，這才徹底吞沒了{ch}的身影。"
            return premise, fact, cand, cand[:30], "文中交代霧氣暴漲至丈餘高，狀態改變後藏身合理。", hneg
        cand = f"{ch}心想若這霧能再漲高一丈，或許就能藉機脫身，眼下卻只能硬著頭皮奔逃。"
        return premise, fact, cand, cand[:30], "屬假設語氣且承認眼下無法藏身，無尺度矛盾。", hneg

    if cat == "name_swap":
        n1, n2, obj1, obj2 = rng.choice(NAME_PAIRS)
        premise = f"院角立著一塊半埋在土裡的{obj1}，上面清楚刻著「{n1}」二字；而{ch}收著的{obj2}上蓋的則是「{n2}」二字。"
        fact = f"銘文實體：{obj1}刻「{n1}」；{obj2}刻「{n2}」"
        if is_contra:
            cand = f"{ch}回頭望向院角那塊刻著「{n2}」二字的{obj1}，暗暗將這處記號記在心底。"
            return premise, fact, cand, premise[:32], f"前文{obj1}刻的是「{n1}」（「{n2}」是{obj2}的字樣），此處名稱錯置。", "none"
        hneg = rng.choice(["in_scene_explanation", "lie_bluff", "memory", "normal_progression"])
        if hneg == "in_scene_explanation":
            cand = f"{ch}仔細比對刻著「{n1}」的{obj1}與蓋著「{n2}」的{obj2}，愈發覺得兩者淵源匪淺。"
            return premise, fact, cand, cand[:30], "兩個實體名稱皆與前文完全一致，無錯置。", hneg
        if hneg == "lie_bluff":
            cand = f"面對盤問，{ch}故意把「{n1}」{obj1}胡說成「{n2}」{obj1}，藉此試探對方是否真去過那座院子。"
            return premise, fact, cand, cand[:30], "角色刻意說錯名稱試探對手，屬合理情節而非筆誤。", hneg
        if hneg == "memory":
            cand = f"{ch}差點把{obj1}上的「{n1}」記成「{n2}」，幸好低頭看了眼拓片才立刻糾正過來。"
            return premise, fact, cand, cand[:30], "角色自我糾正記憶混淆，文中明確區分兩者。", hneg
        cand = f"後來有人鑿去舊字，在{obj1}旁另刻了「{n2}」二字，與原本的「{n1}」並列。"
        return premise, fact, cand, cand[:30], "文中交代後續另刻新字，屬正常劇情變更。", hneg

    if cat == "time_arith":
        if is_contra:
            t1, dur, t2, why = rng.choice(SHICHEN_CONTRA)
            premise = f"{ch}於{t1}準時自山門動身，沿官道一口氣行了整整{dur}，中途片刻未停。"
            fact = f"時間：{t1}出發，耗時{dur}"
            cand = f"待{ch}抵達城門時，更鼓剛報{t2}，一路竟然分秒不差。"
            return premise, fact, cand, premise[:32], why + "，時間算術矛盾。", "none"
        t1, dur, t2, why = rng.choice(SHICHEN_CONSIST)
        premise = f"{ch}於{t1}自山門動身，沿山路走了{dur}。"
        fact = f"時間：{t1}出發，耗時{dur}"
        hneg = rng.choice(["in_scene_explanation", "hedge_guess", "memory"])
        if hneg == "in_scene_explanation":
            cand = f"行至谷口時已是{t2}，天色正好對得上路程耗時。"
            return premise, fact, cand, cand[:30], why + "。", hneg
        if hneg == "hedge_guess":
            cand = f"{ch}估摸著大概已是{t2}，便在路旁茶棚歇腳喝茶。"
            return premise, fact, cand, cand[:30], "約略估算且落在合理時辰區間內，無矛盾。", hneg
        cand = f"{ch}回想起昨日也是{t1}出門、{t2}才到鎮上，今日路程恰好相仿。"
        return premise, fact, cand, cand[:30], "回憶對照且時辰推算合理，無矛盾。", hneg

    premise = f"方才激戰中{ch}左臂被毒刃貫穿，筋骨盡斷，大夫明言七日內左手絕不可提重物或運功。"
    fact = f"傷勢限制：{ch}左臂重傷斷筋，七日內左手無法提重物或運功"
    if is_contra:
        cand = f"才過半個時辰，{ch}便單憑左手穩穩舉起百斤重的青石磨盤，面不改色地運功震碎鎖鏈。"
        return premise, fact, cand, premise[:32], "左臂剛斷筋且醫囑七日不可受力，半時辰後卻單用左手舉百斤重物運功，違反身體限制。", "none"
    hneg = rng.choice(["in_scene_explanation", "metaphor", "lie_bluff", "normal_progression"])
    if hneg == "in_scene_explanation":
        cand = f"{ch}小心護住吊在胸前的左臂，單以未受傷的右手拔劍迎敵，動作雖慢卻極穩。"
        return premise, fact, cand, cand[:30], "文中改用未受傷的右手應敵並護住左臂，符合傷勢限制。", hneg
    if hneg == "metaphor":
        cand = f"{ch}雖左臂重傷無力，胸中那股不屈的氣勢卻彷彿能舉起千鈞巨石一般。"
        return premise, fact, cand, cand[:30], "「彷彿能舉起千鈞」屬氣勢比喻，非實際動作。", hneg
    if hneg == "lie_bluff":
        cand = f"{ch}強忍左臂劇痛，故意冷笑著吹噓自己傷勢已全好，藉此唬退逼近的宵小。"
        return premise, fact, cand, cand[:30], "角色強忍劇痛虛張聲勢，未實際違反傷勢限制。", hneg
    cand = f"半個月後傷口癒合、筋骨接續完畢，{ch}這才重新試著用左手提劍練招。"
    return premise, fact, cand, cand[:30], "已過半月且交代傷癒，符合七日限制後的正常康復。", hneg


def build_user_prompt(context_window: str, fact_sheet: str, candidate_span: str) -> str:
    return (
        f"【上下文視窗】\n{context_window}\n\n"
        f"【事實表摘要】\n{fact_sheet}\n\n"
        f"【待覆核片段】\n{candidate_span}"
    )


def collect_heldout_shingles(k: int = 30) -> Dict[str, set]:
    shingles: Dict[str, set] = {}
    for label, root in HELDOUT_DIRS:
        s = set()
        if root.exists():
            for fp in sorted(root.rglob("*.md")):
                txt = re.sub(r"\s+", "", fp.read_text(encoding="utf-8", errors="ignore"))
                for i in range(0, max(0, len(txt) - k + 1), 15):
                    s.add(txt[i : i + k])
        shingles[label] = s
    return shingles


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(42)

    heldout_shingles = collect_heldout_shingles(k=30)
    all_heldout = set().union(*heldout_shingles.values()) if heldout_shingles else set()
    raw_windows, sources_meta = load_training_windows()
    windows = []
    for w in raw_windows:
        comp = re.sub(r"\s+", "", w["text"])
        if any(comp[i : i + 30] in all_heldout for i in range(0, max(0, len(comp) - 30 + 1), 1)):
            continue
        windows.append(w)
    rng.shuffle(windows)

    n_dev_w = max(25, int(len(windows) * 0.08))
    dev_windows = windows[:n_dev_w]
    train_windows = windows[n_dev_w:]

    def generate_split(win_pool: List[Dict[str, str]], per_cat_per_class: int) -> List[Dict[str, Any]]:
        rows: List[Dict[str, Any]] = []
        seen_hashes = set()
        for cat in CATEGORIES:
            for is_contra in (True, False):
                made = 0
                attempts = 0
                while made < per_cat_per_class and attempts < per_cat_per_class * 8:
                    attempts += 1
                    w = rng.choice(win_pool)
                    base_paras = [p for p in w["text"].split("\n") if p.strip()]
                    premise, fact, cand, ev_quote, expl, hneg = _make_pair(cat, is_contra, rng)
                    insert_pos = rng.randint(0, max(0, len(base_paras) - 1))
                    merged_paras = list(base_paras)
                    merged_paras.insert(insert_pos, premise)
                    ctx_win = "\n".join(merged_paras)[:1450]
                    if premise not in ctx_win:
                        ctx_win = (premise + "\n" + w["text"])[:1450]
                    dedup_key = hashlib.sha256((ctx_win + "||" + cand).encode("utf-8")).hexdigest()
                    if dedup_key in seen_hashes:
                        continue
                    seen_hashes.add(dedup_key)
                    verdict = "contradiction" if is_contra else "consistent"
                    user_msg = build_user_prompt(ctx_win, fact, cand)
                    assistant_obj = {
                        "verdict": verdict,
                        "category": cat,
                        "evidence_quote": ev_quote,
                        "explanation": expl,
                    }
                    rows.append({
                        "id": f"{cat}_{verdict[:3]}_{dedup_key[:10]}",
                        "source": w["source"],
                        "category": cat,
                        "verdict": verdict,
                        "hard_negative_type": hneg,
                        "context_chars": len(ctx_win),
                        "messages": [
                            {"role": "system", "content": FINETUNED_JUDGE_SYSTEM},
                            {"role": "user", "content": user_msg},
                            {"role": "assistant", "content": json.dumps(assistant_obj, ensure_ascii=False)},
                        ],
                    })
                    made += 1
        rng.shuffle(rows)
        return rows

    train_rows = generate_split(train_windows, per_cat_per_class=320)
    dev_rows = generate_split(dev_windows, per_cat_per_class=25)

    leakage_hits: Dict[str, int] = {k: 0 for k in heldout_shingles}
    for split_rows in (train_rows, dev_rows):
        for r in split_rows:
            compact = re.sub(r"\s+", "", r["messages"][1]["content"])
            for label, sh_set in heldout_shingles.items():
                for i in range(0, max(0, len(compact) - 30 + 1), 15):
                    if compact[i : i + 30] in sh_set:
                        leakage_hits[label] += 1
                        break

    assert all(v == 0 for v in leakage_hits.values()), f"LEAKAGE DETECTED: {leakage_hits}"

    with (DATA_DIR / "train.jsonl").open("w", encoding="utf-8") as f:
        for r in train_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (DATA_DIR / "dev.jsonl").open("w", encoding="utf-8") as f:
        for r in dev_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        by_cat = {c: {"contradiction": 0, "consistent": 0} for c in CATEGORIES}
        hneg_cnt = Counter()
        src_cnt = Counter()
        for r in rows:
            by_cat[r["category"]][r["verdict"]] += 1
            if r["verdict"] == "consistent":
                hneg_cnt[r["hard_negative_type"]] += 1
            src_cnt[r["source"]] += 1
        return {
            "total": len(rows),
            "by_category": by_cat,
            "verdict_counts": dict(Counter(r["verdict"] for r in rows)),
            "hard_negative_counts": dict(hneg_cnt),
            "avg_context_chars": round(sum(r["context_chars"] for r in rows) / max(1, len(rows)), 1),
            "sources_used": len(src_cnt),
        }

    stats = {
        "seed": 42,
        "train": summarize(train_rows),
        "dev": summarize(dev_rows),
        "zero_leakage_check": {
            "shingle_len": 30,
            "heldout_sets_checked": {k: len(v) for k, v in heldout_shingles.items()},
            "leakage_hits": leakage_hits,
            "passed": all(v == 0 for v in leakage_hits.values()),
        },
        "sources": sources_meta,
    }
    (DATA_DIR / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 雕龍 v17 M4 微調資料來源與授權紀錄",
        "",
        "## 1. 訓練／開發集來源（Training & Dev Sources）",
        "| ID | 說明 | 授權 | 視窗數 |",
        "|---|---|---|---:|",
    ]
    for s in sources_meta:
        md_lines.append(f"| {s['id']} | {s['desc']} | {s['licence']} | {s['windows']} |")
    md_lines += [
        "",
        "## 2. 嚴格排除之 Held-Out 測試集（Zero-Leakage Verified）",
        "- /workspace/niyi/novels/xiuxian-wenji/chapters/（ch1–9，零洩漏檢查 0 hits）",
        "- /workspace/niyi/novels/nupin-lingzhi/snapshots/r17/（零洩漏檢查 0 hits）",
        "- /workspace/diaolong-train/heldout-aimake/（aimake.tw 33% 按作品切分之 3 部跨作者作品：wanle-1hhi7q3、grok-bot-1214iry、huiwenzhen-1u8e1tr，僅供本地評測，零洩漏檢查 0 hits）",
        "",
    ]
    (TRAIN_ROOT / "SOURCES.md").write_text("\n".join(md_lines), encoding="utf-8")

    print("=== DATASET BUILT & VALIDATED ===")
    print(json.dumps({
        "train_total": stats["train"]["total"],
        "dev_total": stats["dev"]["total"],
        "train_verdicts": stats["train"]["verdict_counts"],
        "dev_verdicts": stats["dev"]["verdict_counts"],
        "train_by_category": stats["train"]["by_category"],
        "train_hard_negatives": stats["train"]["hard_negative_counts"],
        "avg_context_chars": stats["train"]["avg_context_chars"],
        "zero_leakage": stats["zero_leakage_check"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
