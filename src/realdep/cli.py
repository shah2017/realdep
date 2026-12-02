"""``realdep`` command-line interface."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from ._version import __version__
from .checker import check, default_cache
from .config import ConfigError, home, load
from .parse import ECOSYSTEMS, Parsed, Request, from_command, from_manifest, manifest_kind
from .policy import RANK, Verdict

EXIT_OK, EXIT_ERROR, EXIT_FINDING = 0, 2, 3
_CTRL = re.compile(
    "["
    + "".join(
        f"{re.escape(chr(a))}-{re.escape(chr(b))}"
        for a, b in [(0, 8), (11, 31), (127, 159), (0x202A, 0x202E), (0x2066, 0x2069)]
    )
    + "]"
)


def _safe(s: object) -> str:
    return _CTRL.sub("?", str(s))


def _print(verdicts: list[Verdict], warnings: list[str], fmt: str) -> None:
    if fmt == "json":
        print(
            json.dumps(
                {
                    "tool": "realdep",
                    "version": __version__,
                    "verdicts": [v.to_dict() for v in verdicts],
                    "warnings": warnings,
                },
                indent=2,
            )
        )
        return
    icons = {"allow": "ok   ", "warn": "WARN ", "block": "BLOCK"}
    for v in sorted(verdicts, key=lambda v: -RANK[v.level]):
        line = f"{icons[v.level]} {v.request.ecosystem:<8} {_safe(v.request.name)}"
        if v.request.spec:
            line += f" {_safe(v.request.spec)}"
        print(line)
        for r in v.reasons:
            print(f"        {_safe(r)}")
        if v.suggestions and v.level != "allow":
            print(f"        suggestion: {', '.join(_safe(s) for s in v.suggestions)}")
    for w in warnings:
        print(f"WARN  {_safe(w)}")
    if not verdicts and not warnings:
        print("no package installs found")


def _run(parsed: Parsed, args) -> int:
    cfg = load(Path.cwd())
    verdicts = check(parsed.requests, cfg, cache=None if args.no_cache else default_cache(cfg))
    _print(verdicts, parsed.warnings, args.format)
    threshold = "warn" if args.strict else "block"
    return EXIT_FINDING if any(RANK[v.level] >= RANK[threshold] for v in verdicts) else EXIT_OK


def cmd_check(args) -> int:
    command = " ".join(args.command[1:] if args.command[:1] == ["--"] else args.command)
    if not command.strip():
        raise ConfigError("usage: realdep check -- <install command>   e.g. realdep check -- pip install requests")
    return _run(from_command(command), args)


def cmd_pkg(args) -> int:
    reqs = [Request(args.ecosystem, n, "", "registry", "cli") for n in args.names]
    return _run(Parsed(requests=reqs), args)


def cmd_scan(args) -> int:
    parsed = Parsed()
    for f in args.files:
        p = Path(f)
        kind = manifest_kind(p.name)
        if not kind:
            parsed.warnings.append(f"{f}: not a recognised manifest")
            continue
        sub = from_manifest(p.name, p.read_text(encoding="utf-8"))
        parsed.requests.extend(sub.requests)
        parsed.warnings.extend(sub.warnings)
    return _run(parsed, args)


def cmd_hook(args) -> int:
    from .hooks import hook_config, run_hook

    if args.print_config:
        print(json.dumps(hook_config(), indent=2))
        return EXIT_OK
    return run_hook()


def cmd_doctor(args) -> int:
    from .doctor import run

    return run(args.online, args.json)


def cmd_cache(args) -> int:
    path = home() / "cache.json"
    if path.exists():
        path.unlink()
    print("cache cleared")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="realdep",
        description="Stop AI agents from installing hallucinated, typo-squatted or brand-new malicious packages.",
    )
    p.add_argument("--version", action="version", version=f"realdep {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def common(sp):
        sp.add_argument("--format", choices=("text", "json"), default="text")
        sp.add_argument("--strict", action="store_true", help="exit 3 on warnings too")
        sp.add_argument("--no-cache", action="store_true")

    s = sub.add_parser("check", help="check an install command: realdep check -- npm i left-pad")
    s.add_argument("command", nargs=argparse.REMAINDER)
    common(s)
    s.set_defaults(fn=cmd_check)

    s = sub.add_parser("pkg", help="check package names directly: realdep pkg pypi requests reqeusts")
    s.add_argument("ecosystem", choices=ECOSYSTEMS)
    s.add_argument("names", nargs="+")
    common(s)
    s.set_defaults(fn=cmd_pkg)

    s = sub.add_parser(
        "scan", help="check every dependency in manifests (CI): realdep scan requirements.txt package.json"
    )
    s.add_argument("files", nargs="+")
    common(s)
    s.set_defaults(fn=cmd_scan)

    s = sub.add_parser("hook", help="PreToolUse hook for coding agents (exit 2 = block)")
    s.add_argument("--print-config", action="store_true")
    s.set_defaults(fn=cmd_hook)

    s = sub.add_parser("doctor", help="print de-identified diagnostics to paste into a bug report")
    s.add_argument("--online", action="store_true", help="also test that each registry is reachable")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("cache", help="clear the registry answer cache")
    s.add_argument("action", choices=("clear",))
    s.set_defaults(fn=cmd_cache)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except (ConfigError, OSError, ValueError) as exc:
        print(f"realdep: error: {_safe(exc)}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
