"""Relation nomination paths for Astra round 5 (G2-G6 kinds), generalised by relation logic.

Each path triggers on a relation pattern, not on case wording or positions:
- information_source: a speaker reports another being's inner state or preference in direct speech;
  evidence = earlier sentences where the speaker is established as able to perceive such states, and secrecy wording.
- visual_access: a sentence describes fine visual detail (body shape, size, small light, facial detail);
  evidence = earlier sentences of the same scene giving lighting and sight barriers.
- coverage_contact: a body part is caught, scraped or pulled by something;
  evidence = earlier sentences of the same scene saying the being was wrapped, tucked or held, plus posture changes.
- concealment_scale: a medium is said to hide or cover; evidence = sentences stating the medium's height.
  In manuscript mode a later restatement of the same medium's height is added.
- naming_order (manuscript only): a later sentence introduces a name in quotes for something; earlier sentences
  using the same quoted term as an ordinary description are nominated.

Entity links use shared nouns / pronouns of the same kind within the scene; uncertain links are kept.
Output rows are r5 proposals: {sid, slot, source, focus, ranked}.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Sequence

SOURCE = "relation_paths"

SEE_VERB_RE = re.compile(r"看|望|瞧|盯|瞥|目光|眼")
LIGHT_STATEMENT_RE = re.compile(r"^(星光|月光|燈光|天色|夜色)|照得|只剩一片")
MEDIUM_CHANGE_RE = re.compile(r"不再是|暴漲|濃得|散去|退去|漸濃|變濃")

SPEECH_RE = re.compile(r"道[，,：:]|說[，,：:]|問[，,：:]|答[，,：:]|回道|說道|開口")
INNER_REPORT_RE = re.compile(r"[牠他她它][^。！？]{0,6}(嫌|想|怕|要|喜歡|討厭|不喜歡|不高興|生氣|難過|委屈)[^。！？]{0,20}")
PERCEIVE_RE = re.compile(r"心聲|念頭|讀心|聽見.{0,10}(心裡|心底)|聽懂.{0,8}(話|心聲)")
QUOTE_RE = re.compile(r"[「『]([^「」『』]{1,8})[」』]")
INNER_QUOTE_RE = re.compile(r"^『")
SECRET_RE = re.compile(r"不敢.{0,10}知道|不能.{0,8}(知道|告訴)|不可.{0,8}(知道|外洩|洩露)|保密|瞞著|隱瞞|不得.{0,8}(外傳|說出)")

DETAIL_RE = re.compile(r"身形|拳頭大小|巴掌大|指頭大|細如|臉孔|面孔|五官|字跡|紋路|顏色|模樣|輪廓")
SEE_CONTEXT_RE = re.compile(r"看|望|瞧|盯|瞥|影|光")
LIGHT_RE = re.compile(r"星光|月光|燈光|微光|微弱|昏暗|漆黑|黑暗|夜色|無光|熄.{0,3}燈|吹熄|朦朧|黯淡")
BARRIER_RE = re.compile(r"門縫|窗縫|板縫|窄縫|縫隙|縫|隔著|遮住|擋住|孔")

BODY_RE = re.compile(r"腿|腳|爪|尾|掌|耳|翼|手|臂|毛")
HIT_RE = re.compile(r"勾|鉤|刮|擦傷|劃破|扯|割|刺|咬|掛住|卡住|撕")
WRAP_RE = re.compile(r"塞進|塞入|裹進|裹入|裹在|包住|藏進|藏在|掖進|揣進|縮在|襟|前襟|衣襟|懷裡")
GARMENT_RE = re.compile(r"襟|衣|衫|布|袋|兜|袖|被褥|棉")
BODY_HIT_RE = re.compile(r"(腿|腳|爪|尾|掌|耳|翼|手|臂|背|頸|腹)[^。！？]{0,8}(被|遭)[^。！？]{0,8}(勾|鉤|刮|擦傷|劃|扯|割|刺|咬|掛|卡|撕)|(勾|鉤|刮|扯|割|撕)(掉|破|開|傷)")
POSTURE_RE = re.compile(r"探頭|竄出|掙|滑出|鑽出|伸出|露出")

MEDIUM_RE = re.compile(r"霧|煙|烟|塵|雪|草叢|蘆葦|水氣")
HIDE_RE = re.compile(r"遮去|遮住|遮蔽|遮掩|掩去|掩住|籠住|看不見|看不清|隱去|藏身|淹沒")
HEIGHT_RE = re.compile(r"[尺寸丈]許|[一二兩三四五六七八九十半]+[尺寸丈]高|及膝|齊腰|齊胸|人高")

# short noun-like terms marked by a demonstrative: 「那道X」「這種X」 etc.
TERM_RE = re.compile(r"(?:那道|那種|這種|這道|一道)(?:[\u4e00-\u9fff]{0,4}的)?([\u4e00-\u9fff]{2})(?=[仍，,。、的\s]|$)" )
QUOTE_RE = re.compile(r"[「『]([^「」『』]{1,8})[」』]")
NAMING_RE = re.compile(r"名叫|叫做|叫作|稱為|稱作|喚作|取名|命名|所謂|人稱")


def _scene_prior(rows, i, same_scene=True):
    cur = rows[i]
    return [j for j in range(i) if not same_scene or rows[j]["scene"] == cur["scene"]]


def _blocks(ids: Sequence[str]) -> List[List[str]]:
    return [[x] for x in dict.fromkeys(ids)]


def nominate(rows: List[Dict[str, Any]], mode: str = "live") -> List[Dict[str, Any]]:
    """rows: r5 book rows in manuscript order. mode: live (writing) or final (manuscript)."""
    out: List[Dict[str, Any]] = []
    n = len(rows)
    inner = []
    open_inner = False
    for r in rows:
        t = r["text"]
        inner.append(open_inner or "『" in t)
        if "『" in t and "』" not in t.split("『", 1)[1]:
            open_inner = True
        if "』" in t:
            open_inner = False
    for i, r in enumerate(rows):
        t = r["text"]
        prior = list(range(i))
        scene_prior = _scene_prior(rows, i)

        # information source
        if SPEECH_RE.search(t) and INNER_REPORT_RE.search(t):
            access = []
            for j in prior:
                if PERCEIVE_RE.search(rows[j]["text"]):
                    access.append(rows[j]["sid"])
                    # the perceived content often follows the perception cue in the next sentence
                    if j + 1 < i and INNER_QUOTE_RE.search(rows[j + 1]["text"]):
                        access.append(rows[j + 1]["sid"])
            secret = [rows[j]["sid"] for j in prior if SECRET_RE.search(rows[j]["text"])]
            ev = access[-3:][::-1] + secret[-2:][::-1]
            if ev:
                out.append({"sid": r["sid"], "slot": "information_source", "source": SOURCE, "focus": "", "ranked": _blocks(ev)})

        # visual access
        # the candidate must describe someone seeing a detail; a sentence that only states the lighting,
        # or a resemblance of appearance, is not a visual-detail claim
        sees = not LIGHT_STATEMENT_RE.search(t) and "模樣" not in t
        if DETAIL_RE.search(t) and SEE_CONTEXT_RE.search(t) and sees:
            light = [rows[j]["sid"] for j in scene_prior if LIGHT_RE.search(rows[j]["text"])]
            barrier = [rows[j]["sid"] for j in scene_prior if BARRIER_RE.search(rows[j]["text"])]
            # a visual-access doubt needs a lighting limit; a barrier alone is not enough,
            # and a scene lit by a lamp or daylight is not a lighting limit
            lit = bool(re.search(r"油燈|燈光|燈影|燭|日光|晨光|陽光|暖洋洋", t))
            # a lamp or daylight established earlier in the same scene, after the last darkness cue,
            # means the scene is lit; the candidate need not repeat the light source
            if light and not lit:
                lamp = re.compile(r"點亮|油燈|燈光|燈影|燭火|日光|晨光|陽光")
                dark_only = [j for j in scene_prior if LIGHT_RE.search(rows[j]["text"]) and not lamp.search(rows[j]["text"])]
                if not dark_only or any(lamp.search(rows[j]["text"]) for j in scene_prior if j > max(dark_only)):
                    lit = True
            if light and not lit:
                ev = light[-2:][::-1] + barrier[-2:][::-1]
                out.append({"sid": r["sid"], "slot": "visual_access", "source": SOURCE, "focus": "", "ranked": _blocks(ev)})

        # coverage vs contact: a body part is caught or scraped from outside, while earlier in the scene
        # the being was wrapped in a garment. Wrapping must mention a garment to count as coverage.
        if BODY_RE.search(t) and BODY_HIT_RE.search(t):
            wrap = [rows[j]["sid"] for j in scene_prior
                    if WRAP_RE.search(rows[j]["text"]) and GARMENT_RE.search(rows[j]["text"])]
            if wrap:
                ev = wrap[::-1][:3]
                out.append({"sid": r["sid"], "slot": "coverage_contact", "source": SOURCE, "focus": "", "ranked": _blocks(ev)})

        # concealment scale
        # a later change of the medium (no longer the earlier state, swelling, thickening) is a state change
        # a sentence that only reports lost visibility, right after the medium is said to have thickened,
        # agrees with that change; it is not a claim that a thin medium conceals something
        agrees_with_thickening = bool(re.search(r"看不見|看不清", t)) and not re.search(r"藏身|遮去|遮住|籠住", t) and any(
            MEDIUM_CHANGE_RE.search(rows[j]["text"]) and MEDIUM_RE.search(rows[j]["text"]) for j in scene_prior[-3:])
        if MEDIUM_RE.search(t) and HIDE_RE.search(t) and not MEDIUM_CHANGE_RE.search(t) and not agrees_with_thickening:
            here = [r["sid"]] if HEIGHT_RE.search(t) else []
            earlier = [rows[j]["sid"] for j in prior if MEDIUM_RE.search(rows[j]["text"]) and HEIGHT_RE.search(rows[j]["text"])]
            later = []
            if mode == "final":
                later = [rows[j]["sid"] for j in range(i + 1, n) if MEDIUM_RE.search(rows[j]["text"]) and HEIGHT_RE.search(rows[j]["text"])]
            ev = earlier[::-1][:2] + later[:2]
            if ev:
                out.append({"sid": r["sid"], "slot": "concealment_scale", "source": SOURCE, "focus": "", "ranked": _blocks(ev)})

        # naming order, manuscript only: a quoted term used earlier, later introduced with naming wording
        if mode == "final":
            quotes = set(QUOTE_RE.findall(t))
            for q in sorted(x for x in (quotes | set(TERM_RE.findall(t))) if not re.search(r"[一二三四五六七八九十百千0-9]", x)):
                # a later use of the same term by another speaker, or explicit naming wording
                later_named = [rows[j]["sid"] for j in range(i + 1, n)
                               if q in rows[j]["text"] and rows[j]["scene"] != r["scene"]
                               and (NAMING_RE.search(rows[j]["text"]) or inner[j])]
                if later_named and not NAMING_RE.search(t):
                    desc = [rows[j]["sid"] for j in range(i) if re.search(r"[\u4e00-\u9fff]" + q[-1], rows[j]["text"]) and q not in rows[j]["text"]]
                    out.append({"sid": r["sid"], "slot": "naming_order", "source": SOURCE, "focus": q,
                                "ranked": _blocks([[later_named[0], d] for d in desc[-4:][::-1]] and [] or later_named[:1] + desc[-4:][::-1])})
                    out[-1]["ranked"] = [[later_named[0], d] for d in desc[-4:][::-1]] or [[later_named[0]]]
    return out


def retrieve(rows: List[Dict[str, Any]], sid: str, slot: str, mode: str = "live") -> List[List[str]]:
    """Experiment B: the candidate sentence and relation code are given; the retriever finds evidence itself.

    The trigger conditions of nominate() are not required here, only the evidence search of that relation.
    No evidence answer is supplied.
    """
    idx = {r["sid"]: i for i, r in enumerate(rows)}
    i = idx[sid]
    r = rows[i]
    t = r["text"]
    prior = list(range(i))
    scene_prior = _scene_prior(rows, i)
    n = len(rows)
    if slot == "information_source":
        access = []
        for j in prior:
            if PERCEIVE_RE.search(rows[j]["text"]):
                access.append(rows[j]["sid"])
                if j + 1 < i and INNER_QUOTE_RE.search(rows[j + 1]["text"]):
                    access.append(rows[j + 1]["sid"])
        secret = [rows[j]["sid"] for j in prior if SECRET_RE.search(rows[j]["text"])]
        return _blocks(access[-3:][::-1] + secret[-2:][::-1])
    if slot == "visual_access":
        light = [rows[j]["sid"] for j in scene_prior if LIGHT_RE.search(rows[j]["text"])]
        barrier = [rows[j]["sid"] for j in scene_prior if BARRIER_RE.search(rows[j]["text"])]
        return _blocks(light[-2:][::-1] + barrier[-2:][::-1])
    if slot == "coverage_contact":
        wrap = [rows[j]["sid"] for j in scene_prior
                if WRAP_RE.search(rows[j]["text"]) and GARMENT_RE.search(rows[j]["text"])]
        return _blocks(wrap[::-1][:3])
    if slot == "concealment_scale":
        earlier = [rows[j]["sid"] for j in prior if MEDIUM_RE.search(rows[j]["text"]) and HEIGHT_RE.search(rows[j]["text"])]
        later = []
        if mode == "final":
            later = [rows[j]["sid"] for j in range(i + 1, n) if MEDIUM_RE.search(rows[j]["text"]) and HEIGHT_RE.search(rows[j]["text"])]
        return _blocks(earlier[::-1][:2] + later[:2])
    if slot == "naming_order":
        if mode != "final":
            return []
        inner = []
        open_inner = False
        for x in rows:
            inner.append(open_inner or "『" in x["text"])
            if "『" in x["text"] and "』" not in x["text"].split("『", 1)[1]:
                open_inner = True
            if "』" in x["text"]:
                open_inner = False
        quotes = set(QUOTE_RE.findall(t)) | set(TERM_RE.findall(t))
        best: List[List[str]] = []
        for q in sorted(x for x in quotes if not re.search(r"[一二三四五六七八九十百千0-9]", x)):
            later_named = [rows[j]["sid"] for j in range(i + 1, n)
                           if q in rows[j]["text"] and rows[j]["scene"] != r["scene"]
                           and (NAMING_RE.search(rows[j]["text"]) or inner[j])]
            desc = [rows[j]["sid"] for j in range(i) if re.search(r"[\u4e00-\u9fff]" + q[-1], rows[j]["text"]) and q not in rows[j]["text"]]
            blocks = [[later_named[0], d] for d in desc[-4:][::-1]] if later_named else []
            if len(blocks) > len(best):
                best = blocks
        return best
    if slot == "inscription_name":
        from .feature_index import extract_records
        sents = [{"sid": x["sid"], "chapter": int(x["sid"][1:3]), "text": x["text"]} for x in rows]
        recs = extract_records(sents)
        from .feature_index import nominate_appellation_conflicts
        for nom in nominate_appellation_conflicts(recs, "writing" if mode == "live" else "manuscript"):
            if nom["sid"] == sid:
                return _blocks([c["source_sid"] for c in nom["compared"] if c["same_family"] or c["same_raw"]])
        # candidate not nominated by the index: fall back to every inscription record visible
        vis = [x["source_sid"] for x in recs if x["attribute"] in ("inscription", "seal_text", "recarved")
               and x["source_sid"] != sid and (mode == "final" or idx.get(x["source_sid"], n) < i)]
        return _blocks(vis)
    raise ValueError(slot)
