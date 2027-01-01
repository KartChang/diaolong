"""Cross-chapter continuity checkers using StoryLedger + hybrid BM25/vector ParagraphIndex.

Design principles (per ENGINEERING-RULES.md & round-5 blind-test lessons):
1. Every AI packet includes relevant ledger facts WITH chapter/paragraph provenance AND explicitly asks
   whether the target span contradicts any established fact / item / ability / character / world rule / time.
2. Long-range validity intervals from Ch.1 onward: facts stay active until explicitly superseded/healed/re-acquired.
3. Tiered cost: cheap code + hybrid retrieval filters first; ranked, deduplicated AI packets <= 600 chars each.
4. Budget never silently drops coverage: if max_ai_chars/max_ai_requests caps emission, uncovered_spans are recorded.
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .extractor import _clean_item_name, _parse_num
from .retrieval import ParagraphIndex, PassageHit
from .schema import StoryLedger

MAX_PACKET_CHARS = 600

# Genre-specific anachronism / physics / common-sense lexicons
ANCIENT_ANACHRONISMS = re.compile(
    r"(手機|電腦|網路|Wi-Fi|WIFI|電梯|汽車|機車|摩托車|冷氣|空調|塑膠|水泥|柏油路|手槍|步槍|子彈|"
    r"公分|公尺|公里|公斤|分鐘|小時|電視|冰箱|微波爐|超商|捷運|高鐵|飛機|衛星|雷射|GPS|LINE|簡訊|發電廠|電池)"
)
MODERN_IMPOSSIBLE_PHYSICS = re.compile(
    r"(時光機|光速飛船|軌道炮|太空梭|反重力引擎|曲速引擎|體溫(?:[八九]十[一二三四五六七八九]?|一百[零一二三四五六七八九十]*|[89]\d|1\d\d)度(?:卻|仍|還)|"
    r"太陽從西邊升起|水往高處流|一秒(?:跑|衝|飛)完?(?:十|百|\d{2,})公里|在真空中(?:大喊|聽到聲音|呼吸)|"
    r"三天沒呼吸(?:卻|還|仍)|心臟停止(?:跳動)?(?:一|兩|三)小時(?:後自己|還正常))"
)
DEFINITE_ITEM_USE_RE = re.compile(
    r"(?:掏出|拿出|舉起|揮舞|亮出|打開|戴上|穿上|使用|催動|服下|喝下|吃下|點燃|握緊|抽出|拔出)"
    r"[^。\n]{0,6}?(那(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件)|[一二兩三四五六七八九十\d]+(?:把|柄|支|張|顆|粒|瓶|個|隻|塊|面|盞|封|本|條|件))?"
    r"[^。\n]{0,6}?([\u4e00-\u9fff]{2,6}?(?:刀|劍|槍|弓|符|丹|藥|丸|散|瓶|壺|盒|箱|袋|紙|信|書|簿|冊|圖|印|牌|令|令牌|錶|表|戒|戒指|鐲|玉|佩|珠|鏡|燈|燈籠|傘|扇|杖|棍|鎖|鑰匙|手機|證物袋|保溫箱|護身符|靈石|手錶|項鍊|匕首|鐵鍊|火摺子|羅盤))"
)
BODY_ACTION_MAP = {
    "左手": r"左手(?:舉|握|拿|抓|揮|推|拉|抱|端|提|撐|敲|拔|掏|按)",
    "右手": r"右手(?:舉|握|拿|抓|揮|推|拉|抱|端|提|撐|敲|拔|掏|按)",
    "左臂": r"左(?:臂|手)(?:舉|握|拿|抓|揮|推|拉|抱|端|提|撐)",
    "右臂": r"右(?:臂|手)(?:舉|握|拿|抓|揮|推|拉|抱|端|提|撐)",
    "左腿": r"(?:飛奔|狂奔|快步|健步如飛|縱身一躍|跳上|踢出左腳)",
    "右腿": r"(?:飛奔|狂奔|快步|健步如飛|縱身一躍|跳上|踢出右腳)",
    "腿": r"(?:飛奔|狂奔|健步如飛|縱身一躍)",
    "腳": r"(?:飛奔|狂奔|健步如飛|縱身一躍)",
    "左眼": r"雙眼(?:炯炯|清澈|直視)",
    "右眼": r"雙眼(?:炯炯|清澈|直視)",
}
COLOR_SET = set("紅藍青黑白灰紫黃 金銀銅鐵木玉".replace(" ", ""))
PRIOR_CLAIM_RE = re.compile(r"(?:昨天|前天|三天前|上週|上次|說過|提過|交代過|第一頁|以前|那時候|剛才說)")
FLASHBACK_CUES = ("回憶", "想起", "夢裡", "夢見", "那年", "生前", "當初", "鬼魂", "陰魂", "亡靈", "遺照", "墓碑")
BREAKTHROUGH_CUES = ("突破", "晉升", "晉級", "進階", "破境", "渡劫", "覺醒", "升級", "暴漲", "灌頂")
SPEND_CUES = ("消耗", "扣除", "花掉", "花費", "支付", "兌換", "買下", "賠了", "賠償", "扣掉", "用了")
TELEPORT_CUES = ("傳送", "瞬移", "縮地", "飛劍", "御劍", "法陣", "捷徑")

COMMON_EVERYDAY_ITEMS = {
    "手機", "手錶", "鑰匙", "錢包", "保溫箱", "燈籠", "木箱", "證物袋", "信紙", "白紙", "紅紙",
    "水壺", "茶壺", "藥瓶", "紙袋", "塑膠袋", "布袋", "木盒", "鐵盒", "眼鏡", "雨傘",
}


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _clip(text: str, n: int) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: max(0, n - 1)] + "…"


def _build_packet(ledger_lines: List[str], retrieved: List[PassageHit], current_loc: str, current_text: str) -> str:
    """Assemble a <=600 char AI packet containing ledger facts (with provenance), retrieved passages, and target span."""
    header = "【帳本事實】" + "；".join(_clip(l, 90) for l in ledger_lines[:3])
    ret_part = ""
    if retrieved:
        r_strs = [f"Ch.{h.chapter} P.{h.paragraph}(sim={h.cosine_score or h.bm25_score}): {_clip(h.text, 85)}" for h in retrieved[:2]]
        ret_part = "\n【前文檢索】" + " | ".join(r_strs)
    target = f"\n【待審 {current_loc}】{_clip(current_text, 190)}"
    full = header + ret_part + target
    if len(full) <= MAX_PACKET_CHARS:
        return full
    # Trim retrieved first, then header, keeping target intact
    budget = MAX_PACKET_CHARS - len(target) - 2
    if budget < 60:
        return full[:MAX_PACKET_CHARS]
    combined_ctx = (header + ret_part)[:budget]
    return combined_ctx + target


def _make_request(
    req_idx: int,
    code: str,
    checklist_code: str,
    priority: str,
    location: str,
    span: str,
    question: str,
    quote_anchor: str,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    span = span[:MAX_PACKET_CHARS]
    chash = _content_hash(f"{code}|{location}|{span}")
    return {
        "request_id": f"{code}-{req_idx:04d}",
        "check_code": code,
        "checklist_code": checklist_code,
        "module": "novel",
        "priority": priority,
        "location": location,
        "span": span,
        "question": question,
        "quote_anchor": quote_anchor[:40],
        "tool_context": meta or {},
        "allowed_tools": [],
        "content_hash": chash,
        "est_tokens": max(1, (len(span) + len(question)) // 2),
        "attempt": 1,
        "prior_contradiction": "",
    }


def _try_timeline_module(chapters: Sequence[Dict[str, Any]], work_id: str) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Plug in modules_draft/timeline/timeline.py if present."""
    tl_path = Path(__file__).resolve().parent.parent / "timeline" / "timeline.py"
    if not tl_path.exists():
        return [], None
    try:
        spec = importlib.util.spec_from_file_location("_diaolong_timeline_mod", tl_path)
        if not spec or not spec.loader:
            return [], None
        import sys
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        analyze_work = getattr(mod, "analyze_work", None)
        to_reqs = getattr(mod, "candidates_to_ai_requests", None)
        if not callable(analyze_work) or not callable(to_reqs):
            return [], None
        wt = analyze_work(chapters, work_id=work_id)
        reqs = to_reqs(wt, module="novel")
        return reqs, str(tl_path)
    except Exception as e:
        return [], f"error:{e}"


def _levenshtein1(a: str, b: str) -> bool:
    if len(a) != len(b) or a == b or len(a) < 2:
        return False
    diffs = sum(1 for x, y in zip(a, b) if x != y)
    return diffs == 1


def run_continuity_checks(
    ledger: StoryLedger,
    chapters: Sequence[Dict[str, Any]],
    index: ParagraphIndex,
    active_seqs: Optional[set] = None,
    max_ai_chars: Optional[int] = None,
    max_ai_requests: Optional[int] = None,
    include_timeline_plugin: bool = True,
    include_vector_restate: bool = True,
) -> Dict[str, Any]:
    """Run all cross-chapter continuity checkers and return ranked AI packets + coverage/cost report."""
    raw_candidates: List[Tuple[int, Dict[str, Any]]] = []  # (rank_score, req_dict)
    seen_keys: set = set()
    req_counter = 0

    def add_cand(rank: int, code: str, checklist: str, priority: str, seq: int, pi: int, span: str, question: str, anchor: str, meta: Optional[Dict[str, Any]] = None) -> None:
        nonlocal req_counter
        if active_seqs is not None and seq not in active_seqs:
            return
        dedup_key = (code, seq, pi, anchor[:12])
        if dedup_key in seen_keys:
            return
        seen_keys.add(dedup_key)
        req_counter += 1
        loc = f"Ch.{seq} P.{pi}"
        req = _make_request(req_counter, code, checklist, priority, loc, span, question, anchor, meta)
        raw_candidates.append((rank, req))

    # Build quick chapter map
    ch_map = {int(c.get("seq", c.get("display_position", 0))): c for c in chapters}

    # --- 1. ITEM CHECKS (used after consumed/lost, out-of-nowhere definite item, count/property drift) ---
    for iname, it in ledger.items.items():
        # Sort events chronologically
        evs = sorted(it.events, key=lambda e: (e["chapter"], e["paragraph"]))
        lost_ev: Optional[Dict[str, Any]] = None
        last_count_ev: Optional[Dict[str, Any]] = None
        acquired_before = False
        for ev in evs:
            act = ev["action"]
            seq, pi, q = ev["chapter"], ev["paragraph"], ev["quote"]
            if act == "acquire":
                acquired_before = True
                lost_ev = None
                if ev.get("count") is not None:
                    last_count_ev = ev
            elif act in ("consumed", "lost"):
                lost_ev = ev
                last_count_ev = ev
            elif act == "use":
                if lost_ev is not None and (seq > lost_ev["chapter"] or (seq == lost_ev["chapter"] and pi > lost_ev["paragraph"])):
                    retrieved = index.retrieve_related(f"{iname} {q}", before_seq=seq, before_para=pi, top_k=2)
                    pkt = _build_packet(
                        [f"物件「{iname}」於 Ch.{lost_ev['chapter']} P.{lost_ev['paragraph']} 已標記為{lost_ev['action']}（{lost_ev['quote'][:36]}），期間未見重新取得"],
                        retrieved, f"Ch.{seq} P.{pi}", q,
                    )
                    add_cand(
                        100, "N-LEDGER-ITEM", "H4", "high", seq, pi, pkt,
                        f"帳本顯示「{iname}」已在 Ch.{lost_ev['chapter']} 耗盡／遺失且未取回。待審段落是否構成「已消耗／遺失物件再度使用」矛盾？請核對前文檢索並判 true/false。",
                        q, {"subtype": "use_after_loss", "item": iname, "prior_ch": lost_ev["chapter"]},
                    )
            elif act == "count" and ev.get("count") is not None:
                if last_count_ev is not None and last_count_ev.get("count") is not None:
                    prev_c, cur_c = int(last_count_ev["count"]), int(ev["count"])
                    if cur_c > prev_c and seq >= last_count_ev["chapter"]:
                        retrieved = index.retrieve_related(f"{iname} 數量 {q}", before_seq=seq, before_para=pi, top_k=2)
                        pkt = _build_packet(
                            [f"物件「{iname}」於 Ch.{last_count_ev['chapter']} P.{last_count_ev['paragraph']} 數量為 {prev_c}，於 Ch.{seq} P.{pi} 變成 {cur_c} 且未見補充"],
                            retrieved, f"Ch.{seq} P.{pi}", q,
                        )
                        add_cand(
                            88, "N-LEDGER-ITEM", "H5", "high", seq, pi, pkt,
                            f"帳本顯示「{iname}」數量由 Ch.{last_count_ev['chapter']} 的 {prev_c} 增為 {cur_c} 且無取得記錄。待審段落是否存在物件數量矛盾？請判 true/false。",
                            q, {"subtype": "count_drift", "item": iname, "prev": prev_c, "cur": cur_c},
                        )
                last_count_ev = ev

        # Property / color drift
        if len(it.properties) >= 2:
            first_p = it.properties[0]
            for later_p in it.properties[1:]:
                if later_p["prop"] != first_p["prop"] and later_p["chapter"] >= first_p["chapter"]:
                    if (any(c in COLOR_SET for c in later_p["prop"]) and any(c in COLOR_SET for c in first_p["prop"])) or {first_p["prop"], later_p["prop"]} <= {"生鏽", "破舊", "全新"}:
                        retrieved = index.retrieve_related(f"{iname} {later_p['prop']}", before_seq=later_p["chapter"], before_para=later_p["paragraph"], top_k=2)
                        pkt = _build_packet(
                            [f"物件「{iname}」於 Ch.{first_p['chapter']} P.{first_p['paragraph']} 描述為「{first_p['prop']}」，但 Ch.{later_p['chapter']} P.{later_p['paragraph']} 改稱「{later_p['prop']}」"],
                            retrieved, f"Ch.{later_p['chapter']} P.{later_p['paragraph']}", later_p["quote"],
                        )
                        add_cand(
                            85, "N-LEDGER-ITEM", "H4", "high", later_p["chapter"], later_p["paragraph"], pkt,
                            f"「{iname}」的外觀／材質屬性與 Ch.{first_p['chapter']}（「{first_p['prop']}」）不符。是否構成設定飄移矛盾？請判 true/false。",
                            later_p["quote"], {"subtype": "property_drift", "item": iname},
                        )
                        break

    # Out-of-nowhere definite item use (with hybrid semantic alias lookup!)
    for ch in chapters:
        seq = int(ch.get("seq", ch.get("display_position", 0)))
        if active_seqs is not None and seq not in active_seqs:
            continue
        if seq <= min(ledger.chapters_indexed or [seq]):
            continue  # Skip first indexed chapter (items naturally introduced there)
        for pi, p in enumerate(ch.get("paragraphs") or [], 1):
            for m in DEFINITE_ITEM_USE_RE.finditer(p):
                det = m.group(1) or ""
                iname = _clean_item_name(m.group(2))
                if len(iname) < 2 or iname in COMMON_EVERYDAY_ITEMS:
                    continue
                it = ledger.items.get(iname)
                # Check if item was first seen in THIS very paragraph with definite "那把/那支..." or no prior acquisition
                first_ch = it.first_seen["chapter"] if (it and it.first_seen) else seq
                first_pi = it.first_seen["paragraph"] if (it and it.first_seen) else pi
                has_prior_acq = any(
                    e["action"] == "acquire" and (e["chapter"] < seq or (e["chapter"] == seq and e["paragraph"] < pi))
                    for e in (it.events if it else [])
                )
                if not has_prior_acq and (first_ch == seq and first_pi == pi) and (det.startswith("那") or any(k in iname for k in ("刀", "劍", "符", "丹", "藥", "令", "佩", "戒", "印", "珠", "鏡", "匕首", "羅盤", "火摺子"))):
                    retrieved = index.retrieve_related(f"{iname} {p[:60]}", before_seq=seq, before_para=pi, top_k=2)
                    ret_note = (
                        f"語意檢索找到最相近前文（可能為別名或耗盡狀態）"
                        if retrieved and (retrieved[0].cosine_score >= 0.55 or retrieved[0].bm25_score >= 2.0)
                        else "前文帳本與檢索均未見此物件取得紀錄"
                    )
                    pkt = _build_packet(
                        [f"物件「{iname}」在 Ch.{seq} P.{pi} 被直接取出／使用，{ret_note}"],
                        retrieved, f"Ch.{seq} P.{pi}", p,
                    )
                    add_cand(
                        90, "N-LEDGER-ITEM", "H4", "high", seq, pi, pkt,
                        f"待審段落直接取出／使用「{iname}」，但前文帳本未見取得紀錄（或可能與檢索到的前文別名物件狀態衝突，例如前文已遺失／損毀）。是否構成憑空出現物件或狀態矛盾？請判 true/false。",
                        p, {"subtype": "out_of_nowhere_or_alias", "item": iname, "has_semantic_hit": bool(retrieved)},
                    )

    # --- 2. CHARACTER CHECKS (dead acting, injury vanishing, kinship/appearance/name drift, 2-location conflict) ---
    char_names = list(ledger.characters.keys())
    for cname, cs in ledger.characters.items():
        # Dead character acting later
        if cs.status == "dead" and cs.death_event:
            d_ch, d_pi = cs.death_event["chapter"], cs.death_event["paragraph"]
            for ch in chapters:
                seq = int(ch.get("seq", ch.get("display_position", 0)))
                if seq < d_ch:
                    continue
                for pi, p in enumerate(ch.get("paragraphs") or [], 1):
                    if seq == d_ch and pi <= d_pi:
                        continue
                    if cname in p and not any(fc in p for fc in FLASHBACK_CUES):
                        if re.search(rf"{re.escape(cname)}[^。\n]{{0,6}}(?:說|問|笑|走|站|坐|跑|衝|伸手|點頭|搖頭|遞給|拿起|打開|拍了拍)", p):
                            retrieved = index.retrieve_related(f"{cname} 死", before_seq=seq, before_para=pi, top_k=1)
                            pkt = _build_packet(
                                [f"角色「{cname}」於 Ch.{d_ch} P.{d_pi} 已死亡（{cs.death_event['quote'][:40]}）"],
                                retrieved, f"Ch.{seq} P.{pi}", p,
                            )
                            add_cand(
                                100, "N-LEDGER-CHAR", "H4", "high", seq, pi, pkt,
                                f"帳本顯示角色「{cname}」已於 Ch.{d_ch} 死亡。待審段落卻寫其正常行動／說話（非回憶或亡靈），是否構成已死角色復活矛盾？請判 true/false。",
                                p, {"subtype": "dead_acting", "char": cname, "death_ch": d_ch},
                            )
                            break

        # Unhealed injury vanishing
        for inj in cs.injuries:
            if inj.get("healed"):
                continue
            i_ch, i_pi, bpart = inj["chapter"], inj["paragraph"], inj["body_part"]
            act_rx = BODY_ACTION_MAP.get(bpart) or next((v for k, v in BODY_ACTION_MAP.items() if k in bpart), None)
            if not act_rx:
                continue
            for ch in chapters:
                seq = int(ch.get("seq", ch.get("display_position", 0)))
                if seq < i_ch:
                    continue
                for pi, p in enumerate(ch.get("paragraphs") or [], 1):
                    if seq == i_ch and pi <= i_pi:
                        continue
                    if cname in p and re.search(act_rx, p) and not any(k in p for k in ("忍痛", "強撐", "勉強", "劇痛", "已經好了", "痊癒")):
                        retrieved = index.retrieve_related(f"{cname} {bpart} 傷", before_seq=seq, before_para=pi, top_k=1)
                        pkt = _build_packet(
                            [f"角色「{cname}」於 Ch.{i_ch} P.{i_pi} 受傷未癒（{inj['desc']}）"],
                            retrieved, f"Ch.{seq} P.{pi}", p,
                        )
                        add_cand(
                            92, "N-LEDGER-CHAR", "H4", "high", seq, pi, pkt,
                            f"帳本顯示「{cname}」的{bpart}在 Ch.{i_ch} 重傷未癒，但待審段落卻正常使用該部位且無癒合交代。是否構成傷勢憑空消失矛盾？請判 true/false。",
                            p, {"subtype": "injury_vanished", "char": cname, "body_part": bpart},
                        )
                        break

        # Appearance left/right side flip
        if len(cs.appearance) >= 2:
            first_a = cs.appearance[0]
            for later_a in cs.appearance[1:]:
                if later_a["trait"] == first_a["trait"] and later_a["side"] != first_a["side"] and later_a["part"][1:] == first_a["part"][1:]:
                    pkt = _build_packet(
                        [f"角色「{cname}」於 Ch.{first_a['chapter']} P.{first_a['paragraph']} 寫「{first_a['part']}…{first_a['trait']}」，但 Ch.{later_a['chapter']} P.{later_a['paragraph']} 改寫「{later_a['part']}…{later_a['trait']}」"],
                        [], f"Ch.{later_a['chapter']} P.{later_a['paragraph']}", later_a["quote"],
                    )
                    add_cand(
                        90, "N-LEDGER-CHAR", "H4", "high", later_a["chapter"], later_a["paragraph"], pkt,
                        f"「{cname}」的外貌特徵左右側與 Ch.{first_a['chapter']} 相反。是否構成設定前後矛盾？請判 true/false。",
                        later_a["quote"], {"subtype": "appearance_flip", "char": cname},
                    )
                    break

        # Simultaneous 2-location check within same chapter without travel transition
        by_ch_loc: Dict[int, List[Dict[str, Any]]] = {}
        for loc_ev in cs.locations:
            by_ch_loc.setdefault(loc_ev["chapter"], []).append(loc_ev)
        for seq, loc_evs in by_ch_loc.items():
            if len(loc_evs) >= 2:
                a, b = loc_evs[0], loc_evs[-1]
                if a["place"] != b["place"] and abs(b["paragraph"] - a["paragraph"]) <= 5:
                    # Check if there is a travel/transition verb between them
                    ch_obj = ch_map.get(seq, {})
                    mid_txt = "".join((ch_obj.get("paragraphs") or [])[a["paragraph"] - 1 : b["paragraph"]])
                    if not re.search(r"(離開|走出|前往|趕往|騎車|開車|搭電梯|走回|回到|來到|半小時後|分鐘後|此時另一邊)", mid_txt):
                        pkt = _build_packet(
                            [f"角色「{cname}」於 Ch.{seq} P.{a['paragraph']} 在「{a['place']}」，短短數段後 P.{b['paragraph']} 卻已在「{b['place']}」且未見移動交代"],
                            [], f"Ch.{seq} P.{b['paragraph']}", b["quote"],
                        )
                        add_cand(
                            82, "N-LEDGER-CHAR", "H4", "medium", seq, b["paragraph"], pkt,
                            f"角色「{cname}」在極短段落內同時出現於「{a['place']}」與「{b['place']}」且無轉場／移動交代，是否構成位置／分身矛盾？請判 true/false。",
                            b["quote"], {"subtype": "two_places", "char": cname},
                        )

    # Character kinship conflict & near-duplicate name drift
    for cname, cs in ledger.characters.items():
        # Check kinship conflicts across paragraphs
        for ch in chapters:
            seq = int(ch.get("seq", ch.get("display_position", 0)))
            for pi, p in enumerate(ch.get("paragraphs") or [], 1):
                if cname not in p:
                    continue
                for target, kinfo in cs.kinship.items():
                    orig_rel = kinfo["relation"]
                    if seq < kinfo["chapter"] or (seq == kinfo["chapter"] and pi <= kinfo["paragraph"]):
                        continue
                    opposites = {
                        "妹妹": ("姊姊", "姐姐", "弟弟", "哥哥"),
                        "姊姊": ("妹妹", "弟弟", "哥哥"),
                        "姐姐": ("妹妹", "弟弟", "哥哥"),
                        "弟弟": ("哥哥", "妹妹", "姊姊"),
                        "哥哥": ("弟弟", "妹妹", "姊姊"),
                        "母親": ("阿姨", "姑姑", "祖母", "奶奶"),
                        "媽媽": ("阿姨", "姑姑", "奶奶"),
                        "師父": ("師兄", "師弟", "徒弟"),
                    }
                    for opp in opposites.get(orig_rel, ()):
                        if re.search(rf"{re.escape(cname)}[^。\n]{{0,8}}{opp}|{opp}[^。\n]{{0,4}}{re.escape(cname)}", p):
                            pkt = _build_packet(
                                [f"角色「{cname}」於 Ch.{kinfo['chapter']} P.{kinfo['paragraph']} 確立關係為「{orig_rel}」（{kinfo['quote'][:35]}），但本段稱「{opp}」"],
                                [], f"Ch.{seq} P.{pi}", p,
                            )
                            add_cand(
                                92, "N-LEDGER-CHAR", "H4", "high", seq, pi, pkt,
                                f"「{cname}」的親屬／稱謂關係由 Ch.{kinfo['chapter']} 的「{orig_rel}」變成「{opp}」，是否構成稱謂／設定矛盾？請判 true/false。",
                                p, {"subtype": "kinship_drift", "char": cname, "orig": orig_rel, "new": opp},
                            )
                            break

    # Single-occurrence 3-char name typo scan against high-frequency characters
    major_chars = [cs for cs in ledger.characters.values() if len(cs.name) == 3 and cs.mentions >= 4]
    if major_chars:
        for ch in chapters:
            seq = int(ch.get("seq", ch.get("display_position", 0)))
            if active_seqs is not None and seq not in active_seqs:
                continue
            for pi, p in enumerate(ch.get("paragraphs") or [], 1):
                for mc in major_chars:
                    # Look for same-surname 3-char token differing by 1 char
                    for m_nt in re.finditer(rf"{re.escape(mc.name[0])}[\u4e00-\u9fff]{{2}}", p):
                        cand = m_nt.group(0)
                        if cand != mc.name and cand not in ledger.characters and _levenshtein1(cand, mc.name):
                            # Require action/dialogue context right after cand to avoid common words
                            after = p[m_nt.end() : m_nt.end() + 4]
                            if re.match(r"^(?:說|問|笑|點頭|搖頭|走|站|坐|看|盯|伸手|回頭|轉身|把|對|跟|的)", after):
                                pkt = _build_packet(
                                    [f"高頻角色「{mc.name}」（出現 {mc.mentions} 次）於本段疑似誤寫為「{cand}」（僅差一字）"],
                                    [], f"Ch.{seq} P.{pi}", p,
                                )
                                add_cand(
                                    86, "N-LEDGER-CHAR", "H4", "medium", seq, pi, pkt,
                                    f"「{cand}」與高頻角色「{mc.name}」僅差一字，是否為角色名誤寫／姓名飄移？請判 true/false。",
                                    p, {"subtype": "name_drift", "major": mc.name, "minor": cand},
                                )
                                break

    # Name typo / alias drift (same surname, 1 char diff, one frequent and one rare)
    for i, n1 in enumerate(char_names):
        for n2 in char_names[i + 1 :]:
            if len(n1) == 3 and len(n2) == 3 and n1[0] == n2[0] and _levenshtein1(n1, n2):
                c1, c2 = ledger.characters[n1], ledger.characters[n2]
                major, minor = (c1, c2) if c1.mentions >= c2.mentions else (c2, c1)
                if major.mentions >= 4 and minor.mentions <= 3 and minor.first_seen:
                    seq, pi = minor.first_seen["chapter"], minor.first_seen["paragraph"]
                    p = ((ch_map.get(seq, {}).get("paragraphs") or [""])[pi - 1]) if seq in ch_map else ""
                    pkt = _build_packet(
                        [f"主要角色「{major.name}」（出現 {major.mentions} 次）與疑似錯字名「{minor.name}」（僅出現 {minor.mentions} 次）僅差一字"],
                        [], f"Ch.{seq} P.{pi}", p,
                    )
                    add_cand(
                        84, "N-LEDGER-CHAR", "H4", "medium", seq, pi, pkt,
                        f"「{minor.name}」與高頻角色「{major.name}」僅差一字，是否為角色名誤寫／姓名飄移（而非另一位角色）？請判 true/false。",
                        p, {"subtype": "name_drift", "major": major.name, "minor": minor.name},
                    )

    # --- 3. ABILITY / CULTIVATION / LEVEL / STAT CHECKS ---
    for key, st in ledger.abilities.items():
        hist = sorted(st.history, key=lambda e: (e["chapter"], e["paragraph"]))
        for prev, cur in zip(hist, hist[1:]):
            if cur["chapter"] < prev["chapter"]:
                continue
            pv, cv = prev["value"], cur["value"]
            if st.kind == "cultivation":
                # Regression or unmotivated multi-stage skip (> 3 sub-levels or > 1 realm)
                is_reg = cv < pv
                is_skip = (cv - pv) >= 40 and not any(k in cur["quote"] for k in BREAKTHROUGH_CUES)
                if is_reg or is_skip:
                    reason = f"修為倒退（{prev['raw']} -> {cur['raw']}）" if is_reg else f"修為無故大躍進（{prev['raw']} -> {cur['raw']}）"
                    pkt = _build_packet(
                        [f"角色「{st.entity}」於 Ch.{prev['chapter']} P.{prev['paragraph']} 為「{prev['raw']}」，Ch.{cur['chapter']} P.{cur['paragraph']} 為「{cur['raw']}」：{reason}"],
                        [], f"Ch.{cur['chapter']} P.{cur['paragraph']}", cur["quote"],
                    )
                    add_cand(
                        95, "N-LEDGER-ABILITY", "H4", "high", cur["chapter"], cur["paragraph"], pkt,
                        f"帳本顯示「{st.entity}」的修為從 Ch.{prev['chapter']} 的「{prev['raw']}」變成「{cur['raw']}」（{reason}），是否構成實力／境界設定矛盾？請判 true/false。",
                        cur["quote"], {"subtype": "cultivation_jump", "prev": prev["raw"], "cur": cur["raw"]},
                    )
            elif st.kind == "game_level":
                if cv < pv or (cv - pv) >= 10:
                    pkt = _build_packet(
                        [f"「{st.entity}」等級於 Ch.{prev['chapter']} 為 {prev['raw']}，Ch.{cur['chapter']} 變為 {cur['raw']}"],
                        [], f"Ch.{cur['chapter']} P.{cur['paragraph']}", cur["quote"],
                    )
                    add_cand(
                        92, "N-LEDGER-ABILITY", "H5", "high", cur["chapter"], cur["paragraph"], pkt,
                        f"角色等級由 Ch.{prev['chapter']} 的 {prev['raw']} 異常變化為 {cur['raw']}，是否構成等級矛盾？請判 true/false。",
                        cur["quote"], {"subtype": "level_jump"},
                    )
            elif st.kind == "stat":
                if cv < pv and not any(k in cur["quote"] for k in SPEND_CUES):
                    # Check surrounding chapter for spend cue
                    retrieved = index.retrieve_related(f"{st.name} 消耗 扣除", before_seq=cur["chapter"], before_para=cur["paragraph"], top_k=1)
                    pkt = _build_packet(
                        [f"數值「{st.name}」於 Ch.{prev['chapter']} P.{prev['paragraph']} 為 {pv}，Ch.{cur['chapter']} P.{cur['paragraph']} 卻降為 {cv}，未見消耗紀錄"],
                        retrieved, f"Ch.{cur['chapter']} P.{cur['paragraph']}", cur["quote"],
                    )
                    add_cand(
                        90, "N-LEDGER-ABILITY", "H5", "high", cur["chapter"], cur["paragraph"], pkt,
                        f"累計數值「{st.name}」從 Ch.{prev['chapter']} 的 {pv} 莫名降至 {cv}，是否構成數值前後矛盾？請判 true/false。",
                        cur["quote"], {"subtype": "stat_drop", "stat": st.name, "prev": pv, "cur": cv},
                    )

    # --- 4. WORLD-RULE & ERA / TECH / PHYSICS VIOLATIONS ---
    for ch in chapters:
        seq = int(ch.get("seq", ch.get("display_position", 0)))
        if active_seqs is not None and seq not in active_seqs:
            continue
        for pi, p in enumerate(ch.get("paragraphs") or [], 1):
            # 4a. Era/tech anachronism
            if ledger.era == "ancient":
                m = None
                for _am in ANCIENT_ANACHRONISMS.finditer(p):
                    if _am.group(1) == "冷氣":
                        _pre = p[max(0, _am.start() - 8):_am.start()]
                        if re.search(r"(?:倒抽|倒吸|吸了|抽了|冒|冒出|散發|透出|一陣|一股|森然|陰森|寒意|陣陣)", _pre):
                            continue
                    m = _am
                    break
                if m:
                    rules_hit = index.retrieve_world_rules(p, before_seq=seq, top_k=1)
                    pkt = _build_packet(
                        [f"作品類型「{ledger.genre}」（古代／純修仙背景）出現現代器物／單位「{m.group(1)}」"],
                        rules_hit, f"Ch.{seq} P.{pi}", p,
                    )
                    add_cand(
                        96, "N-LEDGER-WORLD", "H4", "high", seq, pi, pkt,
                        f"本書背景為{ledger.genre}，待審段落出現「{m.group(1)}」，是否構成時代／科技出戲或世界觀違規？請判 true/false。",
                        p, {"subtype": "anachronism", "term": m.group(1)},
                    )
            # 4b. Impossible physics / common sense
            m_phys = MODERN_IMPOSSIBLE_PHYSICS.search(p)
            if m_phys:
                rules_hit = index.retrieve_world_rules(p, before_seq=seq, top_k=1)
                pkt = _build_packet(
                    [f"作品類型「{ledger.genre}」出現疑似違背物理常識／非本世界觀設定片段「{m_phys.group(0)}」"],
                    rules_hit, f"Ch.{seq} P.{pi}", p,
                )
                add_cand(
                    96, "N-LEDGER-WORLD", "H4", "high", seq, pi, pkt,
                    f"待審段落出現「{m_phys.group(0)}」，在「{ledger.genre}」世界觀下是否屬於違背物理常識或非本小說背景的設定錯誤？請判 true/false。",
                    p, {"subtype": "physics_violation", "term": m_phys.group(0)},
                )
            # 4c. World-rule violation lookup via hybrid vector retrieval (when vectors enabled)
            if index.embedder is not None and len(p) >= 18 and re.search(r"(收下|回頭|看.*影子|沒有令牌|走進|跨進|無視|超時|超過|違反|打破|白天|太陽下)", p):
                rule_hits = index.retrieve_world_rules(p, before_seq=seq, top_k=2)
                strong = [h for h in rule_hits if h.cosine_score >= 0.56 and h.chapter < seq]
                if strong:
                    pkt = _build_packet(
                        [f"檢索到前文世界規則／禁令（Ch.{strong[0].chapter} P.{strong[0].paragraph}），與本段行為高度相關"],
                        strong, f"Ch.{seq} P.{pi}", p,
                    )
                    add_cand(
                        84, "N-LEDGER-WORLD", "H4", "medium", seq, pi, pkt,
                        "請比對【前文檢索】中的既定規矩／禁令／世界規則與【待審段落】：本段角色行為或結果是否直接違反前文設定卻無合理交代？請判 true/false。",
                        p, {"subtype": "world_rule_lookup", "rule_ch": strong[0].chapter},
                    )

    # --- 5. LOCATION DISTANCE & TRAVEL TIME CONFLICTS ---
    edge_groups: Dict[Tuple[str, str], List[Any]] = {}
    for e in ledger.location_edges:
        pair = tuple(sorted([e.origin, e.destination]))
        edge_groups.setdefault(pair, []).append(e)
    for pair, elist in edge_groups.items():
        if len(elist) < 2:
            continue
        elist.sort(key=lambda x: (x.chapter, x.paragraph))
        first_d = next((e for e in elist if e.distance_km is not None), None)
        if first_d:
            for e in elist:
                if e is first_d or e.distance_km is None:
                    continue
                ratio = max(e.distance_km, first_d.distance_km) / max(min(e.distance_km, first_d.distance_km), 0.01)
                if ratio >= 1.8:
                    pkt = _build_packet(
                        [f"「{pair[0]}↔{pair[1]}」距離於 Ch.{first_d.chapter} P.{first_d.paragraph} 記為 {first_d.distance_raw}，但 Ch.{e.chapter} P.{e.paragraph} 記為 {e.distance_raw}"],
                        [], f"Ch.{e.chapter} P.{e.paragraph}", e.quote,
                    )
                    add_cand(
                        94, "N-LEDGER-TRAVEL", "H5", "high", e.chapter, e.paragraph, pkt,
                        f"兩地「{pair[0]}↔{pair[1]}」距離前後相差 {ratio:.1f} 倍（{first_d.distance_raw} vs {e.distance_raw}），是否構成地理距離矛盾？請判 true/false。",
                        e.quote, {"subtype": "distance_conflict", "pair": list(pair)},
                    )
                    break
        first_t = next((e for e in elist if e.travel_minutes is not None), None)
        if first_t:
            for e in elist:
                if e is first_t or e.travel_minutes is None:
                    continue
                ratio = max(e.travel_minutes, first_t.travel_minutes) / max(min(e.travel_minutes, first_t.travel_minutes), 0.1)
                if ratio >= 2.5 and not any(k in e.quote for k in TELEPORT_CUES):
                    pkt = _build_packet(
                        [f"「{pair[0]}↔{pair[1]}」車程／腳程於 Ch.{first_t.chapter} P.{first_t.paragraph} 為 {first_t.travel_raw}，但 Ch.{e.chapter} P.{e.paragraph} 變為 {e.travel_raw}"],
                        [], f"Ch.{e.chapter} P.{e.paragraph}", e.quote,
                    )
                    add_cand(
                        90, "N-LEDGER-TRAVEL", "H4", "high", e.chapter, e.paragraph, pkt,
                        f"兩地通勤時間前後相差 {ratio:.1f} 倍且未見傳送／交通工具變更，是否構成行進時間矛盾？請判 true/false。",
                        e.quote, {"subtype": "travel_time_conflict", "pair": list(pair)},
                    )
                    break

    # --- 6. TIMELINE PLUGIN + PRIOR-EVENT / RELATIVE-TIME CLAIMS ---
    tl_source = None
    if include_timeline_plugin:
        tl_reqs, tl_source = _try_timeline_module(chapters, ledger.work_id)
        for tr in tl_reqs:
            loc = str(tr.get("location", ""))
            m_loc = re.search(r"(?:Ch\.?)?(\d+)\s*P\.?(\d+)", loc)
            if not m_loc:
                continue
            seq, pi = int(m_loc.group(1)), int(m_loc.group(2))
            span = _clip(str(tr.get("span", "")), MAX_PACKET_CHARS)
            q = (
                str(tr.get("question", ""))
                + " 請核對前後章時間軸／倒數計時／相對日期是否矛盾，若成立判 true，否則 false。"
            )
            real_paras = ch_map.get(seq, {}).get("paragraphs") or []
            real_anchor = (real_paras[pi - 1] if 1 <= pi <= len(real_paras) else span)[:40]
            add_cand(
                93, "N-LEDGER-TIME", "H4", "high", seq, pi, span, q,
                real_anchor, {"subtype": "timeline_plugin", "orig_code": tr.get("check_code", "")},
            )

    # Prior-event / relative-time claims enriched by hybrid retrieval (Round 10: filter generic 以前/上次/說過 noise & cap per chapter)
    _GENERIC_PRIOR_RE = re.compile(
        r"(?:霧來|下班|天亮|天黑|出事|離開|畢業|結婚|搬家|睡|那|這|很|之|以)以前|"
        r"以前(?:的(?:東西|事|人|樣子|店|學校|家|日子|生活|時候)|店裡|學校)"
    )
    for ch in chapters:
        seq = int(ch.get("seq", ch.get("display_position", 0)))
        if active_seqs is not None and seq not in active_seqs:
            continue
        if seq <= min(ledger.chapters_indexed or [seq]):
            continue
        ch_prior_cands = []
        for pi, p in enumerate(ch.get("paragraphs") or [], 1):
            m = PRIOR_CLAIM_RE.search(p)
            if not m or len(p) < 12:
                continue
            cue = m.group(0)
            if cue == "以前" and _GENERIC_PRIOR_RE.search(p):
                continue
            # Exclude same-chapter hits by passing before_para=0
            hits = index.retrieve_related(p, before_seq=seq, before_para=0, top_k=2)
            hits = [h for h in hits if getattr(h, "chapter", getattr(h, "chapter_seq", 0)) < seq]
            if not hits:
                continue
            best_score = float(getattr(hits[0], "score", 0.0) or 0.0)
            # For high-noise generic cues (以前/上次/說過/那時候), require higher retrieval score
            if cue in ("以前", "上次", "說過", "那時候") and best_score < 2.5:
                continue
            ch_prior_cands.append((best_score, pi, p, cue, hits))
        ch_prior_cands.sort(key=lambda x: -x[0])
        for _, pi, p, cue, hits in ch_prior_cands[:6]:
            pkt = _build_packet(
                [f"本段提及前文時間／陳述線索「{cue}」，以下為檢索到的最相近前文紀錄"],
                hits, f"Ch.{seq} P.{pi}", p,
            )
            add_cand(
                76, "N-LEDGER-TIME", "H4", "medium", seq, pi, pkt,
                "請比對【前文檢索】與【待審段落】：本段對前文事件的時間（如昨天／三天前）、位置（如第一頁）或人物曾說過／知道某事的說法，是否與前文矛盾或前文根本未交代？請判 true/false。",
                p, {"subtype": "prior_event_claim", "cue": cue},
            )

    # --- 7. REWORDED RESTATEMENT VIA VECTOR COSINE ---
    if include_vector_restate and index.embedder is not None:
        restates = index.find_reworded_restatements(active_seqs=active_seqs, cos_threshold=0.83, max_chapter_gap=1)
        for r in restates:
            pkt = _build_packet(
                [f"語意向量相似度 cos={r['cosine']}（字面 Jaccard={r['jaccard']}），疑似換句重述 Ch.{r['earlier_chapter']} P.{r['earlier_paragraph']}"],
                [PassageHit(r["earlier_chapter"], r["earlier_paragraph"], r["earlier_text"], r["cosine"], 0.0, r["cosine"])],
                f"Ch.{r['chapter']} P.{r['paragraph']}",
                r["text"],
            )
            add_cand(
                78, "N-LEDGER-RESTATE", "R3", "medium", r["chapter"], r["paragraph"], pkt,
                "兩段文字字面不同但語意高度相似。待審段落是否只是換個說法重複前文已交代的資訊（無推進情節），或為合理呼應？若屬冗贅重述判 true，否則 false。",
                r["text"], {"subtype": "vector_restate", "cosine": r["cosine"], "earlier": f"Ch.{r['earlier_chapter']} P.{r['earlier_paragraph']}"},
            )

    # --- Rank & enforce budget WITHOUT silently dropping coverage ---
    raw_candidates.sort(key=lambda x: (-x[0], x[1]["location"]))
    emitted: List[Dict[str, Any]] = []
    uncovered: List[Dict[str, Any]] = []
    sent_chars = 0
    for rank, req in raw_candidates:
        c_len = len(req["span"]) + len(req["question"])
        over_req = max_ai_requests is not None and len(emitted) >= max_ai_requests
        over_chars = max_ai_chars is not None and (sent_chars + c_len) > max_ai_chars
        if over_req or over_chars:
            uncovered.append({
                "request_id": req["request_id"],
                "check_code": req["check_code"],
                "location": req["location"],
                "rank": rank,
                "reason": "max_ai_requests" if over_req else "max_ai_chars",
            })
        else:
            emitted.append(req)
            sent_chars += c_len

    full_read_chars = sum(
        sum(len(p) for p in (c.get("paragraphs") or []))
        for c in chapters
        if active_seqs is None or int(c.get("seq", c.get("display_position", 0))) in active_seqs
    )
    savings_pct = round((1.0 - (sent_chars / max(full_read_chars, 1))) * 100.0, 2)

    return {
        "diagnostics": [],  # All continuity checks go through AI judge + verify to keep FP low
        "ai_requests": emitted,
        "uncovered_spans": uncovered,
        "stats": {
            "total_candidates": len(raw_candidates),
            "emitted_requests": len(emitted),
            "uncovered_count": len(uncovered),
            "ai_chars_sent": sent_chars,
            "full_read_chars": full_read_chars,
            "savings_vs_full_read_pct": savings_pct,
            "retrieval_backend": index.backend,
            "timeline_plugin": tl_source,
        },
    }
