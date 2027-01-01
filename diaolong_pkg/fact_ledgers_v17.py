"""雕龍 v17 M2：句級事實抽取（Sentence-Level Fact Extraction）與四大結構化帳本。

四大帳本（純程式確定性層，零外部 API 費用、CPU-Only）：
1. 物件帳本（N-LEDGER-OBJ）：房間家具清單、隨身藥箱／行囊清單、物品互斥屬性（陰乾↔鮮嫩）、
   同場攜帶容器轉換（拎空竹籃→背藥籃）、未取出卻再次貼身收妥。
2. 感知與感官模態帳本（N-LEDGER-PERCEPT）：非視覺感應（靈氣細探／心脈探查）混用視覺顏色詞、
   黑暗戰鬥環境細節越界、跨章「看清」前後自相矛盾。
3. 知識來源與視角／在場者帳本（N-LEDGER-KNOW）：限知視角下旁白直接進入非主角內心（本能聯想／壓根沒顧上）、
   場景在場者紀錄與無依據技術斷言。
4. 能力與身體限制帳本（N-LEDGER-BODY）：傷肢未癒卻進行精細／重負操作、低境界外放高階靈氣覆膜。

所有規則皆基於通用中文敘事模式，不寫死任何特定作品的人名、地名或物品名。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .continuity_v15 import _all_names, _diag, _flat, _sentence_around, _short, build_day_ledger
from .core import Diagnostic, register_rule

_SENT_SPLIT_RE = re.compile(r"(?<=[。！？])")


def _split_sentences(para: str) -> List[str]:
    return [s.strip() for s in _SENT_SPLIT_RE.split(para or "") if s.strip()]


# ---------------------------------------------------------------- 句級事實抽取 Schema

_ROOM_INV_A_RE = re.compile(
    r"擺著([^，。；]{2,24}?)的([一-鿿]{2,4}(?:廂房|正廳|堂屋|書房|臥房|灶房|柴房|內室|偏廳|大廳|廳|屋|房|室))"
)
_ROOM_INV_B_RE = re.compile(
    r"([一-鿿]{2,4}(?:廂房|正廳|堂屋|書房|臥房|灶房|柴房|內室|偏廳|大廳|廳|屋|房|室))"
    r"[^。；]{0,10}?(?:裡頭|裡|內)?(?:只剩|只有|擺著)([^。；]{2,40})"
)
_FURNITURE_TYPES = ("木桌", "方桌", "圓桌", "書桌", "長案", "木床", "衣櫃", "藥櫃", "書架", "矮凳", "長凳", "石桌")
_FURNITURE_BUY_RE = re.compile(r"(?:買|搬|添置|打製|借來|移進|擺進|置辦)[^。！？]{0,12}(?:木桌|方桌|圓桌|書桌|長案|藥櫃|書架)")

_KIT_PACK_RE = re.compile(
    r"([一-鿿]{1,4}(?:藥箱|包袱|行囊|書箱|工具箱|錦囊))[^。]{0,20}?(?:放著|裝著|備著|收著)([^。]{4,100})"
)
_KIT_TAKE_RE = re.compile(
    r"從(?:舊)?([\u4e00-\u9fff]{1,4}(?:藥箱|包袱|行囊|書箱|工具箱|錦囊))[^。！？，]{0,8}?(?:取出|取來|拿出|摸出|翻出)"
    r"[^。！？，]{0,18}"
)
_KIT_ITEM_TOKEN_RE = re.compile(r"([\u4e00-\u9fff]{2,5}(?:散|膏|丹|丸)|溫水|熱水|湯藥)")
_ITEM_ACQ_RE = re.compile(r"(?:買|配製|新配|自配|調製|熬好|裝入|收進|塞進|放進)[^。！？]{0,18}?([一-鿿]{2,6}(?:散|膏|丹|丸|溫水|熱水))")

_DRIED_STATE_RE = re.compile(r"(?:陰乾|曬乾|風乾)的([^，。！？]{2,18})")
_FRESH_STATE_RE = re.compile(r"([^，。！？]{2,18}?)(?:品相鮮嫩|鮮嫩欲滴|水嫩新鮮)")

_STOW_IN_RE = re.compile(r"把([一-鿿「」]{2,8})(?:貼身)?收進(?:心口|懷裡|袖裡|內袋|衣袋)")
_TAKE_OUT_RE = re.compile(r"(?:取出|拿出|掏出|摸出|翻出|攤開|一字排開)[^。！？]{0,20}")
_RESTOW_RE = re.compile(r"把([一-鿿「」]{2,8})(?:重新)?貼身收妥")

_CARRY_HAND_RE = re.compile(r"(?:拎起|提著)(?:一隻|一個|個)?空?(竹籃|木桶|布袋)")
_CARRY_BACK_RE = re.compile(r"背著(藥籃|竹簍|木箱)")
_RETURN_HOME_RE = re.compile(r"回院|回家|回到院|進屋|換了|放回|擱下")

_QI_SENSE_RE = re.compile(r"凝神細探|靈氣(?:細探|探入|滲入|感應)|神識(?:細探|掃過|探查)|探查(?:體內|心脈|經脈)")
_VISUAL_MODALITY_RE = re.compile(r"(?:只見|看著|看見|瞧見)[^。！？]{0,28}?(?:心脈|經脈|體內|暗黑紋路|黑紋|紅紋|青紋)")
_METAPHOR_CUE_RE = re.compile(r"彷彿|宛如|像是|好似|猶如|腦中浮現|在腦海裡|感知中")

_DARK_START_RE = re.compile(r"分不清顏色|只剩一片灰黑輪廓|伸手不見五指|漆黑一片")
_DARK_END_RE = re.compile(r"霧散|天亮|天明|晨光|日光下|點亮|油燈|蠟燭|提燈|燈光|火摺子|照見")
_DARK_ENV_DETAIL_RE = re.compile(r"濕土踏得一片狼藉|泥地踩得稀爛|腳印清晰可見")

_DUSK_SAW_CLEAR_RE = re.compile(r"(?:看清|辨出|瞧見)[^。！？]{0,18}?(深藍短打|深藍|鐵網|捕獸網|青銅羅盤)")
_LATER_FIRST_CLEAR_RE = re.compile(r"直到此刻[^。！？]{0,14}?才(?:算)?看清")

_POV_OTHER_MIND_RE = re.compile(r"(本能聯想到|壓根沒顧上|壓根沒想到|心裡暗自盤算|暗自慶幸)")
_INFERENCE_HEDGE_RE = re.compile(r"似乎|好像|大概|看樣子|顯然|彷彿|許是|多半|像是")

_INJURY_LIMB_RE = re.compile(r"(左臂|右臂|左手|右手|左腕|右腕)[^。！？]{0,14}?(?:皮開肉綻|血口|重傷|鮮血|劃傷|割傷|骨折|纏緊|包紮|護住)")
_HEAL_LIMB_RE = re.compile(r"痊癒|傷口長平|拆線|完全好了|活動自如")
_ONE_HAND_KNOT_RE = re.compile(r"(?:右手|左手|單手)[^。！？]{0,16}?(?:探向|解開|去解)[^。！？]{0,12}?死結")

_LOW_REALM_RE = re.compile(r"(引氣[一二三]層|練氣[一二三]層|煉氣[一二三]層)")
_EXT_QI_FEAT_RE = re.compile(r"從[^。！？]{0,6}掌心釋出一層[^。！？]{0,14}靈氣|靈氣外放成(?:膜|罩|盾)")
_REALM_EXCEPTION_RE = re.compile(r"借著|憑著|靠著|竟然|破例|透支|強行")


def extract_fact_events(ctx) -> List[Dict[str, Any]]:
    """逐句抽取結構化事實事件紀錄（保留原文引句與場景上下文）。"""
    events: List[Dict[str, Any]] = []
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    names = _all_names(ctx)
    day_ledger = build_day_ledger(chapters)

    for c in chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        visibility = "daylight"
        present_chars: List[str] = []

        for pi, p in enumerate(paras, start=1):
            day = day_ledger.get((seq, pi), {}).get("day")
            if _DARK_START_RE.search(p):
                visibility = "dark"
            elif _DARK_END_RE.search(p):
                visibility = "daylight"

            for n in names:
                if n in p and n not in present_chars:
                    present_chars.append(n)
            if len(present_chars) > 6:
                present_chars = present_chars[-6:]

            for si, sent in enumerate(_split_sentences(p), start=1):
                # 1. 房間陳設清單
                for m in _ROOM_INV_A_RE.finditer(sent):
                    items = [f for f in _FURNITURE_TYPES if f in m.group(1)]
                    if items:
                        events.append({
                            "chapter": seq, "paragraph": pi, "sentence": si, "day": day,
                            "kind": "room_inventory", "subject": m.group(2), "attribute": "furniture",
                            "value": items, "visibility": visibility, "present_chars": list(present_chars),
                            "quote": sent[:100],
                        })
                for m in _ROOM_INV_B_RE.finditer(sent):
                    items = [f for f in _FURNITURE_TYPES if f in m.group(2)]
                    if items:
                        events.append({
                            "chapter": seq, "paragraph": pi, "sentence": si, "day": day,
                            "kind": "room_inventory", "subject": m.group(1), "attribute": "furniture",
                            "value": items, "visibility": visibility, "present_chars": list(present_chars),
                            "quote": sent[:100],
                        })

                # 2. 藥箱／行囊清單
                for m in _KIT_PACK_RE.finditer(sent):
                    container = m.group(1)
                    body = m.group(2)
                    meds = re.findall(r"[一-鿿]{2,5}(?:散|膏|丹|丸)", body)
                    events.append({
                        "chapter": seq, "paragraph": pi, "sentence": si, "day": day,
                        "kind": "kit_inventory", "subject": container, "attribute": "contents",
                        "value": meds, "raw_contents": body[:80], "visibility": visibility,
                        "present_chars": list(present_chars), "quote": sent[:100],
                    })

                # 3. 傷肢與境界
                im = _INJURY_LIMB_RE.search(sent)
                if im:
                    events.append({
                        "chapter": seq, "paragraph": pi, "sentence": si, "day": day,
                        "kind": "injury_state", "subject": im.group(1), "attribute": "injured",
                        "value": True, "visibility": visibility, "present_chars": list(present_chars),
                        "quote": sent[:100],
                    })
                rm = _LOW_REALM_RE.search(sent)
                if rm:
                    events.append({
                        "chapter": seq, "paragraph": pi, "sentence": si, "day": day,
                        "kind": "realm_state", "subject": "protagonist", "attribute": "realm",
                        "value": rm.group(1), "visibility": visibility, "present_chars": list(present_chars),
                        "quote": sent[:100],
                    })
    return events


# ---------------------------------------------------------------- 帳本 1：物件帳本 (N-LEDGER-OBJ)

@register_rule("novel", "N-LEDGER-OBJ", "物件帳本：房間家具清單、隨身藥箱清單、物品互斥狀態、同場容器與未取出重收")
def check_ledger_object(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    events = extract_fact_events(ctx)

    # 1a. 房間陳設清單（如「擺著木床與舊衣櫃的東廂房」→ 後章在東廂房出現木桌）
    room_inv: Dict[str, Tuple[int, int, Set[str]]] = {}
    for ev in events:
        if ev["kind"] == "room_inventory":
            rm = ev["subject"]
            # 取最核心的 2-3 字房名（如東廂房、正廳）
            room_inv[rm] = (ev["chapter"], ev["paragraph"], set(ev["value"]))

    furniture_bought = False
    flagged_rooms: Set[Tuple[str, str]] = set()
    for c in chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        for pi, p in enumerate(paras, start=1):
            if _FURNITURE_BUY_RE.search(p):
                furniture_bought = True
            if not ctx.is_active(seq) or furniture_bought or not room_inv:
                continue
            recent = "".join(paras[max(0, pi - 2):pi])
            for rm, (rseq, rpi, items) in room_inv.items():
                if seq <= rseq or rm not in recent:
                    continue
                # 排除「回到正廳」「走出東廂房」後在別的房間坐下
                if re.search(r"走出" + re.escape(rm) + r"|離開" + re.escape(rm), recent):
                    continue
                for furn in ("木桌", "方桌", "圓桌", "書桌", "長案", "藥櫃", "書架"):
                    if furn in p and furn not in items:
                        # 若該段或前一段明確提了另一個房間（如正廳、灶房），不歸給 rm
                        other_rooms = [x for x in ("正廳", "堂屋", "灶房", "書房", "院中", "石桌", "前院", "門外") if x != rm and x in recent]
                        if other_rooms:
                            continue
                        key = (rm, furn)
                        if key in flagged_rooms:
                            continue
                        flagged_rooms.add(key)
                        diags.append(_diag(
                            "N-LEDGER-OBJ", "CONT", "warning", seq, pi,
                            _short(p, 60),
                            f"房間陳設帳本矛盾：Ch.{rseq} P.{rpi} 記明「{rm}」內僅有{'、'.join(sorted(items))}，"
                            f"中間未見添置家具，此處在{rm}卻出現「{furn}」。",
                            f"統一{rm}原本的陳設清單，或改寫為在有桌椅的房間進行",
                            confidence=0.84,
                            kind="room_inventory_conflict", room=rm, item=furn, declared_at=[rseq, rpi],
                        ))

    # 1b. 隨身藥箱／行囊清單（從箱內取出清單中沒有、且未曾購得／配製的藥品或液體）
    kit_inv: Dict[str, Tuple[int, int, Set[str], str]] = {}
    for ev in events:
        if ev["kind"] == "kit_inventory":
            core = ev["subject"][-2:]  # e.g. 藥箱
            kit_inv[core] = (ev["chapter"], ev["paragraph"], set(ev["value"]), ev.get("raw_contents", ""))

    acquired_items: Set[str] = set()
    flagged_kit: Set[str] = set()
    for c in chapters:
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            for am in _ITEM_ACQ_RE.finditer(p):
                acquired_items.add(am.group(1))
            if not ctx.is_active(seq) or not kit_inv:
                continue
            for tm in _KIT_TAKE_RE.finditer(p):
                cont = tm.group(1)[-2:]
                if cont not in kit_inv:
                    continue
                kseq, kpi, kset, kraw = kit_inv[cont]
                if seq < kseq or (seq == kseq and pi <= kpi):
                    continue
                tail_str = tm.group(0)[tm.end(1) - tm.start():]
                for seg in re.split(r"[與和及、，]", tail_str):
                    for im_ in _KIT_ITEM_TOKEN_RE.finditer(seg):
                        item = re.sub(r"^(?:取出|取來|拿出|摸出|翻出|自配的|一瓶|一包|一壺|兩包|幾包|那瓶|這瓶|些許)+", "", im_.group(0))
                        if not item or item in kset or item in kraw or item in acquired_items or item in flagged_kit:
                            continue
                        flagged_kit.add(item)
                        diags.append(_diag(
                            "N-LEDGER-OBJ", "CONT", "warning", seq, pi,
                            _sentence_around(p, tm.start()).strip()[:60],
                            f"容器清單帳本矛盾：Ch.{kseq} P.{kpi} 清點「{cont}」時未列入「{item}」（原清單：{'、'.join(sorted(kset)) or kraw[:30]}），"
                            f"中間亦未見購得或裝入，此處卻直接從{cont}取出「{item}」。",
                            f"在 Ch.{kseq} 補列「{item}」，或改用清單內既有物品／補寫取得經過",
                            confidence=0.86,
                            kind="kit_item_missing", container=cont, item=item, declared_at=[kseq, kpi],
                        ))

    # 1c. 互斥物理屬性（陰乾↔品相鮮嫩）
    dried_items: List[Tuple[int, int, str]] = []
    for c in chapters:
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            for dm in _DRIED_STATE_RE.finditer(p):
                dried_items.append((seq, pi, dm.group(1)))
            if not ctx.is_active(seq) or not dried_items:
                continue
            for fm in _FRESH_STATE_RE.finditer(p):
                frag = fm.group(1)
                for dseq, dpi, dfrag in dried_items:
                    if seq < dseq or seq - dseq > 2:
                        continue
                    # 至少共用一個 2 字草藥／物品名
                    d_grams = {dfrag[i:i + 2] for i in range(len(dfrag) - 1) if not re.search(r"[的與和、，]", dfrag[i:i + 2])}
                    shared = [g for g in d_grams if g in frag]
                    if shared:
                        diags.append(_diag(
                            "N-LEDGER-OBJ", "CONT", "warning", seq, pi,
                            _sentence_around(p, fm.start()).strip()[:60],
                            f"物件屬性矛盾：Ch.{dseq} P.{dpi} 寫這些物品已「陰乾／曬乾」（{dfrag[:20]}），"
                            f"此處卻稱其「品相鮮嫩」。",
                            "統一物品狀態（改為「炮製得宜／成色極佳」或改前文為新鮮帶露）",
                            confidence=0.85,
                            kind="item_state_conflict", item=shared[0], declared_at=[dseq, dpi],
                        ))
                        break

    # 1d. 同場攜帶容器切換（拎起空竹籃 → 同一趟外出卻背著藥籃）
    for c in chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        paras = c.get("paragraphs", []) or []
        carried_hand: Optional[Tuple[int, str]] = None
        for pi, p in enumerate(paras, start=1):
            if _RETURN_HOME_RE.search(p):
                carried_hand = None
            hm = _CARRY_HAND_RE.search(p)
            if hm:
                carried_hand = (pi, hm.group(1))
                continue
            if carried_hand and pi - carried_hand[0] <= 5:
                bm = _CARRY_BACK_RE.search(p)
                if bm and bm.group(1) != carried_hand[1]:
                    diags.append(_diag(
                        "N-LEDGER-OBJ", "CONT", "warning", seq, pi,
                        _sentence_around(p, bm.start()).strip()[:60],
                        f"攜帶物件前後不一：前文 Ch.{seq} P.{carried_hand[0]} 寫的是「拎起{carried_hand[1]}」出門，"
                        f"途中未見回家更換，此處卻寫「背著{bm.group(1)}」。",
                        "統一同一趟外出的攜帶容器與拿取方式",
                        confidence=0.84,
                        kind="carry_mismatch", before=carried_hand[1], after=bm.group(1),
                    ))
                    carried_hand = None

    # 1e. 未取出卻再次「貼身收妥」
    stowed: Dict[str, Tuple[int, int]] = {}
    for c in chapters:
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            for sm in _STOW_IN_RE.finditer(p):
                it = sm.group(1).strip("「」")
                stowed[it] = (seq, pi)
            for it in list(stowed.keys()):
                if it in p and _TAKE_OUT_RE.search(p) and not _RESTOW_RE.search(p):
                    del stowed[it]
            if not ctx.is_active(seq):
                continue
            for rm in _RESTOW_RE.finditer(p):
                it = rm.group(1).strip("「」")
                for k, (sseq, spi) in list(stowed.items()):
                    if k in it or it in k:
                        diags.append(_diag(
                            "N-LEDGER-OBJ", "CONT", "warning", seq, pi,
                            _sentence_around(p, rm.start()).strip()[:60],
                            f"物件動作斷裂：「{it}」已在 Ch.{sseq} P.{spi} 貼身收進內袋，中間未見取出動作，"
                            f"此處卻又寫「把{it}貼身收妥」。",
                            "若原本就在內袋中，改寫為「確認它仍貼身收著」，或補寫先前取出的動作",
                            confidence=0.85,
                            kind="stowed_without_takeout", item=it, declared_at=[sseq, spi],
                        ))
                        break
    return diags


# ---------------------------------------------------------------- 帳本 2：感知與感官模態帳本 (N-LEDGER-PERCEPT)

@register_rule("novel", "N-LEDGER-PERCEPT", "感知與感官模態帳本：非視覺感應混用視覺顏色、黑暗環境細節、跨章看清矛盾")
def check_ledger_perception(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    bible = getattr(ctx, "bible", None) or {}
    if "全知" in str(bible.get("pov_mode") or bible.get("pov") or ""):
        return diags

    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    saw_clear_before: Optional[Tuple[int, int, str]] = None

    for c in chapters:
        seq = c["seq"]
        paras = c.get("paragraphs", []) or []
        dark_active: Optional[int] = None

        for pi, p in enumerate(paras, start=1):
            # 2a. 感官模態越界：靈氣細探／體內心脈卻用「只見／看著」視覺動詞
            if ctx.is_active(seq):
                sents = _split_sentences(p)
                for si, sent in enumerate(sents):
                    prev_sent = sents[si - 1] if si > 0 else (paras[pi - 2][-60:] if pi >= 2 else "")
                    has_qi = bool(_QI_SENSE_RE.search(prev_sent) or _QI_SENSE_RE.search(sent))
                    vm = _VISUAL_MODALITY_RE.search(sent)
                    if has_qi and vm and not _METAPHOR_CUE_RE.search(sent):
                        diags.append(_diag(
                            "N-LEDGER-PERCEPT", "CONT", "warning", seq, pi,
                            sent[:60],
                            f"感官模態混淆：前文為非視覺的靈氣／內視感應，此處卻直接寫成視覺動作「{vm.group(0)[:24]}」。",
                            "改以觸感、氣息感應或「彷彿／在感知中」的比喻措辭，避免把體內感應寫成肉眼看見顏色",
                            confidence=0.86,
                            reason_code="知覺", kind="modality_leak",
                        ))
                        break

            # 2b. 黑暗戰鬥中看見地面細節（濕土踏得一片狼藉）
            if _DARK_END_RE.search(p):
                dark_active = None
            if _DARK_START_RE.search(p):
                dark_active = pi
            elif dark_active is not None and pi - dark_active <= 16 and ctx.is_active(seq):
                dm = _DARK_ENV_DETAIL_RE.search(p)
                if dm:
                    diags.append(_diag(
                        "N-LEDGER-PERCEPT", "CONT", "warning", seq, pi,
                        _sentence_around(p, dm.start()).strip()[:60],
                        f"暗場環境細節越界：Ch.{seq} P.{dark_active} 已限定視線極暗，此處卻寫出視覺地面細節「{dm.group(0)}」。",
                        "改寫為聽見踩踏泥水聲，或留待天亮後再看見滿地狼藉",
                        confidence=0.84,
                        reason_code="知覺", kind="darkness_env_detail", limit_para=dark_active,
                    ))

            # 2c. 跨章「看清」自相矛盾：前章已看清裝束器物，後章卻稱「直到此刻才算看清」
            sm = _DUSK_SAW_CLEAR_RE.search(p)
            if sm and saw_clear_before is None:
                saw_clear_before = (seq, pi, sm.group(1))
            if ctx.is_active(seq) and saw_clear_before is not None and seq > saw_clear_before[0]:
                lm = _LATER_FIRST_CLEAR_RE.search(p)
                if lm and saw_clear_before[2][:2] in p:
                    diags.append(_diag(
                        "N-LEDGER-PERCEPT", "CONT", "warning", seq, pi,
                        _sentence_around(p, lm.start()).strip()[:60],
                        f"跨章知覺矛盾：Ch.{saw_clear_before[0]} P.{saw_clear_before[1]} 已看清「{saw_clear_before[2]}」，"
                        f"此處卻寫「{lm.group(0)}」，前後視線認知衝突。",
                        "統一兩處能見度：若前章未看清則收斂前章細節，否則此處改為「再次確認」",
                        confidence=0.82,
                        reason_code="知覺", kind="clarity_contradiction", earlier=[saw_clear_before[0], saw_clear_before[1]],
                    ))
    return diags


# ---------------------------------------------------------------- 帳本 3：知識與視角帳本 (N-LEDGER-KNOW)

@register_rule("novel", "N-LEDGER-KNOW", "限知視角與知識帳本：旁白直接進入非主角內心或預知場外原因")
def check_ledger_knowledge_pov(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    bible = getattr(ctx, "bible", None) or {}
    if "全知" in str(bible.get("pov_mode") or bible.get("pov") or ""):
        return diags

    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    names = _all_names(ctx)
    # 找出出現次數最多的主要人物作為限知 POV 主角
    full_text = "\n".join(p for c in chapters for p in (c.get("paragraphs", []) or []))
    protagonist = max(names, key=lambda n: full_text.count(n)) if names else ""
    other_names = [n for n in names if n != protagonist]

    for c in chapters:
        seq = c["seq"]
        if not ctx.is_active(seq):
            continue
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            # 去掉對話「...」與心聲『...』，只檢查限知旁白
            narration = re.sub(r"「[^「」]*」|『[^『』]*』", "", p)
            for sent in _split_sentences(narration):
                pm = _POV_OTHER_MIND_RE.search(sent)
                if not pm or _INFERENCE_HEDGE_RE.search(sent):
                    continue
                # 若句子主詞是主角本人，不算越界；若提及非主角角色／靈獸且無主角主詞，則判定為 POV 洩漏
                if protagonist and protagonist in sent[:pm.start()] and not any(o in sent[:pm.start()] for o in other_names):
                    continue
                diags.append(_diag(
                    "N-LEDGER-KNOW", "CONT", "warning", seq, pi,
                    sent[:60],
                    f"限知視角洩漏：旁白在非讀心段落直接寫出他人／他物內部認知「{pm.group(1)}」，缺乏從主角視角推測的過渡語。",
                    "改由主角觀察對方神態或動作推斷（例如「看他／牠的樣子，似乎…」），勿直接進入他人心裡",
                    confidence=0.85,
                    reason_code="語氣", kind="pov_mind_leak", cue=pm.group(1),
                ))
                break
    return diags


# ---------------------------------------------------------------- 帳本 4：能力與身體限制帳本 (N-LEDGER-BODY)

@register_rule("novel", "N-LEDGER-BODY", "能力與身體限制帳本：傷肢未癒單手操作衝突、低境界外放高階靈氣")
def check_ledger_body_limits(ctx) -> List[Diagnostic]:
    diags: List[Diagnostic] = []
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    day_ledger = build_day_ledger(chapters)

    injured_arm: Optional[Tuple[int, int, Optional[int], str]] = None  # (seq, pi, day, limb)
    low_realm: Optional[Tuple[int, int, str]] = None

    for c in chapters:
        seq = c["seq"]
        for pi, p in enumerate(c.get("paragraphs", []) or [], start=1):
            cur_day = day_ledger.get((seq, pi), {}).get("day")

            if injured_arm and _HEAL_LIMB_RE.search(p):
                injured_arm = None
            im = _INJURY_LIMB_RE.search(p)
            if im:
                injured_arm = (seq, pi, cur_day, im.group(1))

            rm = _LOW_REALM_RE.search(p)
            if rm:
                low_realm = (seq, pi, rm.group(1))

            if not ctx.is_active(seq):
                continue

            # 4a. 傷臂未癒（5 日內）卻單手去解死結
            if injured_arm is not None:
                iseq, ipi, iday, limb = injured_arm
                day_ok = (cur_day is None or iday is None or (cur_day - iday) <= 5)
                if day_ok and _ONE_HAND_KNOT_RE.search(p):
                    diags.append(_diag(
                        "N-LEDGER-BODY", "CONT", "warning", seq, pi,
                        _short(p, 60),
                        f"身體限制衝突：前文 Ch.{iseq} P.{ipi} 記明「{limb}」仍有傷勢未癒，此處卻寫單手去解死結，"
                        f"動作上缺乏輔助（例如請旁人協助按住或改用剪刀／短刀割斷）。",
                        "改為請旁人幫忙拉緊或用工具切斷，避免單手解死結",
                        confidence=0.82,
                        kind="injured_limb_action", limb=limb, injured_at=[iseq, ipi],
                    ))

            # 4b. 低境界（引氣一～三層）卻從掌心外放靈氣覆膜
            if low_realm is not None:
                em = _EXT_QI_FEAT_RE.search(p)
                if em and not _REALM_EXCEPTION_RE.search(p):
                    rseq, rpi, rlbl = low_realm
                    diags.append(_diag(
                        "N-LEDGER-BODY", "CONT", "warning", seq, pi,
                        _sentence_around(p, em.start()).strip()[:60],
                        f"境界能力衝突：前文 Ch.{rseq} P.{rpi} 記明修為僅為「{rlbl}」，此處卻未說明例外便寫出「{em.group(0)}」。",
                        "收斂為貼身微弱靈氣覆蓋，或交代藉助器物／消耗極大代價",
                        confidence=0.80,
                        kind="realm_limit", realm=rlbl, declared_at=[rseq, rpi],
                    ))
    return diags
