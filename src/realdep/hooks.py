"""PreToolUse hook for coding agents.

Reads one JSON event on stdin. Shell tool calls are parsed for install
commands; file writes and edits to dependency manifests are diffed against
the file on disk to find newly added dependencies.

* block: exit 2, reason on stderr (agents following this convention cancel
  the tool call and show the reason to the model, which can then correct the
  package name).
* warn: exit 0, ``{"systemMessage": ...}`` on stdout.
* errors: fail-open (exit 0) unless ``fail_closed`` is configured.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from .checker import check, default_cache
from .config import Config, load
from .parse import Parsed, added_requests, from_command, from_manifest, manifest_kind
from .policy import Verdict
from .registry import REGISTRY_NAMES

EXIT_ALLOW, EXIT_BLOCK = 0, 2
MAX_EVENT_BYTES = 16 * 1024 * 1024
_SHELL_TOOLS = re.compile(
    r"(?i)^(bash|shell|terminal|powershell|run_?command|run_?terminal_?cmd|exec(ute)?(_command)?|cmd)$"
)
_WRITE_TOOLS = re.compile(r"(?i)^(write|create_?file|write_?file)$")
_EDIT_TOOLS = re.compile(r"(?i)^(edit|multi_?edit|str_replace(_editor)?|replace|edit_?file)$")


def _resolve(path: str, cwd: str | None) -> Path:
    p = Path(path)
    return p if p.is_absolute() else Path(cwd or ".") / p


MAX_COMMAND_CHARS = 200_000
MAX_REQUIREMENTS_BYTES = 1024 * 1024


def _safe_requirements_file(path: Path, cwd: str | None) -> bool:
    try:
        resolved = path.resolve()
        root = Path(cwd or ".").resolve()
    except OSError:
        return False
    if resolved.suffix.lower() not in (".txt", ".in") or root not in (resolved, *resolved.parents):
        return False
    try:
        return not resolved.is_file() or resolved.stat().st_size <= MAX_REQUIREMENTS_BYTES
    except OSError:
        return False


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else ""
    except (OSError, UnicodeDecodeError):
        return ""


def requests_for_event(event: dict[str, Any]) -> Parsed:
    tool = str(event.get("tool_name") or "")
    inp = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    cwd = event.get("cwd")
    if _SHELL_TOOLS.match(tool):
        parsed = from_command(str(inp.get("command") or inp.get("cmd") or "")[:MAX_COMMAND_CHARS])
        for rf in parsed.requirement_files:
            target = _resolve(rf, cwd)
            if not _safe_requirements_file(target, cwd):
                # Never read arbitrary files: `pip install -r ~/.ssh/id_rsa` would otherwise
                # turn key material into "package names" sent to a public registry.
                parsed.warnings.append(
                    f"{rf}: not checked (only requirements*.txt/.in files inside the project are read)"
                )
                continue
            if target.is_file():
                sub = from_manifest(target.name if manifest_kind(target.name) else "requirements.txt", _read(target))
                parsed.requests.extend(sub.requests)
                parsed.warnings.extend(sub.warnings)
        return parsed
    path = str(inp.get("file_path") or inp.get("path") or "")
    if not path or not manifest_kind(path):
        return Parsed()
    target = _resolve(path, cwd)
    current = _read(target)
    if _WRITE_TOOLS.match(tool):
        return added_requests(path, current, str(inp.get("content") or ""))
    if _EDIT_TOOLS.match(tool):
        new = current
        edits = inp.get("edits") if isinstance(inp.get("edits"), list) else [inp]
        for e in edits:
            if not isinstance(e, dict):
                continue
            old_s, new_s = (
                str(e.get("old_string") or e.get("old_str") or ""),
                str(e.get("new_string") or e.get("new_str") or ""),
            )
            if old_s and old_s in new:
                new = new.replace(old_s, new_s) if e.get("replace_all") else new.replace(old_s, new_s, 1)
            elif not old_s:
                new = new + new_s
        return added_requests(path, current, new)
    return Parsed()


def _describe(v: Verdict) -> str:
    reg = REGISTRY_NAMES.get(v.request.ecosystem, v.request.ecosystem)
    return f"{v.request.name} ({reg}): " + "; ".join(v.reasons)


def handle_event(event: dict[str, Any], cfg: Config, **kw) -> tuple[int, str, str]:
    parsed = requests_for_event(event)
    if not parsed.requests and not parsed.warnings:
        return EXIT_ALLOW, "", ""
    verdicts = check(parsed.requests, cfg, **kw) if parsed.requests else []
    blocks = [v for v in verdicts if v.level == "block" or (cfg.block_on_warn and v.level == "warn")]
    warns = [v for v in verdicts if v.level == "warn" and v not in blocks]
    if blocks:
        lines = ["Blocked by realdep: this would install a package that looks hallucinated or malicious."]
        lines += [f"- {_describe(v)}" for v in blocks]
        fixes = [f"'{v.request.name}' -> '{v.suggestions[0]}'" for v in blocks if v.suggestions]
        if fixes:
            lines.append("Likely intended: " + ", ".join(fixes) + ". Verify the correct name before retrying.")
        else:
            lines.append("Verify the package name in the official documentation before retrying; do not guess.")
        return EXIT_BLOCK, "", "\n".join(lines)
    notes = [_describe(v) for v in warns] + parsed.warnings
    if notes:
        return EXIT_ALLOW, json.dumps({"systemMessage": "realdep: " + " | ".join(notes)[:1500]}), ""
    return EXIT_ALLOW, "", ""


def run_hook(stdin=None, **kw) -> int:
    stdin = stdin or sys.stdin
    fail_closed = False
    try:
        raw = stdin.read(MAX_EVENT_BYTES + 1)
        if len(raw) > MAX_EVENT_BYTES:
            raise ValueError("hook event too large")
        event = json.loads(raw or "{}")
        if not isinstance(event, dict):
            raise ValueError("hook event must be a JSON object")
        cfg = load(Path(str(event.get("cwd") or ".")))
        fail_closed = cfg.fail_closed
        kw.setdefault("cache", default_cache(cfg))
        code, out, err = handle_event(event, cfg, **kw)
    except Exception as exc:  # noqa: BLE001 - never wedge the agent on our own failure
        print(f"realdep hook error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_BLOCK if fail_closed else EXIT_ALLOW
    if out:
        print(out)
    if err:
        print(err, file=sys.stderr)
    return code


def hook_config(command: str = "realdep") -> dict[str, Any]:
    entry = {"type": "command", "command": f"{command} hook", "timeout": 30}
    return {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [entry]}]}}
