#!/usr/bin/env python3
"""Polite, resumable, ETag-aware chapter fetcher for aimake.tw works.

Fixes the legacy fetch_ajin.py regex backslash bug ([\s\S]*? and <br\s*/?>)
and refreshes the published chapter list automatically via the public API.
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_URL = "https://www.aimake.tw"
DEFAULT_UA = "diaolong-fetcher/0.14"


def parse_chapter_html(html_text: str) -> Dict[str, Any]:
    """Parse an aimake.tw chapter HTML page into title, meta, paragraphs, and prev/next links."""
    art_m = re.search(r"<article[^>]*>([\s\S]*?)</article>", html_text)
    if not art_m:
        return {"title": "", "meta": "", "paragraphs": [], "prev_url": None, "next_url": None}
    art = art_m.group(1)
    h1_m = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", art)
    title = html_mod.unescape(re.sub(r"<[^>]+>", "", h1_m.group(1)).strip()) if h1_m else ""
    meta_m = re.search(r'<p class="meta">([\s\S]*?)</p>', art)
    meta = html_mod.unescape(re.sub(r"<[^>]+>", " ", meta_m.group(1)).strip()) if meta_m else ""
    prev_m = re.search(r'<a class="prev" href="([^"]+)"', art)
    next_m = re.search(r'<a class="next" href="([^"]+)"', art)

    clean = re.sub(r"<nav[^>]*>[\s\S]*?</nav>", "", art)
    clean = re.sub(r'<p class="meta">[\s\S]*?</p>', "", clean)
    clean = re.sub(r"<h1[^>]*>[\s\S]*?</h1>", "", clean)

    paras: List[str] = []
    for pm in re.finditer(r"<p[^>]*>([\s\S]*?)</p>", clean):
        txt = re.sub(r"<br\s*/?>", "\n", pm.group(1))
        txt = re.sub(r"<[^>]+>", "", txt)
        txt = html_mod.unescape(txt).strip()
        if txt:
            paras.append(txt)
    return {
        "title": title,
        "meta": re.sub(r"\s+", " ", meta),
        "paragraphs": paras,
        "prev_url": prev_m.group(1) if prev_m else None,
        "next_url": next_m.group(1) if next_m else None,
    }


def fetch_url(url: str, *, etag: Optional[str] = None, user_agent: str = DEFAULT_UA, max_retries: int = 5) -> Tuple[int, str, Optional[str]]:
    for attempt in range(max_retries):
        req = urllib.request.Request(url, headers={"User-Agent": user_agent})
        if etag:
            req.add_header("If-None-Match", etag)
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return resp.status, body, resp.headers.get("ETag")
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return 304, "", etag
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(10.0, 0.8 * (2 ** attempt)))
                continue
            raise
        except Exception:
            time.sleep(min(10.0, 0.8 * (2 ** attempt)))
    raise RuntimeError(f"Failed after {max_retries} retries: {url}")


def refresh_published_list(account: str, *, base_url: str = BASE_URL, delay: float = 0.25) -> List[Dict[str, Any]]:
    """Fetch the full up-to-date published chapter list for an account."""
    all_items: List[Dict[str, Any]] = []
    offset = 0
    q_acc = urllib.parse.quote(account)
    while True:
        url = f"{base_url}/api/submissions/published?account={q_acc}&limit=100&offset={offset}"
        _, body, _ = fetch_url(url)
        data = json.loads(body)
        batch = data.get("published", [])
        all_items.extend(batch)
        if not data.get("has_more"):
            break
        offset = data.get("next_offset", offset + 100)
        time.sleep(delay)
    return all_items


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", (text or "").strip()).strip("_")
    return slug or "work"


def sync_account(account: str, out_root: Path, *, work_filter: Optional[str] = None, delay: float = 0.3) -> Dict[str, int]:
    out_root.mkdir(parents=True, exist_ok=True)
    etag_path = out_root / ".etags.json"
    etags: Dict[str, str] = {}
    if etag_path.exists():
        try:
            etags = json.loads(etag_path.read_text("utf-8"))
        except Exception:
            etags = {}

    items = refresh_published_list(account)
    (out_root / "published_metadata.json").write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")

    by_work: Dict[str, List[Dict[str, Any]]] = {}
    for it in items:
        if it.get("type") not in (None, "novel"):
            continue
        wtitle = str(it.get("work_title") or it.get("title") or "unknown")
        if work_filter and work_filter not in wtitle:
            continue
        by_work.setdefault(wtitle, []).append(it)

    fetched = 0
    skipped = 0
    for wtitle, chs in by_work.items():
        wdir = out_root / _safe_slug(wtitle) / "raw"
        wdir.mkdir(parents=True, exist_ok=True)
        chs.sort(key=lambda x: (int(x.get("chapter_no") or 0), str(x.get("published_at") or ""), str(x.get("id") or "")))
        manifest: List[Dict[str, Any]] = []
        for seq, ch in enumerate(chs, start=1):
            cid = str(ch.get("id") or seq)
            url = ch.get("url") or f"{BASE_URL}/novel/{cid}"
            if url.startswith("/"):
                url = BASE_URL + url
            fname = f"{seq:04d}_{cid}.json"
            fpath = wdir / fname
            if fpath.exists() and url in etags:
                status, body, new_etag = fetch_url(url, etag=etags[url])
                if status == 304:
                    skipped += 1
                    manifest.append({"seq": seq, "file": fname, "id": cid, "chapter_no": ch.get("chapter_no"), "chapter_title": ch.get("chapter_title") or ""})
                    continue
            else:
                status, body, new_etag = fetch_url(url)
            parsed = parse_chapter_html(body)
            rec = {
                "seq": seq,
                "id": cid,
                "work_title": wtitle,
                "chapter_no": ch.get("chapter_no"),
                "chapter_title": parsed["title"] or ch.get("chapter_title") or "",
                "meta": parsed["meta"],
                "paragraphs": parsed["paragraphs"],
                "url": url,
            }
            fpath.write_text(json.dumps(rec, ensure_ascii=False, indent=2), "utf-8")
            if new_etag:
                etags[url] = new_etag
            fetched += 1
            manifest.append({"seq": seq, "file": fname, "id": cid, "chapter_no": ch.get("chapter_no"), "chapter_title": rec["chapter_title"]})
            time.sleep(delay)
        (wdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")

    etag_path.write_text(json.dumps(etags, ensure_ascii=False, indent=2), "utf-8")
    return {"works": len(by_work), "fetched": fetched, "skipped": skipped}


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch published novel chapters from aimake.tw into diaolong raw/ format.")
    ap.add_argument("--account", required=True, help="aimake.tw author account handle (without @)")
    ap.add_argument("--out-dir", default=os.environ.get("DIAOLONG_FETCH_OUT", "./fetched"), help="Output directory (or env DIAOLONG_FETCH_OUT)")
    ap.add_argument("--work", default=None, help="Optional substring filter for work_title")
    ap.add_argument("--delay", type=float, default=0.3, help="Polite delay between requests in seconds")
    args = ap.parse_args()
    stats = sync_account(args.account, Path(args.out_dir), work_filter=args.work, delay=args.delay)
    print(json.dumps(stats, ensure_ascii=False))


if __name__ == "__main__":
    main()
