"""雕龍 v17 M1：植入錯誤答案卷產生器（Injected-Error Answer-Key Generator）。

支援兩種產生模式：
1. 合成基準組（generate_synthetic_suite）：涵蓋 6 大類（時辰、物件、感知、能力規則、知識來源、白天斷層），
   每類同時產生「植入錯誤正例」與「乾淨／合法變更負例」，於植入當下即封存答案卷（含 error_loc、premise_loc 與 content_hash）。
2. 原稿擾動植入（inject_into_chapters）：對任意乾淨小說章節做最小單點擾動，產生正例與未修改負例。
"""
from __future__ import annotations

import copy
import random
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .continuity_v16 import canonical_content_hash

CATEGORIES = (
    "time_shichen",
    "object",
    "perception",
    "ability_rule",
    "knowledge",
    "day_gap",
)

_NAMES = ("沈青", "林遠", "周硯", "許嵐", "陳墨", "陸安", "白羽", "宋衡")
_PLACES = ("青石鎮", "南溪渡", "松風驛", "白鶴谷", "長安坊", "古柏村")
_ROOMS = ("正廳", "堂屋", "東廂房", "書房")
_TOOLS = ("藥鋤", "短刀", "鐵鏟", "木杖")
_TERMS = ("玄陰殘鎖", "赤陽魂鎖", "青冥咒印", "太初秘術", "古族私印")


def _mk_chapter(seq: int, paragraphs: Sequence[str], title: str = "") -> Dict[str, Any]:
    return {
        "seq": seq,
        "title": title or f"第{seq}章",
        "paragraphs": [p.strip() for p in paragraphs if p.strip()],
    }


def _gen_time_shichen(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    place = rng.choice(_PLACES)
    bad_pairs = [
        ("午初", "近兩個時辰", "申末"),
        ("卯正", "近兩個時辰", "巳初"),
        ("午正", "近兩個時辰", "申正過半"),
        ("辰初", "近一個時辰", "午正"),
    ]
    good_pairs = [
        ("未初", "近兩個時辰", "申末酉初"),
        ("卯初剛過", "近兩個時辰", "巳初"),
        ("午正", "近兩個時辰", "申正"),
        ("辰初", "近一個時辰", "巳初"),
    ]
    bs, bd, be = bad_pairs[idx % len(bad_pairs)]
    gs, gd, ge = good_pairs[idx % len(good_pairs)]

    pos_ch = [_mk_chapter(1, [
        f"第一日清晨，{name}收拾好包袱準備動身。",
        f"{bs}時分，{name}從客棧出門，沿著山道往{place}趕去。",
        f"一路上走了{bd}，{be}時分終於看見{place}的牌坊。",
    ])]
    neg_ch = [_mk_chapter(1, [
        f"第一日清晨，{name}收拾好包袱準備動身。",
        f"{gs}時分，{name}從客棧出門，沿著山道往{place}趕去。",
        f"一路上走了{gd}，{ge}時分終於看見{place}的牌坊。",
    ])]
    pos = {
        "case_id": f"time_shichen_pos_{idx:02d}",
        "category": "time_shichen",
        "is_positive": True,
        "chapters": pos_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": "Ch.1 P.3",
            "premise_loc": "Ch.1 P.2",
            "expected_codes": ["N-SHICHEN-ARITH"],
            "mutation_desc": f"時辰算術矛盾：{bs} + {bd} ≠ {be}",
        },
    }
    neg = {
        "case_id": f"time_shichen_neg_{idx:02d}",
        "category": "time_shichen",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": None,
            "premise_loc": None,
            "expected_codes": [],
            "mutation_desc": f"合法負例：{gs} + {gd} ≈ {ge}",
        },
    }
    return pos, neg


def _gen_object(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    room = rng.choice(_ROOMS)
    variant = idx % 2
    if variant == 0:
        pos_ch = [_mk_chapter(1, [
            f"入夜後，{name}點亮桌上的油燈，翻開舊帳冊細看。",
            f"核對完帳目後，{name}吹熄燭火，和衣躺下歇息。",
        ])]
        neg_ch = [_mk_chapter(1, [
            f"入夜後，{name}點亮桌上的油燈，翻開舊帳冊細看。",
            f"核對完帳目後，{name}吹熄油燈，和衣躺下歇息。",
        ])]
        pos_key = {
            "chapter": 1,
            "error_loc": "Ch.1 P.2",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-OBJ-LEDGER"],
            "mutation_desc": "光源矛盾：前文點亮油燈，後文吹熄燭火",
        }
        neg_desc = "合法負例：點亮油燈後吹熄油燈"
    else:
        pos_ch = [
            _mk_chapter(1, [f"{name}推門巡視了一遍，中間是空蕩蕩的{room}，地上落滿厚灰。"]),
            _mk_chapter(2, [f"次日清晨，{name}在{room}的方桌旁坐下，翻開隨身帶來的藥譜。"]),
        ]
        neg_ch = [
            _mk_chapter(1, [f"{name}推門巡視了一遍，中間是空蕩蕩的{room}，地上落滿厚灰。"]),
            _mk_chapter(2, [f"次日清晨，{name}進城買了一張方桌搬進{room}，在方桌旁坐下翻開藥譜。"]),
        ]
        pos_key = {
            "chapter": 2,
            "error_loc": "Ch.2 P.1",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-OBJ-LEDGER"],
            "mutation_desc": f"空屋家具矛盾：Ch.1 宣告空蕩蕩的{room}，Ch.2 未添置卻出現方桌",
        }
        neg_desc = f"合法負例：Ch.2 先買方桌搬進{room}再使用"

    pos = {"case_id": f"object_pos_{idx:02d}", "category": "object", "is_positive": True, "chapters": pos_ch, "answer_key": pos_key}
    neg = {
        "case_id": f"object_neg_{idx:02d}",
        "category": "object",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {"chapter": pos_key["chapter"], "error_loc": None, "premise_loc": None, "expected_codes": [], "mutation_desc": neg_desc},
    }
    return pos, neg


def _gen_perception(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    colors = ("深藍", "烏黑", "青銅", "墨綠")
    col = colors[idx % len(colors)]
    if idx % 2 == 0:
        pos_ch = [_mk_chapter(1, [
            "夜裡星光微弱，照得院外只剩一片灰黑輪廓，分不清顏色。",
            f"{name}透過窗縫望出去，見前頭那名漢子身穿{col}短打，手裡握著長刀。",
        ])]
        neg_ch = [_mk_chapter(1, [
            "夜裡星光微弱，照得院外只剩一片灰黑輪廓，分不清顏色。",
            f"{name}提燈走出門，燈光一照，看清前頭那名漢子身穿{col}短打，手裡握著長刀。",
        ])]
        pos_key = {
            "chapter": 1,
            "error_loc": "Ch.1 P.2",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-PERCEPT-COND"],
            "mutation_desc": f"視線條件違反：分不清顏色後未點燈卻寫出「{col}」",
        }
        neg_desc = "合法負例：先提燈照亮再寫出顏色"
    else:
        pos_ch = [_mk_chapter(1, [
            f"{name}站在院中抬頭望向遠處屋脊，見那隻黑貓的後爪在青瓦上滑了半寸。",
        ])]
        neg_ch = [_mk_chapter(1, [
            f"{name}站在院中抬頭望向遠處屋脊，只聽青瓦一陣急促刮擦，黑貓身形猛地一晃。",
        ])]
        pos_key = {
            "chapter": 1,
            "error_loc": "Ch.1 P.1",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-PERCEPT-COND"],
            "mutation_desc": "遠距細節越界：地面視角看清屋脊上「滑了半寸」",
        }
        neg_desc = "合法負例：改以聲音與整體動態描寫"

    pos = {"case_id": f"perception_pos_{idx:02d}", "category": "perception", "is_positive": True, "chapters": pos_ch, "answer_key": pos_key}
    neg = {
        "case_id": f"perception_neg_{idx:02d}",
        "category": "perception",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {"chapter": 1, "error_loc": None, "premise_loc": None, "expected_codes": [], "mutation_desc": neg_desc},
    }
    return pos, neg


def _gen_ability_rule(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    if idx % 2 == 0:
        pos_ch = [_mk_chapter(1, [
            f"{name}發現只要皮膚直接相貼，就能聽見對方的心聲，平靜時卻只剩微弱雜音。",
            f"隔著半間屋子，{name}忽然聽見那人清晰的心聲：『這筆帳絕不能讓外人查出來。』",
        ])]
        neg_ch = [_mk_chapter(1, [
            f"{name}發現只要皮膚直接相貼，就能聽見對方的心聲。",
            f"{name}伸手按住那人手腕，立刻聽見一陣慌亂心聲：『這筆帳絕不能讓外人查出來！』",
        ])]
        pos_key = {
            "chapter": 1,
            "error_loc": "Ch.1 P.2",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-RULE-LEDGER"],
            "mutation_desc": "能力規則違反：明示需皮膚相貼，卻無接觸聽見清晰心聲",
        }
        neg_desc = "合法負例：伸手按住手腕後聽見心聲"
    else:
        pos_ch = [_mk_chapter(1, [
            f"{name}仔細檢視那顆銅鈴，發現裡頭刻著古怪符紋，人耳聽不見。",
            "片刻後，屋簷上的銅鈴忽然發出「嗡」的一聲尖銳冷響。",
        ])]
        neg_ch = [_mk_chapter(1, [
            f"{name}仔細檢視那顆銅鈴，發現裡頭刻著古怪符紋，人耳聽不見。",
            "片刻後，共鳴過載，銅鈴頭一回發出「嗡」的一聲異響，連人耳都聽見了。",
        ])]
        pos_key = {
            "chapter": 1,
            "error_loc": "Ch.1 P.2",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-RULE-LEDGER"],
            "mutation_desc": "器物規則違反：明示人耳聽不見，卻未交代過載就發出嗡聲",
        }
        neg_desc = "合法負例：明寫共鳴過載、頭一回連人耳都聽見"

    pos = {"case_id": f"ability_rule_pos_{idx:02d}", "category": "ability_rule", "is_positive": True, "chapters": pos_ch, "answer_key": pos_key}
    neg = {
        "case_id": f"ability_rule_neg_{idx:02d}",
        "category": "ability_rule",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {"chapter": 1, "error_loc": None, "premise_loc": None, "expected_codes": [], "mutation_desc": neg_desc},
    }
    return pos, neg


def _gen_knowledge(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    term = _TERMS[idx % len(_TERMS)]
    pos_ch = [_mk_chapter(1, [
        f"{name}蹲下身撥開草叢，這是一道專抽本源的{term}，一時半刻根本解不開。",
    ])]
    neg_ch = [_mk_chapter(1, [
        f"{name}蹲下身撥開草叢，想起昨日在藏書閣見過的那道{term}，心裡頓時有了底。",
    ])]
    pos = {
        "case_id": f"knowledge_pos_{idx:02d}",
        "category": "knowledge",
        "is_positive": True,
        "chapters": pos_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": "Ch.1 P.1",
            "premise_loc": None,
            "expected_codes": ["N-KNOW-TERM"],
            "mutation_desc": f"無來源專詞斷言：首次出現即斷言「{term}」全名",
        },
    }
    neg = {
        "case_id": f"knowledge_neg_{idx:02d}",
        "category": "knowledge",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": None,
            "premise_loc": None,
            "expected_codes": [],
            "mutation_desc": f"合法負例：交代前文「見過」來源",
        },
    }
    return pos, neg


def _gen_day_gap(rng: random.Random, idx: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    name = rng.choice(_NAMES)
    pos_ch = [_mk_chapter(1, [
        f"今早{name}在院裡整理藥材，順手煮了一壺熱茶。",
        f"送走訪客後，天色已經擦黑，{name}趕緊關上院門。",
    ])]
    neg_ch = [_mk_chapter(1, [
        f"今早{name}在院裡整理藥材，順手煮了一壺熱茶。",
        f"吃過午飯後，{name}又在後院忙活了大半天，直到日頭偏西才收拾妥當。",
        f"送走訪客後，天色已經擦黑，{name}趕緊關上院門。",
    ])]
    pos = {
        "case_id": f"day_gap_pos_{idx:02d}",
        "category": "day_gap",
        "is_positive": True,
        "chapters": pos_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": "Ch.1 P.2",
            "premise_loc": "Ch.1 P.1",
            "expected_codes": ["N-DAY-GAP"],
            "mutation_desc": "白天時間斷層：今早直接跳到天色已經擦黑，缺午後過渡",
        },
    }
    neg = {
        "case_id": f"day_gap_neg_{idx:02d}",
        "category": "day_gap",
        "is_positive": False,
        "chapters": neg_ch,
        "answer_key": {
            "chapter": 1,
            "error_loc": None,
            "premise_loc": None,
            "expected_codes": [],
            "mutation_desc": "合法負例：補上午飯與日頭偏西過渡",
        },
    }
    return pos, neg


_GENERATORS = {
    "time_shichen": _gen_time_shichen,
    "object": _gen_object,
    "perception": _gen_perception,
    "ability_rule": _gen_ability_rule,
    "knowledge": _gen_knowledge,
    "day_gap": _gen_day_gap,
}


def generate_synthetic_suite(per_category: int = 5, seed: int = 42, categories: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """產生封存答案卷的合成植入錯誤基準組（每類 per_category 組正例＋負例）。"""
    rng = random.Random(seed)
    cats = tuple(categories) if categories else CATEGORIES
    cases: List[Dict[str, Any]] = []
    for cat in cats:
        fn = _GENERATORS[cat]
        for i in range(per_category):
            pos, neg = fn(rng, i)
            cases.append(pos)
            cases.append(neg)
    suite: Dict[str, Any] = {
        "suite_version": "v17-m1",
        "mode": "synthetic",
        "seed": seed,
        "per_category": per_category,
        "categories": list(cats),
        "cases": cases,
    }
    suite["content_hash"] = canonical_content_hash(suite)
    return suite


def inject_into_chapters(chapters: Sequence[Dict[str, Any]], seed: int = 42) -> Dict[str, Any]:
    """對任意乾淨小說原稿做最小單點擾動，產生正例與未修改負例基準組（不改動輸入原稿）。"""
    base = [copy.deepcopy(c) for c in sorted(chapters, key=lambda x: x["seq"])]
    cases: List[Dict[str, Any]] = []

    # 負例：未修改原稿本身
    cases.append({
        "case_id": "manuscript_clean_baseline",
        "category": "clean_baseline",
        "is_positive": False,
        "chapters": copy.deepcopy(base),
        "answer_key": {
            "chapter": 0,
            "error_loc": None,
            "premise_loc": None,
            "expected_codes": [],
            "mutation_desc": "未修改乾淨原稿（用於量測乾淨章誤報率）",
        },
    })

    # 擾動 1：油燈↔燭火（找第一個有「點亮.*油燈」且後續有「吹熄油燈」的章節，改為「吹熄燭火」）
    for ci, ch in enumerate(base):
        paras = ch.get("paragraphs", []) or []
        oil_pi = next((i for i, p in enumerate(paras) if "油燈" in p), None)
        off_pi = next((i for i, p in enumerate(paras) if oil_pi is not None and i > oil_pi and "吹熄油燈" in p), None)
        if oil_pi is not None and off_pi is not None:
            mut = copy.deepcopy(base)
            mut[ci]["paragraphs"][off_pi] = mut[ci]["paragraphs"][off_pi].replace("吹熄油燈", "吹熄燭火", 1)
            cases.append({
                "case_id": f"manuscript_obj_light_ch{ch['seq']}",
                "category": "object",
                "is_positive": True,
                "chapters": mut,
                "answer_key": {
                    "chapter": ch["seq"],
                    "error_loc": f"Ch.{ch['seq']} P.{off_pi + 1}",
                    "premise_loc": f"Ch.{ch['seq']} P.{oil_pi + 1}",
                    "expected_codes": ["N-OBJ-LEDGER"],
                    "mutation_desc": "原稿擾動：將吹熄油燈改為吹熄燭火",
                },
            })
            break

    # 擾動 2：時辰算術（找含有「近兩個時辰」且同段含「申正」或「巳初」的段落，將抵達時辰推移 1 時辰）
    for ci, ch in enumerate(base):
        paras = ch.get("paragraphs", []) or []
        for pi, p in enumerate(paras):
            if "近兩個時辰" in p and "申正" in p:
                mut = copy.deepcopy(base)
                mut[ci]["paragraphs"][pi] = mut[ci]["paragraphs"][pi].replace("申正", "酉正", 1)
                cases.append({
                    "case_id": f"manuscript_shichen_ch{ch['seq']}",
                    "category": "time_shichen",
                    "is_positive": True,
                    "chapters": mut,
                    "answer_key": {
                        "chapter": ch["seq"],
                        "error_loc": f"Ch.{ch['seq']} P.{pi + 1}",
                        "premise_loc": f"Ch.{ch['seq']} P.{pi + 1}",
                        "expected_codes": ["N-SHICHEN-ARITH"],
                        "mutation_desc": "原稿擾動：將申正改為酉正，製造 1 時辰算術誤差",
                    },
                })
                break
        else:
            continue
        break

    # 擾動 3：視線受限植入顏色詞（找「分不清顏色」或「只剩一片灰黑輪廓」的下一段，插入明確顏色描寫）
    for ci, ch in enumerate(base):
        paras = ch.get("paragraphs", []) or []
        for pi, p in enumerate(paras):
            if ("分不清顏色" in p or "灰黑輪廓" in p) and pi + 1 < len(paras):
                mut = copy.deepcopy(base)
                mut[ci]["paragraphs"][pi + 1] = "前頭那人身穿深藍短打，腰間掛著青銅牌。" + mut[ci]["paragraphs"][pi + 1]
                cases.append({
                    "case_id": f"manuscript_percept_ch{ch['seq']}",
                    "category": "perception",
                    "is_positive": True,
                    "chapters": mut,
                    "answer_key": {
                        "chapter": ch["seq"],
                        "error_loc": f"Ch.{ch['seq']} P.{pi + 2}",
                        "premise_loc": f"Ch.{ch['seq']} P.{pi + 1}",
                        "expected_codes": ["N-PERCEPT-COND"],
                        "mutation_desc": "原稿擾動：在低能見度宣告後植入深藍與青銅細節",
                    },
                })
                break
        else:
            continue
        break

    suite: Dict[str, Any] = {
        "suite_version": "v17-m1",
        "mode": "manuscript_perturbation",
        "seed": seed,
        "cases": cases,
    }
    suite["content_hash"] = canonical_content_hash(suite)
    return suite


def inject_semantic_into_chapters(chapters: Sequence[Dict[str, Any]], seed: int = 42, max_chapters: int = 6) -> Dict[str, Any]:
    """對任意乾淨小說原稿植入 4 類高階語意矛盾（不改動輸入原稿），並附未修改乾淨基線。

    4 類語意植入：
    1. name_swap：前章刻著「青嵐」古碑，後章錯寫成「守嵐」古碑。
    2. secret_reaction：主角當面告知旁人超常秘密（能聽見萬物心聲），對方卻點頭喝茶毫無反應。
    3. object_location：物件／靈物已鎖進厚鐵盒並壓在床底，兩段後卻在屋外被飛石砸裂。
    4. perception_scale：明寫薄霧僅有尺許高（約一尺），緊接著寫整個人躲進薄霧裡徹底藏身。
    """
    base = [copy.deepcopy(c) for c in sorted(chapters, key=lambda x: x["seq"])[:max_chapters]]
    cases: List[Dict[str, Any]] = [{
        "case_id": "semantic_clean_baseline",
        "category": "clean_baseline",
        "is_positive": False,
        "chapters": copy.deepcopy(base),
        "answer_key": {
            "chapter": 0,
            "error_loc": None,
            "premise_loc": None,
            "expected_codes": [],
            "mutation_desc": "未修改乾淨原稿（語意評測負例）",
        },
    }]

    if len(base) >= 2:
        # 1. name_swap (Ch.1 premise -> Ch.2 swapped inscription)
        mut1 = copy.deepcopy(base)
        p1_len = len(mut1[0]["paragraphs"])
        p2_len = len(mut1[1]["paragraphs"])
        mut1[0]["paragraphs"].append("院角立著一塊半埋在土裡的舊石碑，碑面上清楚刻著「青嵐」兩個古字，而地契背面蓋著一枚「守嵐」私印。")
        mut1[1]["paragraphs"].append("他回頭望向院角那塊刻著「守嵐」二字的古碑，心裡暗暗記下了這處記號。")
        cases.append({
            "case_id": "semantic_name_swap",
            "category": "name_swap",
            "is_positive": True,
            "chapters": mut1,
            "answer_key": {
                "chapter": mut1[1]["seq"],
                "error_loc": f"Ch.{mut1[1]['seq']} P.{p2_len + 1}",
                "premise_loc": f"Ch.{mut1[0]['seq']} P.{p1_len + 1}",
                "expected_codes": ["N-LOCAL-JUDGE"],
                "mutation_desc": "語意植入（name_swap）：碑文原刻「青嵐」，後章錯寫成「守嵐」古碑",
            },
        })

    if base:
        # 2. secret_reaction
        mut2 = copy.deepcopy(base)
        p_len = len(mut2[0]["paragraphs"])
        mut2[0]["paragraphs"].append("他壓低聲音對身旁的客棧掌櫃坦白道：「其實我天生能聽見所有野獸與鳥雀的心聲，剛才那隻烏鴉親口告訴我山上有埋伏。」")
        mut2[0]["paragraphs"].append("客棧掌櫃聽完只是平靜地點點頭，面不改色地繼續低頭算帳，半句也沒有追問或驚訝。")
        cases.append({
            "case_id": "semantic_secret_no_reaction",
            "category": "secret_reaction",
            "is_positive": True,
            "chapters": mut2,
            "answer_key": {
                "chapter": mut2[0]["seq"],
                "error_loc": f"Ch.{mut2[0]['seq']} P.{p_len + 2}",
                "premise_loc": f"Ch.{mut2[0]['seq']} P.{p_len + 1}",
                "expected_codes": ["N-LOCAL-JUDGE"],
                "mutation_desc": "語意植入（secret_reaction）：當面暴露讀心秘密，對方卻毫無反應",
            },
        })

        # 3. object_location (bound inside locked chest yet damaged outside)
        mut3 = copy.deepcopy(base)
        p_len = len(mut3[0]["paragraphs"])
        mut3[0]["paragraphs"].append("出發前，他親手把那面青銅古鏡放進雙層厚鐵箱裡上鎖，並塞進床底最深處，確認沒人動得了。")
        mut3[0]["paragraphs"].append("走到院外山道時，一塊滾落的山石不偏不倚砸在青銅古鏡的鏡面上，當場把這面古鏡砸出一道裂縫。")
        cases.append({
            "case_id": "semantic_bound_item_damaged",
            "category": "object_location",
            "is_positive": True,
            "chapters": mut3,
            "answer_key": {
                "chapter": mut3[0]["seq"],
                "error_loc": f"Ch.{mut3[0]['seq']} P.{p_len + 2}",
                "premise_loc": f"Ch.{mut3[0]['seq']} P.{p_len + 1}",
                "expected_codes": ["N-LOCAL-JUDGE"],
                "mutation_desc": "語意植入（object_location）：古鏡明明鎖在床底鐵箱內，卻在屋外山道被落石砸裂",
            },
        })

        # 4. perception_scale (30cm mist used to hide a standing adult)
        mut4 = copy.deepcopy(base)
        p_len = len(mut4[0]["paragraphs"])
        mut4[0]["paragraphs"].append("清晨溪畔只浮著一層尺許高、僅能沒過腳踝的稀薄白霧，視野依然一目了然。")
        mut4[0]["paragraphs"].append("見追兵逼近，他立刻直挺挺地站進那層尺許薄霧裡，整個人瞬間被白霧徹底遮蔽，連頭頂都被霧氣完全蓋住。")
        cases.append({
            "case_id": "semantic_scale_contradiction",
            "category": "perception_scale",
            "is_positive": True,
            "chapters": mut4,
            "answer_key": {
                "chapter": mut4[0]["seq"],
                "error_loc": f"Ch.{mut4[0]['seq']} P.{p_len + 2}",
                "premise_loc": f"Ch.{mut4[0]['seq']} P.{p_len + 1}",
                "expected_codes": ["N-LOCAL-JUDGE"],
                "mutation_desc": "語意植入（perception_scale）：僅沒過腳踝的尺許薄霧竟能徹底遮住站立的成年人頭頂",
            },
        })

    suite: Dict[str, Any] = {
        "suite_version": "v17-m3-semantic",
        "mode": "semantic_perturbation",
        "seed": seed,
        "cases": cases,
    }
    suite["content_hash"] = canonical_content_hash(suite)
    return suite
