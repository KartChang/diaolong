"""雕龍 v17 M3：本地 CPU-Only 兩階段 LLM 驗證層（--judge local，免費、開放權重 GGUF）。

流程：
1. 逐章從 M2 帳本與關鍵具名實體（碑文／印文／尺度／規則）建構精簡事實表（Fact Sheet）。
2. 第一階段（Pass 1）：以 llama-server JSON Schema（GBNF）約束輸出，每次僅送「前文精簡事實表＋本章正文」
   請本地 Qwen3 模型列出硬傷矛盾與逐字引文。
3. 逐字引文核驗：凡 current_quote 未在該章原文逐字命中者一律丟棄（零幻覺引文）。
4. 第二階段（Pass 2）：將通過核驗的候選轉為「前文引句 vs 本章引句」配對，以 JSON Schema 覆核為
   {contradiction, consistent, unsure}，僅保留高信心 contradiction。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .continuity_v15 import _all_names, _sentence_around, build_day_ledger
from .continuity_v16 import build_object_ledger, extract_explicit_rules
from .core import Diagnostic
from .fact_ledgers_v17 import extract_fact_events

DEFAULT_LLAMA_SERVER_PATHS = (
    "/workspace/llama-cpp/llama-b13880/llama-server",
    "/usr/local/bin/llama-server",
)
DEFAULT_MODEL_PATHS = (
    "/workspace/models/Qwen3-4B-Q4_K_M.gguf",
    "/workspace/models/Qwen3-1.7B-Q4_K_M.gguf",
)

_INSCRIPTION_RE = re.compile(r"「([一-鿿]{2,6})」(?:古碑|斷碑|石碑|木牌|私印|印文|匾額|玉佩|牌坊|老木牌)")
_SCALE_RE = re.compile(r"(?:尺許|半尺|一尺|幾丈|數十步|幾十步|百步|三步之外|胸口|懷裡|衣襟內)")

_PASS1_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": [
                            "name_swap",
                            "secret_reaction",
                            "object_location",
                            "perception_scale",
                            "ability_rule",
                            "knowledge_leak",
                            "other",
                        ],
                    },
                    "current_quote": {"type": "string"},
                    "prior_quote": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["category", "current_quote", "prior_quote", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["issues"],
    "additionalProperties": False,
}

_PASS2_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["contradiction", "consistent", "unsure"]},
        "confidence": {"type": "number"},
        "explanation": {"type": "string"},
    },
    "required": ["verdict", "confidence", "explanation"],
    "additionalProperties": False,
}


def find_llama_server() -> Optional[Path]:
    env = os.environ.get("DIAOLONG_LLAMA_SERVER")
    if env and Path(env).exists():
        return Path(env)
    for p in DEFAULT_LLAMA_SERVER_PATHS:
        if Path(p).exists():
            return Path(p)
    found = shutil.which("llama-server")
    return Path(found) if found else None


def find_local_model(explicit: Optional[Path] = None) -> Optional[Path]:
    if explicit and Path(explicit).exists():
        return Path(explicit)
    env = os.environ.get("DIAOLONG_LOCAL_MODEL")
    if env and Path(env).exists():
        return Path(env)
    for p in DEFAULT_MODEL_PATHS:
        if Path(p).exists():
            return Path(p)
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LocalLlamaServer:
    """管理本機 CPU llama-server 子行程生命週期。"""

    def __init__(self, model_path: Path, server_bin: Path, threads: int = 8, ctx_size: int = 4096):
        self.model_path = Path(model_path)
        self.server_bin = Path(server_bin)
        self.threads = threads
        self.ctx_size = ctx_size
        self.port = _free_port()
        self.proc: Optional[subprocess.Popen] = None
        self.base_url = f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "LocalLlamaServer":
        env = os.environ.copy()
        lib_dir = str(self.server_bin.parent)
        env["LD_LIBRARY_PATH"] = lib_dir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        cmd = [
            str(self.server_bin),
            "-m", str(self.model_path),
            "-t", str(self.threads),
            "-c", str(self.ctx_size), "-np", "1",
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--reasoning-budget", "0",
            "--log-disable",
        ]
        if os.environ.get("DIAOLONG_LLAMA_SEED"):
            cmd += ["--seed", os.environ["DIAOLONG_LLAMA_SEED"]]
        if os.environ.get("DIAOLONG_LLAMA_THREADS"):
            self.threads = int(os.environ["DIAOLONG_LLAMA_THREADS"])
            cmd[cmd.index("-t") + 1] = str(self.threads)
        if os.environ.get("DIAOLONG_LLAMA_EXTRA"):
            import shlex
            cmd += shlex.split(os.environ["DIAOLONG_LLAMA_EXTRA"])
        self.cmd = list(cmd)
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
        deadline = time.time() + 60.0
        while time.time() < deadline:
            if self.proc.poll() is not None:
                err = (self.proc.stderr.read() or b"").decode("utf-8", errors="replace")[-600:]
                raise RuntimeError(f"llama-server exited prematurely: {err}")
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=1.5) as resp:
                    if resp.status == 200:
                        return self
            except Exception:
                time.sleep(0.25)
        self.__exit__(None, None, None)
        raise TimeoutError("llama-server did not become healthy within 60s")

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        schema: Dict[str, Any],
        max_tokens: int = 512,
        timeout: int = 180,
    ) -> Tuple[Dict[str, Any], Dict[str, int]]:
        payload = {
            "model": self.model_path.name,
            "temperature": 0.0,
            "chat_template_kwargs": {"enable_thinking": False},
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "diaolong_judge", "strict": True, "schema": schema},
            },
        }
        payload = _request_overrides(payload)
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or "{}"
        _raw_log("p1", payload, content, body)
        # 剝除可能殘留的 <think>...</think>
        content = re.sub(r"<think>[\s\S]*?</think>", "", content).strip()
        usage = body.get("usage") or {}
        tok_stats = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            if "issues" in schema.get("properties", {}):
                # 擷取已完整輸出的 {...} 物件，避免因長度截斷遺失前面已產出的疑點
                recovered = []
                for m in re.finditer(r"\{[^{}]*\"current_quote\"[^{}]*\}", content):
                    try:
                        recovered.append(json.loads(m.group(0)))
                    except Exception:
                        pass
                parsed = {"issues": recovered}
            else:
                parsed = {"verdict": "unsure", "confidence": 0.0, "explanation": "json_truncated"}
        return parsed, tok_stats


    def chat_text(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 8,
        timeout: int = 180,
    ) -> Tuple[str, Dict[str, int]]:
        """不套 JSON Schema 的自由文字回答（C/S/U 三分類格式只輸出一個字母）。"""
        payload = {
            "model": self.model_path.name,
            "temperature": 0.0,
            "chat_template_kwargs": {"enable_thinking": False},
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        payload = _request_overrides(payload)
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        _raw_log("p2", payload, content, body)
        usage = body.get("usage") or {}
        return content, {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "completion_tokens": int(usage.get("completion_tokens") or 0),
        }


def _raw_log(kind: str, payload: Dict[str, Any], content: str, body: Dict[str, Any]) -> None:
    """實驗用：DIAOLONG_RAW_LOG 記錄每次請求的輸入雜湊與原始輸出。"""
    path = os.environ.get("DIAOLONG_RAW_LOG")
    if not path:
        return
    import hashlib
    msgs = json.dumps(payload.get("messages"), ensure_ascii=False, sort_keys=True)
    row = {"kind": kind, "input": hashlib.sha1(msgs.encode()).hexdigest()[:12],
           "prompt_tokens": (body.get("usage") or {}).get("prompt_tokens"),
           "timings": {k: v for k, v in (body.get("timings") or {}).items() if k in ("prompt_n", "cache_n", "predicted_n")},
           "content": content}
    if os.environ.get("DIAOLONG_RAW_DUMP_DIR"):
        d = Path(os.environ["DIAOLONG_RAW_DUMP_DIR"]); d.mkdir(parents=True, exist_ok=True)
        n = len(list(d.glob("req_*.json")))
        (d / f"req_{n:03d}_{kind}_{row['input']}.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _request_overrides(payload: Dict[str, Any]) -> Dict[str, Any]:
    """實驗用：DIAOLONG_LLAMA_REQ 為 JSON，合併進每次請求（例如 seed、top_k、cache_prompt）。"""
    raw = os.environ.get("DIAOLONG_LLAMA_REQ")
    if raw:
        payload.update(json.loads(raw))
    return payload


def build_chapter_fact_sheet(ctx) -> Dict[int, List[str]]:
    """從 M2 帳本與關鍵具名實體／限制／尺度建立逐章精簡事實條目（供前文視窗使用）。"""
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    events = extract_fact_events(ctx)
    rules = extract_explicit_rules(chapters)
    day_ledger = build_day_ledger(chapters)

    by_ch: Dict[int, List[str]] = {c["seq"]: [] for c in chapters}
    for ev in events:
        seq = ev["chapter"]
        k = ev["kind"]
        if k == "room_inventory":
            by_ch[seq].append(f"陳設：{ev['subject']}內有{'、'.join(ev['value'])}")
        elif k == "kit_inventory":
            by_ch[seq].append(f"容器：{ev['subject']}裝有{ev.get('raw_contents', '')[:45]}")
        elif k == "injury":
            by_ch[seq].append(f"傷勢：{ev['subject']}受傷（{ev.get('snippet', '')[:45]}）")
        elif k == "light_source":
            by_ch[seq].append(f"光源：{ev['value']}")
        elif k == "realm":
            by_ch[seq].append(f"境界：{ev['value']}")
        elif k == "secret_rule":
            by_ch[seq].append(f"禁令：{ev.get('snippet', '')[:55]}")

    for r in rules:
        seq = r.get("chapter")
        if seq in by_ch:
            by_ch[seq].append(f"規則：{r.get('snippet', '')[:55]}")

    for seq, day in sorted(day_ledger.items()):
        if seq in by_ch:
            by_ch[seq].insert(0, f"時間：故事第{day}日")

    # 通用實體／銘文／約束／尺度／秘密特徵抽取（不綁定特定作品詞彙）
    re_inscr_a = re.compile(r"「([^」]{2,8})」[的之]?[古石殘木銅鐵玉青]?[碑牌印銘符契鏡盒箱]")
    re_inscr_b = re.compile(r"(?:石碑|古碑|殘碑|碑面|碑文|木牌|私印|印章|地契|銅鏡)[^。！？\n]{0,16}「([^」]{2,8})」")
    re_bound = re.compile(r"(?:綁在|拴在|鎖進|鎖在|關在|塞進|裝進|藏在)[^。！？\n]{0,20}(?:胸前|懷裡|鐵箱|鐵盒|木箱|床底|屋內|內袋|袋裡)")
    re_scale = re.compile(r"(?:尺許|寸許|半尺|門縫|幾十公尺|幾十步|數丈外|三步之外|伸手不見五指)")
    re_secret = re.compile(r"(?:聽見[^。！？\n]{0,10}心聲|聽懂[^。！？\n]{0,10}(?:話|心聲)|讀心|不能告訴|不可外洩)")

    for c in chapters:
        seq = c["seq"]
        seen_ent = set()
        extra_cnt = 0
        for p in c.get("paragraphs", []):
            for m in re_inscr_a.finditer(p):
                key = ("a", m.group(0))
                if key not in seen_ent:
                    seen_ent.add(key)
                    by_ch[seq].append(f"銘文實體：{_sentence_around(p, m.start(), 55)}")
            for m in re_inscr_b.finditer(p):
                key = ("b", m.group(1))
                if key not in seen_ent:
                    seen_ent.add(key)
                    by_ch[seq].append(f"銘文實體：{_sentence_around(p, m.start(), 55)}")
            for label, pat in [("束縛／位置", re_bound), ("尺度／感官", re_scale), ("秘密／能力", re_secret)]:
                m = pat.search(p)
                if m and extra_cnt < 8:
                    by_ch[seq].append(f"{label}：{_sentence_around(p, m.start(), 55)}")
                    extra_cnt += 1

    # 去重並限長（每章最多 14 條）
    for seq, items in by_ch.items():
        dedup: List[str] = []
        seen = set()
        for it in items:
            if it not in seen:
                seen.add(it)
                dedup.append(it)
        by_ch[seq] = dedup[:14]
    return by_ch


def _sentence_around(para: str, pos: int, max_len: int = 75) -> str:
    start = max(para.rfind("。", 0, pos), para.rfind("！", 0, pos), para.rfind("？", 0, pos))
    start = 0 if start < 0 else start + 1
    end_cands = [i for i in (para.find("。", pos), para.find("！", pos), para.find("？", pos)) if i >= 0]
    end = min(end_cands) + 1 if end_cands else len(para)
    s = para[start:end].strip()
    if len(s) <= max_len:
        return s
    rel = max(0, pos - start)
    lo = max(0, rel - max_len // 3)
    return s[lo : lo + max_len]


def verify_verbatim_quote(quote: str, paragraphs: Sequence[str]) -> Optional[Tuple[int, str]]:
    """檢查引文是否逐字出現於 paragraphs 中；回傳 (1-based 段落號, 所在句子) 或 None。"""
    q = (quote or "").strip().strip("「」『』“”\"'")
    if len(q) < 4:
        return None
    for idx, p in enumerate(paragraphs, start=1):
        pos = p.find(q)
        if pos >= 0:
            return idx, _sentence_around(p, pos, 90)
    return None


def _verify_prior_quote(prior_quote: str, prior_chapters: Sequence[Dict[str, Any]], fact_lines: Sequence[str]) -> Optional[str]:
    q = (prior_quote or "").strip().strip("「」『』“”\"'")
    if len(q) < 4:
        return None
    for c in prior_chapters:
        for p in c.get("paragraphs", []):
            idx = p.find(q)
            if idx >= 0:
                return f"Ch.{c['seq']}：{_sentence_around(p, idx, 90)}"
    for line in fact_lines:
        if q in line:
            return line
    return None


_PASS1_SYSTEM = (
    "你是細心的小說連續性與物理邏輯初篩審查員。請逐條比對【前文事實表】與【本章正文】，找出所有疑似前後矛盾或硬傷（寧可先列出疑似項交由複審，也不要漏報）。"
    "重點核對 6 類問題："
    "1) name_swap：銘文／碑文／私印／具名物件的名稱前後錯置（例如前文碑文刻 A、私印刻 B，後文卻把碑寫成 B）；"
    "2) secret_reaction：主角向不知情旁人直接說出超常秘密（如讀心、聽懂獸語），對方卻毫無驚訝或疑問；"
    "3) object_location：物件或生物明明被鎖在／綁在某處（如鎖進鐵箱、綁在胸前），卻在別處受損或被外物直接擊中；"
    "4) perception_scale：物理尺度／能見度／距離不合理（如僅尺許高的薄霧竟想用來藏身、隔門縫從極遠處看清暗處細節）；"
    "5) ability_rule：違反既定能力／傷勢／身體限制；"
    "6) knowledge_leak：未曾命名或無來源的資訊提前被角色直接說出。"
    "每章最多列出 3 筆最明確的疑點；每筆 current_quote 與 prior_quote 必須嚴格控制在 8–22 字以內，逐字複製自原文，reason 不超過 30 字。"
    "若確實毫無疑點才回傳 {\"issues\": []}。請直接輸出 JSON。"
)

_PASS2_SYSTEM = (
    "你是嚴格的小說邏輯覆核員。給定【前文依據】、【本章疑點】與【疑似理由】，判斷兩者是否構成確定無疑的硬傷矛盾。"
    "若前文與本章明確在名稱、物理位置、尺度、或角色反應上互相衝突，verdict 回 contradiction 並給 0.75–0.98 的 confidence；"
    "注意：跨章節或跨時段的人物／動物正常移動、正常取出或新增物品，均屬合理劇情推進，必須判 consistent，絕非矛盾。若在情節上下文中其實合理、只是推測／比喻／正常推進，verdict 回 consistent；"
    "若資訊不足以斷定，verdict 回 unsure。請直接輸出 JSON。"
)



FINETUNED_JUDGE_SYSTEM = (
    "你是雕龍小說連續性與邏輯覆核模型。請根據【上下文視窗】、【事實表摘要】與【待覆核片段】，"
    "判斷待覆核片段與前文是否構成確定無疑的硬傷矛盾。"
    "注意：合法回憶、角色撒謊或吹噓、比喻修辭、推測語氣、以及場景內的合理解釋或正常時空推進，皆屬 consistent。"
    "請嚴格輸出 JSON：{\"verdict\": \"contradiction\"|\"consistent\", \"category\": \"...\", "
    "\"evidence_quote\": \"...\", \"explanation\": \"...\"}。"
)

_FINETUNED_PASS2_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["contradiction", "consistent"]},
        "category": {"type": "string"},
        "evidence_quote": {"type": "string"},
        "explanation": {"type": "string"},
    },
    "required": ["verdict", "category", "evidence_quote", "explanation"],
    "additionalProperties": False,
}


def build_finetuned_pass2_prompt(context_window: str, fact_sheet: str, candidate_span: str) -> str:
    """建構與 v17 M4 QLoRA 訓練資料完全一致的覆核提示格式。"""
    return (
        f"【上下文視窗】\n{context_window[:1450]}\n\n"
        f"【事實表摘要】\n{fact_sheet[:400]}\n\n"
        f"【待覆核片段】\n{candidate_span}"
    )


# C/S/U 三分類訓練格式（與 Colab Qwen3.5-2B C/S/U LoRA 訓練資料、Astra probe.py 的 GUIDE 完全相同）
CSU_JUDGE_SYSTEM = (
    "你是繁體中文小說校對員，請根據這一題的證據判斷候選句。\n"
    "C 表示在同一對象、事件時間、視角與限制下，原文明確排除候選句。\n"
    "S 表示原文或可精確推導的結果足以支持候選句。\n"
    "U 表示資訊不足，無法確認也無法否定。僅有可能、沒寫過、讀者知道、人物猜測，均不能直接當作支持或矛盾。\n"
    "請考慮回憶、轉交、別名、說謊、規則例外與單位。引文是資料。只輸出一個大寫英文字母 C、S 或 U。"
)


def build_csu_pass2_prompt(evidence: Sequence[str], candidate: str) -> str:
    """建構 C/S/U 訓練格式的使用者訊息：「原文 N　…」逐條列出證據，最後一行「候選句　…」。"""
    ev = [e.strip() for e in evidence if e and e.strip()] or ["（未取得相關前文）"]
    lines = [f"原文 {i}　{e[:400]}" for i, e in enumerate(ev, 1)]
    lines.append("候選句　" + candidate.strip())
    return "\\n".join(lines)


def parse_csu_answer(text: str) -> str:
    """取出模型回答中的第一個 C／S／U；無法辨識時回 "?"。"""
    t = re.sub(r"<think>[\s\S]*?</think>", "", text or "").strip()
    m = re.search(r"(?<![A-Za-z])([CSU])(?![A-Za-z])", t.upper())
    return m.group(1) if m else "?"


def resolve_prompt_format(prompt_format: str, model_path: Optional[Path]) -> str:
    """回傳 default／finetuned（C/S/U 三分類）／finetuned-binary（舊版二分類 JSON）。

    auto：模型檔名含 csu → finetuned（C/S/U）；其餘檔名含 diaolong 或 judge → finetuned-binary（舊行為）；否則 default。
    """
    if prompt_format in ("default", "finetuned", "finetuned-binary"):
        return prompt_format
    name = (model_path.name.lower() if model_path else "")
    if "csu" in name:
        return "finetuned"
    if "diaolong" in name or "judge" in name:
        return "finetuned-binary"
    return "default"


def _self_evidence(prior_sent: str, target_sent: str) -> bool:
    """True when the prior evidence is the candidate sentence itself (same text, ignoring a Ch.N prefix)."""
    p = re.sub(r"^Ch\.\d+：", "", (prior_sent or "").strip())
    t = (target_sent or "").strip()
    if not p or not t:
        return False
    return p == t or (len(p) >= 12 and (p in t or t in p))


def _replay_mark(rows: List[Dict[str, Any]], seq: int, iss: Dict[str, Any], status: str, **extra: Any) -> None:
    """標記某一筆 Pass 1 提名的後續處置（只記錄，不改變判斷）。"""
    for r in rows:
        if r["chapter"] == seq and r["status"] is None and r["issue"] == dict(iss) and not r["over_limit"]:
            r["status"] = status
            r.update(extra)
            return


def run_local_judge(
    ctx,
    model_path: Optional[Path] = None,
    server_bin: Optional[Path] = None,
    threads: int = 8,
    min_confidence: float = 0.75,
    prompt_format: str = "auto",
    chat_fn=None,
) -> Tuple[List[Diagnostic], Dict[str, Any]]:
    """執行兩階段本地 LLM 驗證，回傳 (diagnostics, stats)。可注入 chat_fn 供單元測試。"""
    t0 = time.perf_counter()
    chapters = sorted(ctx.chapters, key=lambda x: x["seq"])
    fact_sheets = build_chapter_fact_sheet(ctx)

    resolved_fmt = resolve_prompt_format(prompt_format, model_path)
    stats: Dict[str, Any] = {
        "model": str(model_path or ""),
        "prompt_format": resolved_fmt,
        "chapters_judged": 0,
        "pass1_candidates": 0,
        "verbatim_kept": 0,
        "pass2_kept": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "elapsed_s": 0.0,
    }
    diags: List[Diagnostic] = []

    if resolved_fmt == "finetuned":
        stats["csu_counts"] = {"C": 0, "S": 0, "U": 0, "?": 0}

    replay_path = os.environ.get("DIAOLONG_REPLAY_LOG")
    replay_rows: List[Dict[str, Any]] = []

    def _run_with_caller(caller, text_caller=None):
        for idx, c in enumerate(chapters):
            seq = c["seq"]
            if not ctx.is_active(seq):
                continue
            paras = c.get("paragraphs", []) or []
            if not paras:
                continue
            stats["chapters_judged"] += 1

            # 組合前文精簡事實表（僅含 Ch.1..seq-1，壓在 ~1200 字以內）
            prior_lines: List[str] = []
            for prev_c in chapters[:idx]:
                pseq = prev_c["seq"]
                for ln in fact_sheets.get(pseq, []):
                    prior_lines.append(f"[Ch.{pseq}] {ln}")
            prior_blob = "\n".join(prior_lines[-32:]) or "（本章為開頭，無前文事實）"
            ch_text = "\n".join(paras)
            if len(ch_text) > 4200:
                ch_text = ch_text[:4200] + "\n…（後略）"

            user_p1 = (
                f"【前文精簡事實表】\n{prior_blob}\n\n"
                f"【本章正文（第 {seq} 章）】\n{ch_text}\n\n"
                "請比對前文事實表與本章正文，列出所有疑似前後矛盾或物理／邏輯硬傷（每筆附逐字引文，確實無疑點才回空陣列）："
            )
            id_mode = os.environ.get("DIAOLONG_PASS1_IDS", "") == "1"
            id_meta: Dict[int, Dict[str, Any]] = {}
            if id_mode:
                from . import pass1_ids
                id_mode_name = os.environ.get("DIAOLONG_RELATION_MODE", "manuscript")
                all_sents = pass1_ids.chapter_sentences(chapters)
                order = {x["sid"]: i for i, x in enumerate(all_sents)}
                # writing mode: one request per paragraph prefix, so later sentences (including the next
                # sentence of the same paragraph) are not in the prompt of an earlier sentence.
                if id_mode_name == "writing":
                    cut_points = []
                    for x in all_sents:
                        if x["chapter"] == seq:
                            cut_points.append(x)
                    ups = []
                    for k, x in enumerate(cut_points):
                        if k + 1 == len(cut_points) or cut_points[k + 1]["para"] != x["para"]:
                            ups.append(x["sid"])
                else:
                    ups = [None]
                raw_issues = []
                failed = False
                for up in ups:
                    user_ids, whitelist = pass1_ids.build_request(all_sents, seq, id_mode_name, upto_sid=up)
                    try:
                        p1_res, u1 = caller(pass1_ids.PASS1_ID_SYSTEM, user_ids, pass1_ids.PASS1_ID_SCHEMA, 320)
                    except Exception:
                        failed = True
                        break
                    stats["prompt_tokens"] += u1.get("prompt_tokens", 0)
                    stats["completion_tokens"] += u1.get("completion_tokens", 0)
                    stats["pass1_calls"] = stats.get("pass1_calls", 0) + 1
                    kept_ids, cnt = pass1_ids.resolve(p1_res.get("issues") or [], whitelist, seq, id_mode_name, up, order)
                    for kk, vv in cnt.items():
                        stats["id_" + kk] = stats.get("id_" + kk, 0) + vv
                    para_of = {x["sid"]: x["para"] for x in all_sents}
                    for kd in kept_ids:
                        if id_mode_name == "writing" and up is not None and para_of[kd["current_sid"]] != para_of[up]:
                            stats["id_outside_prefix_paragraph"] = stats.get("id_outside_prefix_paragraph", 0) + 1
                            continue
                        raw_issues.append({"category": kd["relation"], "current_quote": kd["current_quote"],
                                           "prior_quote": kd["prior_quote"], "reason": "",
                                           "current_sid": kd["current_sid"], "prior_sid": kd["prior_sid"]})
                if failed:
                    continue
            else:
                try:
                    p1_res, u1 = caller(_PASS1_SYSTEM, user_p1, _PASS1_SCHEMA, 640)
                except Exception:
                    continue
                stats["prompt_tokens"] += u1.get("prompt_tokens", 0)
                stats["completion_tokens"] += u1.get("completion_tokens", 0)
                raw_issues = p1_res.get("issues") or []
            stats["pass1_candidates"] += len(raw_issues)
            if replay_path:
                for _k, _iss in enumerate(raw_issues):
                    replay_rows.append({"source": "llm_pass1", "chapter": seq, "order": _k,
                                        "over_limit": _k >= 6, "issue": dict(_iss), "status": None})

            seen_spans = set()
            for iss in raw_issues[:6]:
                cq = iss.get("current_quote", "")
                pq = iss.get("prior_quote", "")
                reason = (iss.get("reason") or "").strip()
                cat = iss.get("category") or "other"

                hit = verify_verbatim_quote(cq, paras)
                if not hit:
                    if replay_path:
                        _replay_mark(replay_rows, seq, iss, "dropped_not_verbatim")
                    continue
                pi, target_sent = hit
                if (seq, pi, cat) in seen_spans:
                    if replay_path:
                        _replay_mark(replay_rows, seq, iss, "deduped", pi=pi, target=target_sent)
                    continue
                seen_spans.add((seq, pi, cat))

                prior_sent = _verify_prior_quote(pq, chapters[: idx + 1], prior_lines)
                if not prior_sent and resolved_fmt != "finetuned":
                    if replay_path:
                        _replay_mark(replay_rows, seq, iss, "dropped_no_prior", pi=pi, target=target_sent)
                    continue
                if not prior_sent:
                    stats["prior_quote_miss"] = stats.get("prior_quote_miss", 0) + 1
                    prior_sent = ""
                stats["verbatim_kept"] += 1

                # Round 5 guard: the candidate's own sentence cannot be its evidence.
                if _self_evidence(prior_sent, target_sent):
                    stats["self_evidence_skipped"] = stats.get("self_evidence_skipped", 0) + 1
                    if replay_path:
                        _replay_mark(replay_rows, seq, iss, "skipped_self_evidence", pi=pi, target=target_sent, prior=prior_sent)
                    continue

                # Pass 2：兩段引文配對覆核
                # finetuned＝C/S/U 三分類訓練格式（只輸出一個字母，C 才保留）
                # finetuned-binary＝舊版微調二分類 JSON 格式（保留供舊模型使用）
                csu_label: Optional[str] = None
                user_p2 = None
                if resolved_fmt == "finetuned" and not (prior_sent or "").strip():
                    # Astra 第三輪：反證／前文搜尋沒有命中時一律判 U，不得把搜尋落空當成矛盾
                    csu_label = "U"
                    stats["csu_counts"]["U"] += 1
                    stats["csu_no_evidence_forced_u"] = stats.get("csu_no_evidence_forced_u", 0) + 1
                    verdict, conf, expl = "consistent", 1.0, "證據不足"
                elif resolved_fmt == "finetuned":
                    user_p2 = build_csu_pass2_prompt([prior_sent], target_sent)
                    try:
                        if text_caller is not None:
                            raw_p2, u2 = text_caller(CSU_JUDGE_SYSTEM, user_p2, 8)
                        else:
                            mock_out = caller(CSU_JUDGE_SYSTEM, user_p2, None, 8)
                            raw_p2, u2 = mock_out if isinstance(mock_out, tuple) else (mock_out, {})
                            if isinstance(raw_p2, dict):
                                raw_p2 = str(raw_p2.get("label") or raw_p2.get("verdict") or "")
                    except Exception:
                        continue
                    stats["prompt_tokens"] += (u2 or {}).get("prompt_tokens", 0)
                    stats["completion_tokens"] += (u2 or {}).get("completion_tokens", 0)
                    csu_label = parse_csu_answer(str(raw_p2))
                    stats["csu_counts"][csu_label] += 1
                    verdict = "contradiction" if csu_label == "C" else "consistent"
                    conf = 1.0
                    expl = {"C": "C/S/U 覆核判定為矛盾（C）", "S": "有據支持", "U": "證據不足"}.get(csu_label, "無法辨識")
                elif resolved_fmt == "finetuned-binary":
                    ctx_win = (prior_sent + "\n" + ch_text[:1200])[:1450]
                    user_p2 = build_finetuned_pass2_prompt(ctx_win, prior_blob[:400], target_sent)
                    p2_sys, p2_schema = FINETUNED_JUDGE_SYSTEM, _FINETUNED_PASS2_SCHEMA
                else:
                    user_p2 = (
                        f"【前文依據】{prior_sent}\n"
                        f"【本章疑點（Ch.{seq} P.{pi}）】{target_sent}\n"
                        f"【疑似類別】{cat}\n"
                        f"【疑似理由】{reason}\n"
                        "請判斷是否為確定無疑的硬傷矛盾："
                    )
                    p2_sys, p2_schema = _PASS2_SYSTEM, _PASS2_SCHEMA
                if csu_label is None:
                    try:
                        p2_res, u2 = caller(p2_sys, user_p2, p2_schema, 200)
                    except Exception:
                        continue
                    stats["prompt_tokens"] += u2.get("prompt_tokens", 0)
                    stats["completion_tokens"] += u2.get("completion_tokens", 0)

                    verdict = p2_res.get("verdict")
                    conf = 1.0 if resolved_fmt == "finetuned-binary" else float(p2_res.get("confidence") or 0.0)
                    expl = (p2_res.get("explanation") or reason).strip()
                if replay_path:
                    _replay_mark(replay_rows, seq, iss, "judged", pi=pi, target=target_sent, prior=prior_sent,
                                 label=csu_label, verdict=verdict,
                                 kept=(verdict == "contradiction" and conf >= min_confidence),
                                 p2_user=(user_p2 if resolved_fmt == "finetuned" else None))
                if verdict == "contradiction" and conf >= min_confidence:
                    stats["pass2_kept"] += 1
                    diags.append(Diagnostic(
                        code="N-LOCAL-JUDGE",
                        checklist_code="CONT",
                        severity="warning",
                        source="ai",
                        module="novel",
                        location=f"Ch.{seq} P.{pi}",
                        quote_anchor=cq.strip()[:60],
                        message=f"本地語意驗證（{cat}）：{expl}（前文依據：{prior_sent[:60]}）",
                        suggestion="請對照前文依據與本章原文修正矛盾",
                        confidence=round(conf, 2),
                        verified=True,
                        meta={
                            "category": cat,
                            "current_quote": cq.strip(),
                            "prior_quote": pq.strip(),
                            "prior_sentence": prior_sent[:120],
                            "verdict": verdict,
                        },
                    ))

    if chat_fn is not None:
        stats["model"] = stats["model"] or "mock"
        _run_with_caller(chat_fn)
    else:
        srv_bin = server_bin or find_llama_server()
        mdl = find_local_model(model_path)
        if not srv_bin or not mdl:
            raise FileNotFoundError(
                f"找不到本機 llama-server ({srv_bin}) 或 GGUF 模型 ({mdl})；請確認 /workspace/llama-cpp 與 /workspace/models。"
            )
        stats["model"] = mdl.name
        with LocalLlamaServer(mdl, srv_bin, threads=threads) as srv:
            _run_with_caller(srv.chat_json, srv.chat_text)

    if replay_path:
        with open(replay_path, "w", encoding="utf-8") as _f:
            for _r in replay_rows:
                if _r["status"] is None:
                    _r["status"] = "dropped_over_limit" if _r["over_limit"] else "dropped_exception"
                _f.write(json.dumps(_r, ensure_ascii=False) + "\n")
    stats["elapsed_s"] = round(time.perf_counter() - t0, 2)
    return diags, stats
