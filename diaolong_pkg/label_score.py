"""Deterministic C/S/U label scoring: one forward pass, compare next-token logprobs of C, S, U."""
from __future__ import annotations

import json
import math
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

from .local_judge import CSU_JUDGE_SYSTEM, build_csu_pass2_prompt

LABELS = ("C", "S", "U")


def _post(port: int, path: str, body: Dict[str, Any], timeout: float = 600) -> Dict[str, Any]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body, ensure_ascii=False).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def render_prompt(port: int, evidence: Sequence[str], candidate: str) -> str:
    msgs = [{"role": "system", "content": CSU_JUDGE_SYSTEM},
            {"role": "user", "content": build_csu_pass2_prompt(list(evidence), candidate)}]
    return _post(port, "/apply-template", {"messages": msgs, "chat_template_kwargs": {"enable_thinking": False}})["prompt"]


def score_labels(port: int, evidence: Sequence[str], candidate: str, cache_prompt: bool = True,
                 margin_threshold: float = 0.0) -> Dict[str, Any]:
    prompt = render_prompt(port, evidence, candidate)
    res = _post(port, "/completion", {"prompt": prompt, "n_predict": 1, "n_probs": 40, "temperature": 0,
                                      "cache_prompt": cache_prompt, "post_sampling_probs": False})
    top = res["completion_probabilities"][0].get("top_logprobs", [])
    lp: Dict[str, Optional[float]] = {k: None for k in LABELS}
    for t in top:
        tok = t.get("token")
        if tok in lp and lp[tok] is None:
            lp[tok] = t["logprob"]
    floor = min([t["logprob"] for t in top], default=-100.0)
    vals = {k: (lp[k] if lp[k] is not None else floor) for k in LABELS}
    order = sorted(LABELS, key=lambda k: (-vals[k], k))
    m = math.exp
    z = sum(m(vals[k]) for k in LABELS)
    probs = {k: m(vals[k]) / z for k in LABELS}
    margin = vals[order[0]] - vals[order[1]]
    raw = order[0]
    verdict = raw if margin >= margin_threshold else "U"
    return {"raw": raw, "verdict": verdict, "logprobs": lp, "probs": {k: round(v, 6) for k, v in probs.items()},
            "margin": round(margin, 6), "confidence": round(probs[raw], 6),
            "low_margin": margin < margin_threshold, "missing_labels": [k for k in LABELS if lp[k] is None],
            "tokens_cached": res.get("tokens_cached"), "sampled": res.get("content")}
