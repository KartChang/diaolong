"""雕龍（Diaolong）設定檔載入模組。

優先順序：命令列參數 > 環境變數 > config.toml > 程式內建預設值。
任何 API 金鑰一律透過環境變數讀取，不可寫進已提交的設定檔。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore


DEFAULT_CONFIG: Dict[str, Any] = {
    "general": {
        "out_dir": "./out",
        "token_budget": 12000,
        "packet_mode": "unified",
        "vectors": False,
        "prose_sweep": False,
    },
    "ai": {
        "api_base": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "api_key_env": "DIAOLONG_API_KEY",
        "timeout_sec": 120,
        "temperature": 0.1,
    },
    "comic_vision": {
        "models_dir": "",
        "use_tesseract": True,
    },
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """載入設定檔。找不到檔案時回傳預設設定，不拋出例外。"""
    cfg = _deep_merge({}, DEFAULT_CONFIG)
    candidate: Optional[Path] = None
    if config_path is not None:
        candidate = Path(config_path).expanduser()
        if not candidate.is_file():
            raise FileNotFoundError(f"找不到指定的設定檔：{candidate}")
    else:
        env_path = os.environ.get("DIAOLONG_CONFIG")
        if env_path:
            candidate = Path(env_path).expanduser()
        elif Path("config.toml").is_file():
            candidate = Path("config.toml")

    if candidate is not None and candidate.is_file():
        if tomllib is None:
            raise RuntimeError("載入 TOML 設定檔需要 Python 3.11 以上版本。")
        with candidate.open("rb") as f:
            parsed = tomllib.load(f)
        if isinstance(parsed, dict):
            cfg = _deep_merge(cfg, parsed)

    # 環境變數覆蓋
    if os.environ.get("DIAOLONG_API_BASE"):
        cfg["ai"]["api_base"] = os.environ["DIAOLONG_API_BASE"]
    if os.environ.get("DIAOLONG_MODEL"):
        cfg["ai"]["model"] = os.environ["DIAOLONG_MODEL"]
    if os.environ.get("DIAOLONG_COMIC_VISION_MODELS"):
        cfg["comic_vision"]["models_dir"] = os.environ["DIAOLONG_COMIC_VISION_MODELS"]

    return cfg
