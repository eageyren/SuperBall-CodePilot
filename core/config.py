"""项目配置读取与路径解析。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class ConfigError(Exception):
    """配置文件不可用或格式不正确。"""


DEFAULT_CONFIG: dict[str, Any] = {
    "adb_path": "",
    "codes_file": "exchange_codes.txt",
    "results_file": "data/results.csv",
    "artifacts_dir": "artifacts",
    "templates_dir": "assets/templates",
    "logs_dir": "logs",
    "automation": {
        "locator_strategy": "visual_template",
        "response_wait_seconds": 2,
        "page_ready_timeout_seconds": 8,
        "poll_interval_seconds": 0.5,
        "max_consecutive_failed": 4,
        "result_templates": {},
    },
    "visual": {
        "default_threshold": 0.90,
        "templates": {},
        "regions": {"input_box": None, "redeem_button": None, "reinput_button": None},
    },
}


def _deep_merge(default: dict[str, Any], custom: dict[str, Any]) -> dict[str, Any]:
    """递归合并配置，使新增的默认项不会破坏旧配置文件。"""
    merged = default.copy()
    for key, value in custom.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: Path) -> dict[str, Any]:
    """读取 UTF-8 JSON 配置，并补齐可选项默认值。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"找不到配置文件：{path}") from exc
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件：{path}（{exc}）") from exc
    try:
        custom = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON：{path}（第 {exc.lineno} 行）") from exc
    if not isinstance(custom, dict):
        raise ConfigError("配置文件的最外层必须是 JSON 对象。")
    return _deep_merge(DEFAULT_CONFIG, custom)


def get_project_path(project_root: Path, config: dict[str, object], key: str) -> Path:
    """将配置中的相对路径转换为相对于项目根目录的路径。"""
    value = config.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"配置项 {key!r} 必须是非空路径字符串。")
    candidate = Path(value)
    return candidate if candidate.is_absolute() else project_root / candidate
