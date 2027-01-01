"""可選的 OpenAI 相容 API 判讀介面（只使用 Python 標準函式庫）。

用法：
  export DIAOLONG_API_KEY="你的金鑰"
  ./diaolong judge out/ai_requests.jsonl --out out/ai_responses.jsonl

可搭配 OpenAI、OpenRouter、Ollama（http://localhost:11434/v1）、vLLM 或其他相容端點使用。
金鑰一律從環境變數讀取，不會寫死在程式或設定檔裡。
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

SYSTEM_PROMPT = (
    "你是小說與劇本的細節核對審稿員。"
    "請根據提供的正文片段、帳本摘錄與審稿問題，只回報有明確原文證據的問題。"
    "回覆必須是純 JSON 物件，格式為："
    '{"diagnostics": [{"code": "規則代碼", "severity": "error|warning|info", '
    '"location": "Ch.<章號> P<段號>", "quote_anchor": "逐字引用原文 6~25 字", '
    '"message": "具體說明矛盾或錯誤"}]}。'
    "若該封包沒有問題，回傳 {\"diagnostics\": []}。不要輸出多餘解釋文字。"
)


def _extract_json_object(text: str) -> Dict[str, Any]:
    text = text.strip()
    # 移除常見的 Markdown 程式碼圍欄
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        text = m.group(1).strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        obj = json.loads(text[start : end + 1])
        if isinstance(obj, dict):
            return obj
    return {"diagnostics": []}


def call_openai_compatible(
    prompt: str,
    *,
    api_base: str,
    model: str,
    api_key: str,
    timeout_sec: int = 120,
    temperature: float = 0.1,
) -> Dict[str, Any]:
    """呼叫 OpenAI 相容的 /chat/completions 端點並解析回傳的 JSON。"""
    url = api_base.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"API 呼叫失敗（HTTP {exc.code}）：{detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"無法連線至 API 端點 {url}：{exc.reason}") from exc

    choices = body.get("choices") or []
    content = choices[0].get("message", {}).get("content", "") if choices else ""
    return _extract_json_object(content)


def resolve_api_key(api_key_env: str = "DIAOLONG_API_KEY") -> str:
    key = os.environ.get(api_key_env) or os.environ.get("OPENAI_API_KEY") or ""
    if not key.strip():
        raise RuntimeError(
            f"找不到 API 金鑰：請先設定環境變數 {api_key_env}（或 OPENAI_API_KEY）。"
            "如果使用本機 Ollama，可隨意設定例如 DIAOLONG_API_KEY=ollama。"
        )
    return key.strip()


def judge_requests_file(
    requests_path: Path,
    out_path: Path,
    *,
    api_base: str = "https://api.openai.com/v1",
    model: str = "gpt-4o-mini",
    api_key_env: str = "DIAOLONG_API_KEY",
    timeout_sec: int = 120,
    temperature: float = 0.1,
    caller: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """逐行讀取 ai_requests.jsonl，呼叫 AI 判讀，寫出 ai_responses.jsonl。"""
    if not requests_path.is_file():
        raise FileNotFoundError(f"找不到封包檔案：{requests_path}")
    api_key = "" if caller is not None else resolve_api_key(api_key_env)
    rows = [json.loads(line) for line in requests_path.read_text("utf-8").splitlines() if line.strip()]
    results: List[Dict[str, Any]] = []
    total_diags = 0
    for row in rows:
        prompt = (
            f"檢查代碼：{row.get('check_code', '')}\n"
            f"位置：{row.get('location', '')}\n\n"
            f"【審稿問題】\n{row.get('question', '')}\n\n"
            f"【封包內容】\n{row.get('span', '')}"
        )
        if caller is not None:
            parsed = caller(prompt)
        else:
            parsed = call_openai_compatible(
                prompt,
                api_base=api_base,
                model=model,
                api_key=api_key,
                timeout_sec=timeout_sec,
                temperature=temperature,
            )
        diags = parsed.get("diagnostics") if isinstance(parsed, dict) else []
        if not isinstance(diags, list):
            diags = []
        total_diags += len(diags)
        results.append({
            "content_hash": row.get("content_hash", ""),
            "check_code": row.get("check_code", ""),
            "location": row.get("location", ""),
            "diagnostics": diags,
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in results) + ("\n" if results else ""),
        "utf-8",
    )
    return {
        "requests_processed": len(rows),
        "diagnostics_proposed": total_diags,
        "out_path": str(out_path),
    }
