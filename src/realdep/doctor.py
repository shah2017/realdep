"""``realdep doctor``: de-identified diagnostics to paste into an issue.

Reports versions, which configuration files were found, effective settings
(allow/deny lists only as counts, since they may name private packages),
cache and bundled-data status, and optionally registry reachability.
"""

from __future__ import annotations

import getpass
import json
import os
import platform
import re
import time
from pathlib import Path
from typing import Any

from ._version import __version__
from .config import PROJECT_FILE, ConfigError, find_project_file, home, load
from .names import _data
from .registry import HttpFetcher

# Small, stable endpoints on each registry, used only with --online.
PROBES = {
    "pypi": "https://pypi.org/pypi/six/1.16.0/json",
    "pypistats": "https://pypistats.org/api/packages/six/recent",
    "npm": "https://registry.npmjs.org/left-pad/latest",
    "npm downloads": "https://api.npmjs.org/downloads/point/last-week/left-pad",
    "crates.io": "https://crates.io/api/v1/crates/serde_json/1.0.0",
    "go proxy": "https://proxy.golang.org/github.com/google/uuid/@v/v1.6.0.info",
    "rubygems": "https://rubygems.org/api/v1/versions/rake/latest.json",
}


def scrub(text: str) -> str:
    h = str(Path.home())
    for v in sorted({h, h.replace("\\", "/"), h.replace("/", "\\")}, key=len, reverse=True):
        if v and len(v) > 3:
            text = text.replace(v, "~")
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = ""
    if user and len(user) > 2:
        text = re.sub(re.escape(user), "<user>", text, flags=re.IGNORECASE)
    return text


def collect(online: bool = False, cwd: Path | None = None) -> dict[str, Any]:
    cwd = cwd or Path.cwd()
    info: dict[str, Any] = {
        "tool": "realdep",
        "version": __version__,
        "python": f"{platform.python_version()} ({platform.python_implementation()})",
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "environment": {"REALDEP_HOME": "set"} if os.environ.get("REALDEP_HOME") else {},
    }
    user_cfg = home() / "config.json"
    proj_cfg = find_project_file(cwd)
    info["config_files"] = {
        "user": f"{user_cfg} ({'found' if user_cfg.is_file() else 'none'})",
        "project": str(proj_cfg) if proj_cfg else f"no {PROJECT_FILE} found",
    }
    try:
        cfg = load(cwd)
        settings = {k: v for k, v in vars(cfg).items() if k not in ("allow", "deny")}
        settings["allow"] = f"{len(cfg.allow)} entr{'y' if len(cfg.allow) == 1 else 'ies'}"
        settings["deny"] = f"{len(cfg.deny)} entr{'y' if len(cfg.deny) == 1 else 'ies'}"
        info["settings"] = settings
    except ConfigError as exc:
        info["settings"] = f"invalid: {exc}"
    cache = home() / "cache.json"
    if cache.is_file():
        try:
            entries = json.loads(cache.read_text(encoding="utf-8"))
            ages = [time.time() - float(e.get("at", 0)) for e in entries.values() if isinstance(e, dict)]
            info["cache"] = {"entries": len(entries), "oldest_hours": round(max(ages) / 3600, 1) if ages else 0}
        except (OSError, ValueError):
            info["cache"] = "unreadable (run `realdep cache clear`)"
    else:
        info["cache"] = "empty"
    data = _data()
    info["bundled_popularity_data"] = {
        "generated": data.get("generated"),
        **{k: len(data.get(k, [])) for k in ("pypi", "npm", "crates")},
    }
    if online:
        fetcher = HttpFetcher(timeout=8)
        reach: dict[str, str] = {}
        for name, url in PROBES.items():
            t = time.perf_counter()
            try:
                status, _ = fetcher.get(url)
                reach[name] = f"HTTP {status} in {int((time.perf_counter() - t) * 1000)} ms"
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "code", None)
                hint = " (rate limited; retry later)" if code == 429 else ""
                reach[name] = f"failed: HTTP {code}{hint}" if code else f"failed: {type(exc).__name__}"
        info["registries"] = reach
    else:
        info["registries"] = "not tested (add --online)"
    return info


def render(info: dict[str, Any]) -> str:
    lines = [f"### {info['tool']} doctor", "", "```"]

    def walk(obj: dict, indent: int = 0) -> None:
        for k, v in obj.items():
            if isinstance(v, dict):
                lines.append(f"{'  ' * indent}{k}:" if v else f"{'  ' * indent}{k}: none")
                walk(v, indent + 1)
            else:
                lines.append(f"{'  ' * indent}{k}: {v}")

    walk({k: v for k, v in info.items() if k != "tool"})
    lines += ["```", "", "_Paths and user name are removed automatically. Review before posting._"]
    return scrub("\n".join(lines))


def run(online: bool, as_json: bool) -> int:
    info = collect(online)
    print(scrub(json.dumps(info, indent=2, default=str)) if as_json else render(info))
    return 0
