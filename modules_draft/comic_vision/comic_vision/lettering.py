"""文字框排版與 OCR 文字檢查（程式優先，CPU）。

做法：
1. 找出每格下方（或畫面上）的淺色文字框，依墨跡列切出行，再依墨跡欄切出字。
2. 標點前空白：量「前一個字右緣到句尾標點左緣」的空白，和同一行一般字距比較。
3. 斷行拆詞：非末行若以非標點字結尾，列為候選，交給視覺判讀確認是否把詞拆開。
4. 文字溢出：墨跡超出文字框左右內緣。
5. OCR：RapidOCR（PP-OCRv4）負責找畫面內文字；Tesseract chi_tra 負責讀繁體字形。
   RapidOCR 的辨識模型常把繁體輸出成簡體（別→别、硯→砚），所以簡體字外漏與錯字
   以 Tesseract chi_tra 的結果為準，且只在它的信心足夠時才直接判定。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
MODEL_DIR = HERE.parent / "models"
TYPO_RESOURCE = HERE.parents[1] / "resources_draft" / "common_typos.json"

CJK_RE = re.compile(r"[\u3400-\u9fff]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{3,}")
ALLOWED_LATIN = {"boss", "lv", "hp", "mp", "exp", "npc", "ok", "ui"}


def load_char_maps() -> Dict[str, Dict[str, str]]:
    maps = {"simplified": {}, "typos": {}}
    if TYPO_RESOURCE.exists():
        data = json.loads(TYPO_RESOURCE.read_text("utf-8"))
        for item in data.get("simplified", []):
            if item.get("confidence", "high") == "high" and len(item.get("wrong", "")) == 1:
                maps["simplified"][item["wrong"]] = item.get("correct", "")
        for item in data.get("typos", []):
            if item.get("confidence", "high") == "high":
                maps["typos"][item["wrong"]] = item.get("correct", "")
    return maps


# ---------------------------------------------------------------- layout

def _row_groups(im: np.ndarray) -> List[Tuple[int, int]]:
    H = im.shape[0]
    med = np.median(im, axis=1)
    p90 = np.percentile(im, 90, axis=1)
    # 文字框位於畫面區（上方約 1280px＋標題列）之下；畫面內的淺色區域不算文字框
    rows = [y for y in range(max(int(H * 0.62), 1240), H)
            if p90[y] > 200 and ((im[y] < 140).mean() > 0.005 or med[y] > 180)]
    groups: List[Tuple[int, int]] = []
    if rows:
        s = p = rows[0]
        for y in rows[1:]:
            if y > p + 2:
                groups.append((s, p))
                s = y
            p = y
        groups.append((s, p))
    return [g for g in groups if g[1] - g[0] >= 40]


def lettering_layout(path: Path) -> Dict[str, Any]:
    """回傳文字框、行與字的幾何資料。"""
    gray = np.array(Image.open(path).convert("L"))
    H, W = gray.shape
    boxes = []
    for g in _row_groups(gray):
        sub = gray[g[0]:g[1] + 1]
        ink = sub < 140
        # 文字框左右邊界：框內淺色區域
        col_light = (sub > 200).mean(axis=0)
        xs = np.where(col_light > 0.5)[0]
        bx0, bx1 = (int(xs[0]), int(xs[-1])) if len(xs) else (0, W - 1)
        rowsum = ink[:, 45:W - 40].sum(axis=1)
        lines = []
        inr = False
        for k, v in enumerate(rowsum):
            if v > 0 and not inr:
                s = k
                inr = True
            if v == 0 and inr:
                lines.append((s, k - 1))
                inr = False
        if inr:
            lines.append((s, len(rowsum) - 1))
        out_lines = []
        for a, b in lines:
            if b - a < 12:
                continue
            L = ink[a:b + 1]
            cols = L.sum(axis=0)
            runs = []
            inr = False
            for x, v in enumerate(cols):
                if v > 0 and not inr:
                    s = x
                    inr = True
                if v == 0 and inr:
                    runs.append([s, x - 1])
                    inr = False
            if inr:
                runs.append([s, len(cols) - 1])
            # 去掉文字框左右邊框（貼邊且很高的直線）
            runs = [r for r in runs if not ((r[0] <= bx0 + 3 or r[1] >= bx1 - 3) and r[0] < 45 or r[1] > W - 45)]
            glyphs = []
            for r in runs:
                ys = np.where(L[:, r[0]:r[1] + 1].any(axis=1))[0]
                glyphs.append(dict(x0=int(r[0]), x1=int(r[1]), w=int(r[1] - r[0] + 1),
                                   top=int(ys[0]), bot=int(ys[-1]), h=int(ys[-1] - ys[0] + 1)))
            if glyphs:
                out_lines.append(dict(y0=int(g[0] + a), y1=int(g[0] + b), glyphs=glyphs))
        if out_lines:
            boxes.append(dict(y0=int(g[0]), y1=int(g[1]), x0=bx0, x1=bx1, lines=out_lines))
    return dict(width=W, height=H, boxes=boxes)


def _line_stats(gs: List[Dict[str, int]]) -> Tuple[float, float]:
    full = [x for x in gs if x["w"] >= 20]
    fw = float(np.median([x["w"] for x in full])) if full else 0.0
    fh = float(np.median([x["h"] for x in full])) if full else 0.0
    return fw, fh


def layout_checks(path: Path, panel: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """回傳 (程式直接判定的問題, 需判讀的候選, 版面資料)。"""
    lay = lettering_layout(path)
    issues: List[Dict[str, Any]] = []
    cands: List[Dict[str, Any]] = []
    for box in lay["boxes"]:
        text_lines = []
        for ln in box["lines"]:
            fw, fh = _line_stats(ln["glyphs"])
            ln["fw"], ln["fh"] = fw, fh
            if fh >= 26 and len(ln["glyphs"]) >= 2:
                text_lines.append(ln)
            # 標點前空白
            gs = ln["glyphs"]
            for k in range(1, len(gs)):
                e, pv = gs[k], gs[k - 1]
                if fh < 20:
                    continue
                small_low = e["w"] <= 12 and e["h"] <= 13 and e["top"] >= 0.25 * fh
                bang = e["w"] <= 0.6 * fw and e["h"] >= 0.6 * fh and e["top"] <= 0.2 * fh
                if not (small_low or bang):
                    continue
                gap = e["x0"] - pv["x1"] - 1
                prev_is_dot = pv["w"] <= 6 and pv["h"] <= 6
                if gap >= 18 and not prev_is_dot:
                    issues.append(dict(
                        type="space_before_punct", panel=panel, severity="warning", source="rule",
                        bbox=[e["x0"] - gap - pv["w"], ln["y0"], e["x1"], ln["y1"]],
                        message=f"句尾標點前多出空白（墨跡間距 {gap}px，一般標點前約 12–15px）",
                    ))
            # 文字溢出文字框
            if gs and (gs[0]["x0"] < box["x0"] + 6 or gs[-1]["x1"] > box["x1"] - 6):
                issues.append(dict(
                    type="text_overflow", panel=panel, severity="warning", source="rule",
                    bbox=[box["x0"], ln["y0"], box["x1"], ln["y1"]],
                    message="文字太靠近或超出文字框邊緣",
                ))
        # 斷行：非末行以非標點結尾
        for k, ln in enumerate(text_lines[:-1]):
            gs = ln["glyphs"]
            e = gs[-1]
            fw, fh = ln["fw"], ln["fh"]
            ends_punct = e["w"] <= 0.75 * fw
            if not ends_punct:
                nxt = text_lines[k + 1]
                cands.append(dict(
                    type="bad_line_break", panel=panel, severity="warning", source="candidate",
                    bbox=[0, max(0, ln["y0"] - 6), lay["width"], nxt["y1"] + 6],
                    message="這一行在非標點處換行，可能把詞或詞組拆開",
                    question="這兩行之間的換行，是否把一個詞或固定詞組拆成兩行（例如「若有／冤屈」「巷／子」）？若只是句子自然的停頓處，回答否。",
                ))
    return issues, cands, lay


# ---------------------------------------------------------------- OCR

_RAPID = None


def rapid_ocr(image: np.ndarray) -> List[Tuple[List[float], str, float]]:
    global _RAPID
    if _RAPID is None:
        from rapidocr_onnxruntime import RapidOCR
        kw = {}
        det = MODEL_DIR / "ch_PP-OCRv4_det_infer.onnx"
        if det.exists():
            kw = dict(det_model_path=str(det), rec_model_path=str(MODEL_DIR / "ch_PP-OCRv4_rec_infer.onnx"),
                      cls_model_path=str(MODEL_DIR / "ch_ppocr_mobile_v2.0_cls_infer.onnx"))
        _RAPID = RapidOCR(**kw)
    res, _ = _RAPID(image)
    out = []
    for box, txt, score in (res or []):
        xs = [b[0] for b in box]
        ys = [b[1] for b in box]
        out.append(([float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))], txt, float(score)))
    return out


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def tesseract_line(crop: Image.Image, lang: str = "chi_tra") -> Tuple[str, float]:
    """回傳 (文字, 平均信心 0–100)。"""
    if not tesseract_available():
        return "", 0.0
    if crop.height < 60:
        s = 60 / crop.height
        crop = crop.resize((max(1, int(crop.width * s)), 60), Image.LANCZOS)
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "c.png"
        crop.save(p)
        r = subprocess.run(["tesseract", str(p), "stdout", "-l", lang, "--psm", "7", "tsv"],
                           capture_output=True, text=True, timeout=120)
    words, confs = [], []
    for line in r.stdout.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) >= 12 and parts[11].strip():
            words.append(parts[11].strip())
            try:
                confs.append(float(parts[10]))
            except ValueError:
                pass
    return "".join(words), (sum(confs) / len(confs) if confs else 0.0)


def ocr_lettering_lines(path: Path, lay: Dict[str, Any], use_tesseract: bool = True) -> List[Dict[str, Any]]:
    rgb = Image.open(path).convert("RGB")
    out = []
    for bi, box in enumerate(lay["boxes"]):
        for ln in box["lines"]:
            gs = ln["glyphs"]
            x0 = max(0, gs[0]["x0"] - 6)
            x1 = min(rgb.width, gs[-1]["x1"] + 6)
            crop = rgb.crop((x0, max(0, ln["y0"] - 4), x1, ln["y1"] + 5))
            rec: Dict[str, Any] = dict(box=bi, bbox=[x0, ln["y0"], x1, ln["y1"]], crop=crop)
            rr = rapid_ocr(np.array(crop))
            rec["rapid"] = "".join(t for _, t, _ in rr)
            rec["rapid_score"] = min([s for _, _, s in rr], default=0.0)
            if use_tesseract:
                t, c = tesseract_line(crop)
                rec["tess"], rec["tess_conf"] = t, c
            out.append(rec)
    return out


def text_checks(path: Path, panel: str, lay: Dict[str, Any], expected: Optional[List[str]] = None,
                use_tesseract: bool = True) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """文字框內的錯字、簡體字外漏、與腳本文字不符。"""
    maps = load_char_maps()
    issues: List[Dict[str, Any]] = []
    cands: List[Dict[str, Any]] = []
    lines = ocr_lettering_lines(path, lay, use_tesseract)
    for rec in lines:
        tess = rec.get("tess", "")
        rapid = rec.get("rapid", "")
        conf = rec.get("tess_conf", 0.0)
        simp_t = [ch for ch in tess if ch in maps["simplified"]]
        simp_r = [ch for ch in rapid if ch in maps["simplified"]]
        if simp_t:
            issues.append(dict(type="simplified_glyph", panel=panel, severity="error", source="rule",
                               bbox=rec["bbox"], message=f"疑似簡體字：{'、'.join(simp_t)}（Tesseract chi_tra 讀作「{tess}」）"))
        elif simp_r and use_tesseract and conf >= 60 and tess:
            pass  # RapidOCR 會把繁體轉簡體輸出，Tesseract 讀到繁體時不列
        elif simp_r and not use_tesseract:
            cands.append(dict(type="simplified_glyph", panel=panel, severity="warning", source="candidate",
                              bbox=rec["bbox"], message=f"RapidOCR 輸出簡體字 {'、'.join(simp_r)}，需看圖確認",
                              question="圖上這幾個字是簡體字嗎？"))
        for wrong, correct in maps["typos"].items():
            if wrong and wrong in tess and conf >= 70:
                issues.append(dict(type="typo", panel=panel, severity="warning", source="rule", bbox=rec["bbox"],
                                   message=f"疑似錯字「{wrong}」，建議「{correct}」（Tesseract：「{tess}」）"))
    public = [{k: v for k, v in rec.items() if k != "crop"} for rec in lines]
    if expected and use_tesseract:
        cands += _consensus_diff(panel, lines, expected)
    if expected:
        joined = "".join((rec.get("tess") or rec.get("rapid") or "") for rec in lines)
        norm = lambda s: re.sub(r"[\s，。！？、；：,.!?;:「」『』《》…—\-（）()]", "", s)
        jn = norm(joined)
        for exp in expected:
            en = norm(exp)
            if len(en) < 4:
                continue
            # 以字元覆蓋率判斷腳本文字是否出現在圖上
            hit = sum(1 for ch in set(en) if ch in jn) / max(1, len(set(en)))
            if hit < 0.6:
                cands.append(dict(type="text_mismatch", panel=panel, severity="warning", source="candidate",
                                  bbox=None, message=f"腳本／旁白文字「{exp}」在圖上的文字框中找不到相近內容（字元覆蓋 {hit:.0%}）",
                                  question=f"圖上的文字是否就是「{exp}」？若圖上文字被改寫或漏字，請指出。"))
    return issues, cands, public


def art_text_checks(path: Path, panel: str, panel_no: int, lay: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """畫面內文字：亂碼、簡體字、介面空白。"""
    rgb = Image.open(path).convert("RGB")
    top = 54 if panel_no == 1 else 0
    art_bottom = min([b["y0"] for b in lay["boxes"]], default=rgb.height) - 4
    art = rgb.crop((0, 0, rgb.width, max(art_bottom, top + 100)))
    maps = load_char_maps()
    issues: List[Dict[str, Any]] = []
    cands: List[Dict[str, Any]] = []
    found: List[Dict[str, Any]] = []
    for scale in (1, 2):
        img = art if scale == 1 else art.resize((art.width * scale, art.height * scale), Image.LANCZOS)
        for bb, txt, score in rapid_ocr(np.array(img)):
            bb = [v / scale for v in bb]
            if panel_no == 1 and bb[1] < 54:
                # 標題列
                found.append(dict(bbox=bb, text=txt, score=score, scale=scale, title=True))
                continue
            if any(_iou(bb, f["bbox"]) > 0.5 for f in found):
                continue
            found.append(dict(bbox=bb, text=txt, score=score, scale=scale))
    for f in found:
        txt = f["text"]
        latin = [w for w in LATIN_WORD_RE.findall(txt) if w.lower() not in ALLOWED_LATIN]
        if latin and f["score"] >= 0.5:
            cands.append(dict(type="garbled_ui", panel=panel, severity="warning", source="candidate",
                              bbox=[round(v) for v in f["bbox"]],
                              message=f"畫面內出現拉丁字母字串「{txt}」，可能是生成的亂碼",
                              question="這段文字是看得懂的內容，還是生成圖片時產生的亂碼或偽文字？"))
        simp = [ch for ch in txt if ch in maps["simplified"]]
        if simp and CJK_RE.search(txt):
            # 以 Tesseract 再讀一次該區域
            x0, y0, x1, y1 = [int(v) for v in f["bbox"]]
            crop = art.crop((max(0, x0 - 4), max(0, y0 - 4), min(art.width, x1 + 4), min(art.height, y1 + 4)))
            tess, conf = tesseract_line(crop)
            simp_t = [ch for ch in tess if ch in maps["simplified"]]
            if simp_t and conf >= 60:
                issues.append(dict(type="simplified_glyph", panel=panel, severity="error", source="rule",
                                   bbox=[x0, y0, x1, y1], message=f"畫面內文字疑似簡體字：{'、'.join(simp_t)}（「{tess}」）"))
            elif not tess:
                cands.append(dict(type="simplified_glyph", panel=panel, severity="warning", source="candidate",
                                  bbox=[x0, y0, x1, y1], message=f"畫面內文字「{txt}」含簡體字形 {'、'.join(simp)}（RapidOCR 可能自行轉簡體），需看圖確認",
                                  question="圖上這幾個字是簡體字嗎？"))
    # 介面空白：青色全息面板內沒有可讀文字，且有橫向佔位線
    ui = cyan_panels(np.array(art).astype(int))
    for u in ui:
        inside = [f for f in found if _center_in(f["bbox"], u["bbox"]) and CJK_RE.search(f["text"])]
        x0, y0, x1, y1 = u["bbox"]
        w, h = x1 - x0, y1 - y0
        panel_like = 0.6 <= w / max(1, h) <= 3.0 and w <= 0.6 * art.width
        if not inside and u["hline_rows"] >= 2 and panel_like:
            cands.append(dict(type="empty_ui", panel=panel, severity="warning", source="candidate",
                              bbox=u["bbox"], message=f"青色介面面板內沒有可讀文字，且有 {u['hline_rows']} 條橫向線條，可能是空白佔位介面",
                              question="這個介面面板上是否只有佔位線條而沒有可讀資訊？若劇情需要讀者讀到介面內容，這就是缺陷。"))
        u["ocr_inside"] = [f["text"] for f in inside]
    return issues, cands, [dict(found=found, ui=ui)]


def _iou(a, b) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _center_in(inner, outer) -> bool:
    cx, cy = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] - 4 <= cx <= outer[2] + 4 and outer[1] - 4 <= cy <= outer[3] + 4


def cyan_panels(art: np.ndarray) -> List[Dict[str, Any]]:
    from scipy import ndimage
    r, g, b = art[..., 0], art[..., 1], art[..., 2]
    cyan = (b > 110) & (g > 100) & (b - r > 45) & (g - r > 25)
    cyan = ndimage.binary_closing(cyan, iterations=3)
    lab, n = ndimage.label(cyan)
    out = []
    lum = art.mean(axis=2)
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        h = sl[0].stop - sl[0].start
        w = sl[1].stop - sl[1].start
        area = int((lab[sl] == k).sum())
        if not (w >= 60 and h >= 40 and area >= 800):
            continue
        fill = area / float(w * h)
        if fill < 0.25:
            continue
        sub = lum[sl]
        rows = []
        for y in range(sub.shape[0]):
            row = sub[y]
            if (row > np.median(row) + 30).mean() > 0.35:
                rows.append(y)
        groups = 0
        prev = -10
        for y in rows:
            if y > prev + 2:
                groups += 1
            prev = y
        out.append(dict(bbox=[int(sl[1].start), int(sl[0].start), int(sl[1].stop), int(sl[0].stop)],
                        fill=round(fill, 2), hline_rows=groups))
    return out


def _consensus_diff(panel: str, lines: List[Dict[str, Any]], expected: List[str]) -> List[Dict[str, Any]]:
    """兩個 OCR 引擎都和腳本文字不同、而且彼此讀到同一個不同的字時，列為候選。

    單一引擎的誤讀很常見（Tesseract 會把「冤屈」讀成「冤屆」，RapidOCR 會輸出簡體），
    所以只有兩邊一致時才值得看圖。後來的版本若刻意改寫台詞，也會出現在這裡，需對照圖上文字判斷。
    """
    import difflib
    strip = lambda t: re.sub(r"[\s，。！？、；：,.!?;:「」『』《》…—\-（）()‧·]", "", t or "")
    E = strip("".join(expected))
    T = strip("".join(r.get("tess", "") for r in lines))
    R = strip("".join(r.get("rapid", "") for r in lines))
    if len(E) < 4 or not T or not R:
        return []

    def subs(X: str):
        out = []
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, E, X, autojunk=False).get_opcodes():
            if op == "replace" and i2 - i1 <= 3 and j2 - j1 <= 4:
                out.append((E[i1:i2], X[j1:j2]))
        return out

    st, sr = subs(T), subs(R)
    hits = [x for x in st if x in sr]
    # 兩邊都不同但讀法不同：若 RapidOCR 的差異只是繁簡轉換，不算
    maps = load_char_maps()
    simp_to_trad = maps["simplified"]
    hits = [h for h in hits if "".join(simp_to_trad.get(c, c) for c in h[1]) != h[0]]
    if not hits:
        return []
    desc = "、".join(f"腳本「{a}」圖上讀作「{b}」" for a, b in hits)
    return [dict(type="text_differs_from_script", panel=panel, severity="warning", source="candidate",
                 bbox=None, message=f"兩個 OCR 引擎都讀到與腳本不同的字：{desc}",
                 question="圖上的文字和腳本不同，是錯字，還是後來刻意改寫的台詞？若是錯字請指出。")]
