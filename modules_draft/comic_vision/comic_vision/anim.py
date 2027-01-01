"""動畫影格檢查：用 ffmpeg 場景偵測抽關鍵影格，再套用漫畫的同一套檢查。

流程：
1. ffmpeg select='gt(scene,閾值)' 抽出鏡頭切換處的影格，另以固定間隔補抽，避免長鏡頭沒有樣本。
2. 每個關鍵影格當成一格，跑文字 OCR（含字幕）、跨格向量一致性、視覺帳本封包。
3. 字幕：若字幕是燒在畫面上，對下方字幕區 OCR，並用影格時間戳估計每句字幕的出現與消失時間；
   口型與字幕的對時需要嘴部動作偵測，目前只輸出字幕時間軸供判讀，不自動判定口型。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


def extract_keyframes(video: Path, out_dir: Path, scene_threshold: float = 0.3, every_seconds: float = 1.0) -> List[Dict[str, Any]]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    video = Path(video)
    scene_dir = out_dir / "scene"
    tick_dir = out_dir / "tick"
    scene_dir.mkdir(exist_ok=True)
    tick_dir.mkdir(exist_ok=True)
    cmd = ["ffmpeg", "-hide_banner", "-i", str(video), "-vf", f"select='gt(scene,{scene_threshold})',showinfo", "-vsync", "vfr", str(scene_dir / "s%03d.jpg")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    times = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    frames = []
    for k, p in enumerate(sorted(scene_dir.glob("s*.jpg"))):
        frames.append(dict(path=str(p), time=times[k] if k < len(times) else None, kind="scene"))
    cmd2 = ["ffmpeg", "-hide_banner", "-y", "-i", str(video), "-vf", f"fps=1/{every_seconds}", str(tick_dir / "t%03d.jpg")]
    subprocess.run(cmd2, capture_output=True, text=True)
    for k, p in enumerate(sorted(tick_dir.glob("t*.jpg"))):
        frames.append(dict(path=str(p), time=round(k * every_seconds, 3), kind="tick"))
    frames.sort(key=lambda f: (f["time"] is None, f["time"] or 0))
    (out_dir / "keyframes.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1), "utf-8")
    return frames


def subtitle_timeline(frames: List[Dict[str, Any]], band_top_ratio: float = 0.75) -> List[Dict[str, Any]]:
    """對每個抽樣影格的下方字幕區做 OCR，合併相鄰且文字相同的影格成字幕段。"""
    import numpy as np
    from PIL import Image
    from . import lettering
    rows = []
    for f in frames:
        im = Image.open(f["path"]).convert("RGB")
        band = im.crop((0, int(im.height * band_top_ratio), im.width, im.height))
        res = lettering.rapid_ocr(np.array(band))
        text = "".join(t for _, t, s in res if s >= 0.5)
        rows.append(dict(time=f["time"], text=text))
    segments: List[Dict[str, Any]] = []
    for r in rows:
        if not r["text"]:
            continue
        if segments and segments[-1]["text"] == r["text"]:
            segments[-1]["end"] = r["time"]
        else:
            segments.append(dict(text=r["text"], start=r["time"], end=r["time"]))
    return segments
