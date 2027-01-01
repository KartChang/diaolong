"""固定特徵清單階段。

依設定圖的固定特徵，為每一格產生：
- 放大的局部圖（上半部、下半部，以及左右兩半），讓耳朵缺口、輻條、疤痕這類細節看得清楚；
- 一張相鄰 3–4 格的橫向比較條，右側附上設定圖；
- 一張左右鏡像對照圖，供判斷角色朝向與左右特徵是否被水平翻轉；
- 結構化問題清單，每一題都可以回答「符合」「不符合」「看不到」「不適用」。

程式不直接判定特徵對錯。它只負責把該看的地方放大、排好，並把問題列清楚。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageDraw, ImageOps

from .api import list_panels
from .traits import load_traits, model_sheet_images
from .inventory import derive_items, reference_for, is_pattern_trait

ANSWERS = ["符合", "不符合", "看不到", "不適用"]


def _label(im: Image.Image, text: str) -> Image.Image:
    out = im.copy()
    d = ImageDraw.Draw(out)
    d.rectangle((4, 4, 12 + 9 * len(text), 26), fill=(0, 0, 0))
    d.text((8, 8), text, fill=(255, 255, 0))
    return out


def _zoom_crops(panel_path: str, out_dir: Path, panel: str) -> List[Dict[str, Any]]:
    im = Image.open(panel_path).convert("RGB")
    w, h = im.size
    regions = {
        "top": (0, 0, w, int(h * 0.55)),
        "bottom": (0, int(h * 0.45), w, h),
        "left": (0, 0, w // 2 + w // 10, h),
        "right": (w // 2 - w // 10, 0, w, h),
    }
    jobs = []
    for name, box in regions.items():
        crop = im.crop(box)
        scale = 2 if name in {"top", "bottom"} else 2
        crop = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
        path = out_dir / f"{panel}-zoom-{name}.jpg"
        _label(crop, f"{panel} {name}").save(path, quality=88)
        jobs.append(dict(region=name, image=str(path), box=list(box), scale=scale))
    return jobs


def _fit_height(im: Image.Image, height: int) -> Image.Image:
    return im.resize((max(1, int(im.width * height / im.height)), height), Image.LANCZOS)


def _adjacent_strip(panels: List[Dict[str, Any]], idx: int, refs: List[str], out: Path, height: int = 640) -> str:
    start = max(0, min(idx - 1, len(panels) - 4))
    window = panels[start:start + 4]
    tiles = []
    for p in window:
        im = Image.open(p["path"]).convert("RGB")
        tag = p["panel"] + (" *" if p["panel"] == panels[idx]["panel"] else "")
        tiles.append(_label(_fit_height(im, height), tag))
    for r in refs[:2]:
        im = Image.open(r).convert("RGB")
        tiles.append(_label(_fit_height(im, height), "model " + Path(r).stem))
    W = sum(t.width for t in tiles) + 6 * (len(tiles) - 1)
    sheet = Image.new("RGB", (W, height), (255, 255, 255))
    x = 0
    for t in tiles:
        sheet.paste(t, (x, 0))
        x += t.width + 6
    sheet.save(out, quality=86)
    return str(out)


def _mirror_pair(panel_path: str, panel: str, refs: List[str], out: Path, height: int = 720) -> str:
    im = Image.open(panel_path).convert("RGB")
    tiles = [_label(_fit_height(im, height), panel + " original"),
             _label(_fit_height(ImageOps.mirror(im), height), panel + " mirrored")]
    for r in refs[:1]:
        tiles.append(_label(_fit_height(Image.open(r).convert("RGB"), height), "model " + Path(r).stem))
    W = sum(t.width for t in tiles) + 6 * (len(tiles) - 1)
    sheet = Image.new("RGB", (W, height), (255, 255, 255))
    x = 0
    for t in tiles:
        sheet.paste(t, (x, 0))
        x += t.width + 6
    sheet.save(out, quality=86)
    return str(out)


def _questions(panel: str, traits: Dict[str, Any]) -> List[Dict[str, Any]]:
    qs = []
    n = 0
    for subject, items in traits.get("subjects", {}).items():
        for t in items:
            n += 1
            side_note = "左右以角色自己的左右為準，先判斷角色朝向，再換算到畫面的左右。" if t.get("sided") else ""
            qs.append(dict(
                question_id=f"{panel}-T{n:02d}",
                panel=panel,
                subject=subject,
                trait_id=t["trait_id"],
                trait=t["text"],
                region=t.get("region", "whole"),
                expects_absence=bool(t.get("expects_absence")),
                question=f"{panel} 裡的「{subject}」是否符合固定特徵「{t['text']}」？{side_note}若這一格沒有「{subject}」，或該部位被遮住、不在畫面內，回答「不適用」或「看不到」。",
                answer_choices=ANSWERS,
            ))
        if any(t.get("sided") for t in items):
            n += 1
            qs.append(dict(
                question_id=f"{panel}-M{n:02d}",
                panel=panel,
                subject=subject,
                trait_id=f"{subject}-mirror",
                trait="左右鏡像檢查",
                region="whole",
                question=f"看 {panel} 的原圖與左右鏡像對照圖：「{subject}」面向哪一邊？依它的朝向，有左右之分的固定特徵應該落在畫面哪一側？實際位置是否相反，像是角色或整格被水平翻轉？",
                answer_choices=["沒有翻轉", "疑似水平翻轉", "看不到", "不適用"],
            ))
    return qs


COMPARE_HEIGHT = 900


def _font(size: int):
    from PIL import ImageFont
    for fp in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
               "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"):
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _caption(im: Image.Image, text: str) -> Image.Image:
    """在圖片上方加一條標題列，標題可以是中文。"""
    bar = 40
    out = Image.new("RGB", (im.width, im.height + bar), (20, 20, 20))
    out.paste(im, (0, bar))
    ImageDraw.Draw(out).text((10, 6), text, fill=(255, 230, 80), font=_font(24))
    return out


def _panel_views(panel_path: str, height: int = COMPARE_HEIGHT) -> Image.Image:
    """成品這一側：左邊放整格，右邊上下放上半部與下半部的放大圖，避免主體剛好落在某一半之外。"""
    im = Image.open(panel_path).convert("RGB")
    w, h = im.size
    full = _fit_height(im, height)
    half_h = (height - 6) // 2
    top = _fit_height(im.crop((0, 0, w, int(h * 0.55))), half_h)
    bottom = _fit_height(im.crop((0, int(h * 0.45), w, h)), half_h)
    right_w = max(top.width, bottom.width)
    out = Image.new("RGB", (full.width + 6 + right_w, height), (255, 255, 255))
    out.paste(full, (0, 0))
    out.paste(top, (full.width + 6, 0))
    out.paste(bottom, (full.width + 6, half_h + 6))
    return out


def _reference_view(ref: Dict[str, Any], height: int = COMPARE_HEIGHT) -> Image.Image:
    im = Image.open(ref["image"]).convert("RGB")
    if ref.get("crop"):
        x, y, cw, ch = ref["crop"]
        im = im.crop((x, y, x + cw, y + ch))
    view = _fit_height(im, height)
    if view.width > height * 2:  # 太寬的設定圖縮到合理寬度
        view = view.resize((height * 2, max(1, int(view.height * height * 2 / view.width))), Image.LANCZOS)
    return view


def _compare_image(panel_path: str, panel: str, ref: Dict[str, Any], out: Path) -> str:
    left = _caption(_panel_views(panel_path), "成品 " + panel + "（整格＋上下放大）")
    right = _caption(_reference_view(ref), "設定圖 " + ref["label"])
    H = max(left.height, right.height)
    sheet = Image.new("RGB", (left.width + 8 + right.width, H), (255, 255, 255))
    sheet.paste(left, (0, 0))
    sheet.paste(right, (left.width + 8, 0))
    sheet.save(out, quality=88)
    return str(out)


PRESENCE_ANSWERS = ["符合", "不符合", "看不到", "不適用"]


def _extra_questions(panel: str, traits: Dict[str, Any], items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """穿戴物與攜帶物的「有沒有出現」、武器的「是否完整」，以及配角的顏色與樣式。"""
    qs: List[Dict[str, Any]] = []
    for k, it in enumerate(items, 1):
        subject, name = it["subject"], it["item"]
        qs.append(dict(
            question_id=f"{panel}-P{k:02d}",
            panel=panel, subject=subject, trait_id=f"{subject}-item-{name}",
            trait=f"{name}是否出現", kind="presence", item=name,
            question=(f"{panel} 裡如果有「{subject}」，他（牠）身上或手上的「{name}」有沒有出現？"
                      f"請只看「{name}」本身在不在，不要因為同一個角色的其他服裝或配件正確，就回答符合。"
                      f"「{subject}」不在畫面內回答「不適用」；該部位被遮住、被文字框蓋住或在畫面外回答「看不到」；"
                      f"應該有卻沒有出現，回答「不符合」。"),
            answer_choices=PRESENCE_ANSWERS,
        ))
        if it.get("weapon"):
            qs.append(dict(
                question_id=f"{panel}-C{k:02d}",
                panel=panel, subject=subject, trait_id=f"{subject}-complete-{name}",
                trait=f"{name}是否完整", kind="completeness", item=name,
                question=(f"{panel} 裡「{subject}」的「{name}」是否從頭到尾完整？"
                          f"請沿著整件武器從一端看到另一端，並和設定圖、相鄰格比較長度，"
                          f"確認沒有中途斷掉、變短、缺少尖端或刃，也沒有被畫成短武器。"
                          f"武器不在畫面內回答「不適用」；只露出一部分、無法判斷全長時回答「看不到」。"),
                answer_choices=PRESENCE_ANSWERS,
            ))
    subjects = list(traits.get("subjects", {}).keys())
    protagonist = subjects[0] if subjects else None
    n = 0
    for subject, rows in traits.get("subjects", {}).items():
        text = "。".join(t["text"] for t in rows)
        checks = []
        if any(w in text for w in ["石頭", "石像", "風化"]):
            checks.append(("顏色與明暗", f"「{subject}」身體和臉的顏色、明暗與表面質感，是否和設定圖相同？請注意是否明顯偏黑、偏暗，或表面紋路和設定圖不同。"))
        if "胸口" in text and "齒輪" in text:
            checks.append(("胸口齒輪樣式", f"「{subject}」胸口齒輪的樣式（中心形狀、外圈齒形、顏色）是否和設定圖同一款？也請和相鄰格比較，樣式是否一致。"))
        if any(w in text for w in ["疤", "舊傷", "殘端"]):
            checks.append(("疤痕樣式", f"「{subject}」的疤痕或舊傷，樣子是否和設定圖相同？請注意是否被畫成縫線、針腳、圓形接頭，或位置、形狀和設定圖不同。"))
        if subject != protagonist and any(w in text for w in ["臉", "面具"]):
            checks.append(("臉部樣式", f"「{subject}」的臉型與臉部表面是否和設定圖相同？請注意臉部中央是否多了設定沒有的接縫、稜線或紋路。"))
        for label, q in checks:
            n += 1
            qs.append(dict(
                question_id=f"{panel}-S{n:02d}",
                panel=panel, subject=subject, trait_id=f"{subject}-style-{label}",
                trait=label, kind="style", compare_reference=True,
                question=f"{panel}：{q}「{subject}」不在畫面內回答「不適用」；看不清楚回答「看不到」。",
                answer_choices=PRESENCE_ANSWERS,
            ))
    return qs


def build_trait_checklist(panel_dir, out_dir, model_sheet_dir=None, traits_path=None) -> Dict[str, Any]:
    panel_dir = Path(panel_dir)
    out_dir = Path(out_dir)
    crops_dir = out_dir / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)
    panels = list_panels(panel_dir)
    traits = load_traits(Path(traits_path) if traits_path else None, Path(model_sheet_dir) if model_sheet_dir else None)
    refs = model_sheet_images(Path(model_sheet_dir) if model_sheet_dir else None)
    # 比較條只附一張主要設定圖，避免多張參考圖把每一格縮得太小
    primary = [r for r in refs if Path(r).stem == "model-sheet"] or refs[:1]
    items = derive_items(traits)
    subjects_order = list(traits.get("subjects", {}).keys())
    protagonist = subjects_order[0] if subjects_order else None
    jobs = []
    questions: List[Dict[str, Any]] = []
    for i, p in enumerate(panels):
        zooms = _zoom_crops(p["path"], crops_dir, p["panel"])
        strip = _adjacent_strip(panels, i, primary, crops_dir / f"{p['panel']}-adjacent.jpg")
        mirror = _mirror_pair(p["path"], p["panel"], primary, crops_dir / f"{p['panel']}-mirror.jpg")
        qs = _questions(p["panel"], traits)
        for q in qs:
            q.setdefault("kind", "mirror" if q["trait"] == "左右鏡像檢查" else "trait")
        qs += _extra_questions(p["panel"], traits, items)
        compares: Dict[str, str] = {}
        for q in qs:
            if not refs:
                break
            wants = q.get("compare_reference") or q["kind"] in {"presence", "completeness"} or (
                q["kind"] == "trait" and is_pattern_trait({"text": q["trait"]}))
            if q["kind"] == "trait" and any(w in q["trait"] for w in ["爐", "灶", "鍋"]):
                wants = True  # 爐灶與鍋具的造型要和設定圖並排比對
            if q["kind"] == "trait" and q["subject"] != protagonist and q.get("region") in {"head", "torso", "pattern"}:
                wants = True  # 配角的臉和身體特徵也附上設定圖並排
            if not wants:
                continue
            ref = reference_for(q["subject"], q["trait"] + q.get("item", ""), refs, traits,
                                Path(model_sheet_dir) if model_sheet_dir else None)
            if not ref:
                continue
            key = q["subject"] + "|" + Path(ref["image"]).stem + "|" + str(ref.get("crop"))
            if key not in compares:
                safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in Path(ref["image"]).stem)
                compares[key] = _compare_image(p["path"], p["panel"], ref,
                                               crops_dir / f"{p['panel']}-compare-{len(compares) + 1:02d}-{safe}.jpg")
            q["compare_image"] = compares[key]
            q["reference_image"] = ref["image"]
            q["compare_reference"] = True
        questions += qs
        jobs.append(dict(
            job_id=f"trait-{p['panel']}",
            panel=p["panel"],
            panel_image=p["path"],
            zoom_crops=zooms,
            adjacent_strip=strip,
            mirror_pair=mirror,
            model_sheets=refs,
            compare_images=sorted(set(compares.values())),
            question_ids=[q["question_id"] for q in qs],
        ))
    result = dict(
        stage="fixed_trait_checklist",
        panel_dir=str(panel_dir),
        traits_source=traits.get("source"),
        subjects={k: [t["text"] for t in v] for k, v in traits.get("subjects", {}).items()},
        model_sheets=refs,
        items=items,
        jobs=jobs,
        questions=questions,
        cost=dict(panels=len(panels), jobs=len(jobs),
                  images=sum(1 + len(j["zoom_crops"]) + 2 + len(j["compare_images"]) for j in jobs),
                  compare_images=sum(len(j["compare_images"]) for j in jobs),
                  questions=len(questions)),
    )
    (out_dir / "trait_checklist.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    lines = ["# 固定特徵檢查問題", "", f"設定來源：{traits.get('source')}", ""]
    for subject, items in result["subjects"].items():
        lines.append(f"## {subject}")
        for t in items:
            lines.append(f"- {t}")
        lines.append("")
    current = None
    for q in questions:
        if q["panel"] != current:
            current = q["panel"]
            lines += ["", f"## {current}", ""]
        line = f"- {q['question_id']}：{q['question']}（{'／'.join(q['answer_choices'])}）"
        if q.get("compare_image"):
            line += f"　請看並排比對圖：crops/{Path(q['compare_image']).name}"
        lines.append(line)
    (out_dir / "questions.md").write_text("\n".join(lines) + "\n", "utf-8")
    return result
