"""Configuration: ``.realdep.json`` in the project (searched upward) and
``$REALDEP_HOME/config.json`` (default ``~/.realdep``). Project values win."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

PROJECT_FILE = ".realdep.json"


class ConfigError(Exception):
    pass


@dataclass
class Config:
    allow: list[str] = field(default_factory=list)
    """Names never checked, e.g. "pypi:internal-lib" or "internal-lib"."""
    deny: list[str] = field(default_factory=list)
    """Names always blocked."""
    block_if_newer_than_days: int = 7
    warn_if_newer_than_days: int = 30
    min_weekly_downloads: int = 50
    typosquat_trusted_weekly: int = 10000
    """A name close to a popular package is blocked unless it has this many weekly downloads itself."""
    profile_max_weekly: int = 200
    """New (<1 year), 1-2 releases and fewer weekly downloads than this: the slopsquatting profile."""
    alias_level: str = "warn"
    """Level for import-name confusion such as `pip install sklearn` (warn or block)."""
    fail_closed: bool = False
    """Block when a registry cannot be reached (default: warn and allow)."""
    block_on_warn: bool = False
    """Treat warnings as blocks in hook mode."""
    cache_ttl_hours: float = 24.0

    def validate(self) -> None:
        if self.alias_level not in ("warn", "block"):
            raise ConfigError("alias_level must be 'warn' or 'block'")
        if self.block_if_newer_than_days < 0 or self.warn_if_newer_than_days < 0:
            raise ConfigError("day thresholds must be non-negative")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known - {"version"}
        if unknown:
            raise ConfigError(f"unknown setting(s): {', '.join(sorted(unknown))}")
        cfg = cls(**{k: v for k, v in data.items() if k in known})
        cfg.validate()
        return cfg


def home() -> Path:
    return Path(os.environ.get("REALDEP_HOME", Path.home() / ".realdep"))


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a JSON object")
    return data


def find_project_file(start: Path) -> Path | None:
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / PROJECT_FILE).is_file():
            return d / PROJECT_FILE
    return None


def load(cwd: Path | None = None) -> Config:
    merged: dict[str, Any] = {}
    user = home() / "config.json"
    if user.is_file():
        merged.update(_read(user))
    proj = find_project_file(cwd or Path.cwd())
    if proj:
        data = _read(proj)
        for key in ("allow", "deny"):
            if key in data:
                merged[key] = list(dict.fromkeys(merged.get(key, []) + data.pop(key)))
        merged.update(data)
    return Config.from_dict(merged)
