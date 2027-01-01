"""comic_vision 對外 API。

    from comic_vision import analyze_comic
    result = analyze_comic(panel_dir, script_path=..., readme_path=..., out_dir=..., judge=None)

judge 是可插拔函式：judge(packet) -> {"verdict": "issue"|"ok"|"unsure", "type": ..., "message": ...}
packet 內含 image（格圖路徑）、必要時的 compare_images、ledger_facts、question。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import consistency, ledger as ledger_mod, lettering

PANEL_RE = re.compile(r"^p(\d{2})\.(jpg|jpeg|png)$", re.I)

VERSION = "comic_vision-0.1"


def list_panels(panel_dir: Path) -> List[Dict[str, Any]]:
    panel_dir = Path(panel_dir)
    out = []
    for p in sorted(panel_dir.iterdir()):
        m = PANEL_RE.match(p.name)
        if m:
            raw = panel_dir / "raw" / p.name
            out.append(dict(panel=f"p{m.group(1)}", panel_no=int(m.group(1)), path=str(p),
                            raw_path=str(raw) if raw.exists() else None))
    return out


def _expected_texts(script: Optional[Dict[str, Any]], readme: str) -> Dict[int, List[str]]:
    exp: Dict[int, List[str]] = {}
    if script:
        for p in script.get("panels", []):
            n = int(p["panel_no"])
            exp[n] = [b.get("text", "") for b in p.get("balloons", []) or []]
    return exp


def _contact_sheet(paths: List[str], out: str, width: int = 360, cols: int = 4) -> None:
    from PIL import Image, ImageDraw
    ims = [Image.open(p).convert("RGB") for p in paths]
    hs = [int(im.height * width / im.width) for im in ims]
    rows = (len(ims) + cols - 1) // cols
    rh = [max(hs[r * cols:(r + 1) * cols]) for r in range(rows)]
    sheet = Image.new("RGB", (width * cols, sum(rh)), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    y = 0
    for r in range(rows):
        for c in range(cols):
            k = r * cols + c
            if k < len(ims):
                sheet.paste(ims[k].resize((width, hs[k])), (width * c, y))
                d.rectangle((width * c + 4, y + 4, width * c + 52, y + 26), fill=(0, 0, 0))
                d.text((width * c + 8, y + 8), f"p{k+1:02d}", fill=(255, 255, 0))
        y += rh[r]
    sheet.save(out, quality=88)


def _detail_sheet(panels: List[Dict[str, Any]], out: str, cols: int = 3) -> None:
    """每格完整畫面以原尺寸排成 3 欄，供細節比對。"""
    from PIL import Image, ImageDraw
    tiles = []
    for p in panels:
        im = Image.open(p["path"]).convert("RGB")
        art = p.get("art")
        bottom = art.height if art is not None else int(im.height * 0.8)
        top = 54 if p["panel_no"] == 1 else 0
        tiles.append((p["panel"], im.crop((0, top, im.width, bottom))))
    w = 720
    rows = (len(tiles) + cols - 1) // cols
    rh = []
    for r in range(rows):
        rh.append(max(t.height for _, t in tiles[r * cols:(r + 1) * cols]))
    sheet = Image.new("RGB", (w * cols, sum(rh)), (255, 255, 255))
    d = ImageDraw.Draw(sheet)
    y = 0
    for r in range(rows):
        for c in range(cols):
            k = r * cols + c
            if k < len(tiles):
                sheet.paste(tiles[k][1], (w * c, y))
                d.rectangle((w * c + 4, y + 4, w * c + 60, y + 30), fill=(0, 0, 0))
                d.text((w * c + 8, y + 8), tiles[k][0], fill=(255, 255, 0))
        y += rh[r]
    sheet.save(out, quality=86)


def analyze_comic(panel_dir, script_path=None, readme_path=None, bible_path=None, model_sheet_dir=None,
                  out_dir=None, judge: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
                  ledger_mode: str = "flagged", use_tesseract: bool = True) -> Dict[str, Any]:
    t0 = time.time()
    panel_dir = Path(panel_dir)
    panels = list_panels(panel_dir)
    script = json.loads(Path(script_path).read_text("utf-8")) if script_path and Path(script_path).exists() else None
    readme = Path(readme_path).read_text("utf-8") if readme_path and Path(readme_path).exists() else ""
    bible = json.loads(Path(bible_path).read_text("utf-8")) if bible_path and Path(bible_path).exists() else None
    led = ledger_mod.build_ledger(script, readme, bible)
    expected = _expected_texts(script, readme)

    issues: List[Dict[str, Any]] = []
    candidates: List[Dict[str, Any]] = []
    ocr_dump: Dict[str, Any] = {}
    flagged: Dict[str, List[str]] = {}
    for p in panels:
        path = Path(p["path"])
        li, lc, lay = lettering.layout_checks(path, p["panel"])
        ti, tc, lines = lettering.text_checks(path, p["panel"], lay, expected.get(p["panel_no"]), use_tesseract)
        ai, ac, art = lettering.art_text_checks(path, p["panel"], p["panel_no"], lay)
        issues += li + ti + ai
        candidates += lc + tc + ac
        ocr_dump[p["panel"]] = dict(lines=lines, art=art)
        art_bottom = min([b["y0"] for b in lay["boxes"]], default=None)
        p["art"] = consistency.art_image(path, p["panel_no"], art_bottom - 4 if art_bottom else None)
        for c in lc + tc + ac:
            flagged.setdefault(p["panel"], []).append(f"{c['type']}：{c['message']}")

    E = consistency.panel_embeddings(panels)
    cons = consistency.consistency_candidates(panels, E)
    candidates += cons
    for c in cons:
        for lab in c.get("panels", []):
            flagged.setdefault(lab, []).append(f"{c['type']}：{c['message']}")
    refs = consistency.model_sheet_candidates(panels, Path(model_sheet_dir) if model_sheet_dir else None)

    # 跨格道具／角色一致性：程式無法可靠定位道具，改用一張全話縮圖聯絡表，讓視覺判讀一次比較全部格子
    sheet_path = None
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        sheet_path = str(Path(out_dir) / "contact-sheet.jpg")
        _contact_sheet([p["path"] for p in panels], sheet_path)
    packets: List[Dict[str, Any]] = []
    if sheet_path:
        tracked = [f"{c}：{'、'.join(v['signature_items'])}" for c, v in led["characters"].items() if v["signature_items"]]
        tracked += [f"道具：{x['name']}" for x in led["props"]]
        packets.append(dict(packet_id="sheet-consistency", kind="contact_sheet", panel="*",
                            image=sheet_path, ledger_facts=tracked[:20],
                            questions=[
                                "同一件道具（鍋、爐灶、武器、齒輪、弓）在不同格的造型、數量、細節是否一致？",
                                "同一角色的臉、服裝、固定特徵在各格是否一致？有沒有多出來的人物、手或重複的殘影？",
                                "有沒有某一格缺少該角色的招牌武器或特徵？",
                            ]))
    if sheet_path:
        detail_path = str(Path(out_dir) / "detail-sheet.jpg")
        _detail_sheet(panels, detail_path)
        packets.append(dict(packet_id="sheet-detail", kind="detail_sheet", panel="*",
                            image=detail_path, ledger_facts=tracked[:20],
                            questions=[
                                "放大後比較各格的道具細節：鍋身有沒有金色裂紋、爐灶是磚爐還是鐵架、齒輪有幾根輻條、武器是長戟還是弓或斧。",
                                "數一數人物、手、武器的數量：有沒有同一人物出現兩次、多出一隻手、同一角色同時帶兩把同類武器？箭有沒有箭頭？",
                            ]))
    packets += ledger_mod.build_packets(led, panels, flagged, mode=ledger_mode)
    ref_imgs = refs[0]["refs"] if refs else []
    for pk in packets:
        if ref_imgs:
            pk["model_sheet"] = ref_imgs
    # 跨格候選另外成包，附上相關格
    for k, c in enumerate(cons):
        packets.append(dict(packet_id=f"consistency-{k+1}", kind="cross_panel", panel=c["panel"],
                            compare_images=[next(p["path"] for p in panels if p["panel"] == lab) for lab in c["panels"]],
                            code_hints=[c["message"]], questions=[c["question"]]))
    # 文字候選成包（裁切區域）
    for k, c in enumerate([c for c in candidates if c["type"] in {"bad_line_break", "garbled_ui", "empty_ui", "simplified_glyph", "text_mismatch"}]):
        packets.append(dict(packet_id=f"text-{k+1}", kind="text_candidate", panel=c["panel"], type=c["type"],
                            image=next(p["path"] for p in panels if p["panel"] == c["panel"]),
                            bbox=c.get("bbox"), code_hints=[c["message"]], questions=[c.get("question", "")]))

    judged = []
    if judge is not None:
        for pk in packets:
            r = judge(pk) or {}
            judged.append(dict(packet_id=pk["packet_id"], **r))
            if r.get("verdict") == "issue":
                issues.append(dict(type=r.get("type") or pk.get("type") or pk["kind"], panel=pk["panel"],
                                   severity=r.get("severity", "warning"), source="ai",
                                   message=r.get("message", ""), packet_id=pk["packet_id"]))

    sent_panels = set()
    sent_images = set()
    for pk in packets:
        if pk.get("image"):
            sent_images.add(pk["image"])
            if pk["panel"] != "*":
                sent_panels.add(pk["panel"])
        for img in pk.get("compare_images", []) or []:
            sent_panels.add(Path(img).stem)
            sent_images.add(img)
    result = dict(
        version=VERSION,
        panel_dir=str(panel_dir),
        panels=[p["panel"] for p in panels],
        issues=issues,
        candidates=candidates,
        packets=packets,
        judged=judged,
        ledger=led,
        references=refs,
        cost=dict(
            panels=len(panels),
            packets=len(packets),
            images_sent_if_all_packets_judged=len(sent_images),
            panels_covered_by_single_panel_packets=len(sent_panels),
            sheet_images=sum(1 for pk in packets if pk["kind"] in {"contact_sheet", "detail_sheet"}),
            ledger_packets=sum(1 for pk in packets if pk["kind"] == "script_image_ledger"),
            seconds=round(time.time() - t0, 1),
        ),
        ocr=ocr_dump,
    )
    if out_dir:
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        (od / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), "utf-8")
        with (od / "judge_packets.jsonl").open("w", encoding="utf-8") as f:
            for pk in packets:
                f.write(json.dumps(pk, ensure_ascii=False, default=str) + "\n")
    return result
