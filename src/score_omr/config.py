"""Configuration loader and validator for score_omr."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "default.yaml"
DEFAULT_OVERRIDES_PATH = Path(__file__).resolve().parents[2] / "config" / "overrides.yaml"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = deepcopy(v)
    return result


class Config:
    """Hierarchical configuration container with explicit tracking of active options."""

    def __init__(self, data: dict[str, Any]):
        self.data = data

    @classmethod
    def load(
        cls,
        config_path: str | Path | None = None,
        overrides_path: str | Path | None = None,
        cli_overrides: dict[str, Any] | None = None,
    ) -> "Config":
        base_path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        if not base_path.exists():
            raise FileNotFoundError(f"Default config not found: {base_path}")
        with base_path.open("r", encoding="utf-8") as f:
            base = yaml.safe_load(f) or {}

        ov_path = Path(overrides_path) if overrides_path else DEFAULT_OVERRIDES_PATH
        if ov_path.exists():
            with ov_path.open("r", encoding="utf-8") as f:
                ov_data = yaml.safe_load(f) or {}
            if isinstance(ov_data, dict):
                base = _deep_merge(base, ov_data)

        if cli_overrides:
            base = _deep_merge(base, cli_overrides)

        return cls(base)

    def get(self, dotted_key: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted_key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return default
        return cur

    def set(self, dotted_key: str, value: Any) -> None:
        parts = dotted_key.split(".")
        cur = self.data
        for part in parts[:-1]:
            if part not in cur or not isinstance(cur[part], dict):
                cur[part] = {}
            cur = cur[part]
        cur[parts[-1]] = value

    def to_dict(self) -> dict[str, Any]:
        return deepcopy(self.data)
