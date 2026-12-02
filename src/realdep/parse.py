"""Extract package install requests from shell commands and manifest files.

Two entry points:

* :func:`from_command` understands the install commands of pip, uv, poetry,
  pipenv, pdm, pipx, npm, npx, yarn, pnpm, bun, cargo, go and gem, including
  chains such as ``cd app && npm i left-pad``.
* :func:`from_manifest` reads requirements files, ``pyproject.toml``,
  ``package.json``, ``Cargo.toml``, ``go.mod`` and ``Gemfile``.

Nothing is executed; this is pure text analysis.
"""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePath

ECOSYSTEMS = ("pypi", "npm", "crates", "go", "rubygems")


@dataclass(frozen=True)
class Request:
    ecosystem: str
    name: str
    spec: str = ""
    kind: str = "registry"  # registry | url | git | path
    origin: str = ""  # the command or file it came from
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def key(self) -> str:
        return f"{self.ecosystem}:{self.name.lower()}"


@dataclass
class Parsed:
    requests: list[Request] = field(default_factory=list)
    requirement_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# -- shell tokenising ---------------------------------------------------------------

_OPERATORS = {"&&", "||", ";", "|", "&", "\n", "(", ")", ";;", "|&"}
_PREFIXES = {"sudo", "time", "nohup", "env", "exec", "command", "builtin", "nice", "doas"}


def _segments(command: str) -> list[list[str]]:
    try:
        lex = shlex.shlex(command.replace("\r", " "), posix=True, punctuation_chars=";&|()")
        lex.whitespace = " \t"
        lex.whitespace_split = True
        lex.commenters = ""  # '#' inside URLs (#egg=) must survive; comments are handled below
        tokens = list(lex)
    except ValueError:
        # Unbalanced quotes: fall back to a forgiving split rather than giving up.
        tokens = command.replace("'", " ").replace('"', " ").split()
    segments: list[list[str]] = [[]]
    for tok in tokens:
        if tok in _OPERATORS or set(tok) <= set(";&|()") or tok == "\n":
            segments.append([])
        elif "\n" in tok:
            parts = tok.split("\n")
            segments[-1].append(parts[0])
            for p in parts[1:]:
                segments.append([p] if p else [])
        else:
            segments[-1].append(tok)
    out = []
    for seg in segments:
        for i, tok in enumerate(seg):
            if tok.startswith("#"):  # shell comment: drop the rest of the segment
                seg = seg[:i]
                break
        while seg and (seg[0] in _PREFIXES or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seg[0]) or seg[0].startswith("-")):
            seg = seg[1:]
        if seg:
            out.append(seg)
    return out


def _base(tok: str) -> str:
    name = re.split(r"[\\/]", tok)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat", ".ps1"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name


def _positionals(args: list[str], with_value: set[str]) -> tuple[list[str], dict[str, list[str]]]:
    """Split arguments into positionals and options (options that take values)."""
    pos: list[str] = []
    opts: dict[str, list[str]] = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos.extend(args[i + 1 :])
            break
        if a.startswith("-"):
            name, eq, value = a.partition("=")
            if name in with_value:
                if eq:
                    opts.setdefault(name, []).append(value)
                elif i + 1 < len(args):
                    opts.setdefault(name, []).append(args[i + 1])
                    i += 1
            elif len(name) > 2 and not name.startswith("--") and name[:2] in with_value:
                opts.setdefault(name[:2], []).append(a[2:])  # -rreqs.txt
            i += 1
            continue
        pos.append(a)
        i += 1
    return pos, opts


# -- per-ecosystem spec parsing -----------------------------------------------------

_PY_NAME = re.compile(r"^([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(\[[^\]]*\])?\s*(.*)$")


def _py_spec(raw: str, origin: str) -> Request | None:
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    if "://" in raw or raw.startswith(("git+", "hg+", "svn+", "bzr+")):
        m = re.search(r"#egg=([A-Za-z0-9._-]+)", raw) or re.match(r"^([A-Za-z0-9._-]+)\s*@\s*\S+://", raw)
        return Request("pypi", m.group(1) if m else raw, "", "git" if "git" in raw.split("://")[0] else "url", origin)
    if (
        raw.startswith((".", "/", "~"))
        or re.match(r"^[A-Za-z]:[\\/]", raw)
        or raw.endswith((".whl", ".tar.gz", ".zip", ".tgz"))
    ):
        return Request("pypi", raw, "", "path", origin)
    m = _PY_NAME.match(raw)
    if not m:
        return None
    spec = m.group(3).split(";")[0].strip()
    if spec.startswith("@"):  # poetry style name@^1.2
        spec = spec[1:]
    return Request("pypi", m.group(1), spec, "registry", origin)


_NPM_NAME = re.compile(r"^(@[a-z0-9][\w.\-~]*/[a-z0-9][\w.\-~]*|[a-z0-9][\w.\-~]*)(?:@(.*))?$", re.I)


def _npm_spec(raw: str, origin: str) -> Request | None:
    raw = raw.strip()
    if not raw:
        return None
    if raw.startswith(("file:", "link:", "workspace:", ".", "/", "~")) or raw.endswith((".tgz", ".tar.gz")):
        return Request("npm", raw, "", "path", origin)
    if "://" in raw or raw.startswith(("git+", "github:", "gitlab:", "bitbucket:", "git@")):
        return Request("npm", raw, "", "git" if "git" in raw[:10] else "url", origin)
    if re.match(r"^[\w.\-]+/[\w.\-]+(#.*)?$", raw) and not raw.startswith("@"):
        return Request("npm", raw, "", "git", origin)  # user/repo shorthand
    m = _NPM_NAME.match(raw)
    if not m:
        return None
    name, spec = m.group(1), m.group(2) or ""
    if spec.startswith("npm:"):  # alias@npm:real-name@1.0
        real = _npm_spec(spec[4:], origin)
        return (
            Request("npm", real.name, real.spec, real.kind, origin, (f"installed under alias '{name}'",))
            if real
            else None
        )
    return Request("npm", name, spec, "registry", origin)


def _simple_spec(eco: str, raw: str, origin: str, sep: str = "@") -> Request | None:
    raw = raw.strip()
    if not raw or raw.startswith((".", "/", "~")):
        return None
    name, _, spec = raw.partition(sep)
    if not re.match(r"^[A-Za-z0-9][\w.\-/~]*$", name):
        return None
    return Request(eco, name, spec, "registry", origin)


# -- command parsing ------------------------------------------------------------------

_PIP_VALUE_OPTS = {
    "-r",
    "--requirement",
    "-c",
    "--constraint",
    "-i",
    "--index-url",
    "--extra-index-url",
    "-t",
    "--target",
    "--prefix",
    "--root",
    "-e",
    "--editable",
    "-f",
    "--find-links",
    "--python",
    "--platform",
    "--only-binary",
    "--no-binary",
    "--trusted-host",
    "--proxy",
    "--cache-dir",
    "--src",
    "--upgrade-strategy",
    "--progress-bar",
    "--log",
    "--timeout",
    "--retries",
    "-C",
    "--config-settings",
    "--python-version",
    "--implementation",
    "--abi",
    "-p",
    "--group",
    "--extra",
    "--index",
    "--default-index",
    "--with",
    "--from",
    "--optional",
    "-G",
    "--source",
}
_NPM_VALUE_OPTS = {
    "--registry",
    "--prefix",
    "-w",
    "--workspace",
    "--tag",
    "--cache",
    "--userconfig",
    "-C",
    "--dir",
    "--filter",
    "-p",
    "--package",
}
_CARGO_VALUE_OPTS = {
    "--features",
    "-F",
    "--rename",
    "--registry",
    "--target",
    "--manifest-path",
    "-p",
    "--package",
    "--branch",
    "--tag",
    "--rev",
    "--root",
    "--vers",
    "--version",
    "--index",
    "--git",
    "--path",
    "--bin",
    "--example",
}
_GEM_VALUE_OPTS = {"-v", "--version", "--source", "-s", "-i", "--install-dir", "--platform"}


def _pip_install(args: list[str], origin: str, out: Parsed) -> None:
    pos, opts = _positionals(args, _PIP_VALUE_OPTS)
    custom = (
        opts.get("-i", []) + opts.get("--index-url", []) + opts.get("--index", []) + opts.get("--default-index", [])
    )
    notes: tuple[str, ...] = ()
    if custom and not all("pypi.org" in u for u in custom):
        notes += ("custom package index",)
    if opts.get("--extra-index-url"):
        notes += ("--extra-index-url mixes indexes (dependency confusion risk)",)
    for f in opts.get("-r", []) + opts.get("--requirement", []):
        out.requirement_files.append(f)
    for e in opts.get("-e", []) + opts.get("--editable", []):
        req = _py_spec(e, origin)
        if req:
            out.requests.append(
                Request(req.ecosystem, req.name, req.spec, "path" if req.kind == "registry" else req.kind, origin)
            )
    for p in pos:
        req = _py_spec(p, origin)
        if req:
            out.requests.append(Request(req.ecosystem, req.name, req.spec, req.kind, origin, notes + req.notes))


def _npm_install(args: list[str], origin: str, out: Parsed, exec_mode: bool = False, exe: str = "npm") -> None:
    value_opts = _NPM_VALUE_OPTS - {"-w"} if exe in ("pnpm", "yarn", "bun") else _NPM_VALUE_OPTS  # pnpm -w is a flag
    pos, opts = _positionals(args, value_opts)
    notes: tuple[str, ...] = ()
    if opts.get("--registry") and not all("registry.npmjs.org" in u for u in opts["--registry"]):
        notes = ("custom registry",)
    if exec_mode:
        pkgs = opts.get("-p", []) + opts.get("--package", [])
        pos = pkgs or pos[:1]
    for p in pos:
        req = _npm_spec(p, origin)
        if req:
            out.requests.append(Request(req.ecosystem, req.name, req.spec, req.kind, origin, notes + req.notes))


def from_command(command: str) -> Parsed:
    out = Parsed()
    for seg in _segments(command):
        exe = _base(seg[0])
        args = seg[1:]
        origin = " ".join(seg)[:300]
        sub = args[0].lower() if args else ""
        # python -m pip install ... / py -m pip ...
        if re.match(r"^(python[\d.]*|py|pythonw)$", exe) and args[:2] in (["-m", "pip"], ["-m", "pip3"]):
            exe, args = "pip", args[2:]
            sub = args[0].lower() if args else ""
        if re.match(r"^pip[\d.]*$", exe) and sub == "install":
            _pip_install(args[1:], origin, out)
        elif exe == "uv" and args[:2] == ["pip", "install"]:
            _pip_install(args[2:], origin, out)
        elif exe in ("uv", "poetry", "pdm", "rye") and sub == "add":
            _pip_install(args[1:], origin, out)
        elif exe == "pipenv" and sub == "install":
            _pip_install(args[1:], origin, out)
        elif exe == "pipx" and sub in ("install", "run"):
            pos, opts = _positionals(args[1:], _PIP_VALUE_OPTS | {"--spec"})
            spec = (opts.get("--spec") or [None])[0] or (pos[0] if pos else None)
            if spec and (req := _py_spec(spec, origin)):
                out.requests.append(req)
        elif exe == "uvx" or (exe == "uv" and args[:2] in (["tool", "run"], ["tool", "install"])):
            rest = args if exe == "uvx" else args[2:]
            pos, opts = _positionals(rest, _PIP_VALUE_OPTS)
            spec = (opts.get("--from") or [None])[0] or (pos[0] if pos else None)
            if spec and (req := _py_spec(spec, origin)):
                out.requests.append(req)
            for w in opts.get("--with", []):
                if req := _py_spec(w, origin):
                    out.requests.append(req)
        elif exe == "npm" and sub in (
            "install",
            "i",
            "add",
            "isntall",
            "in",
            "ins",
            "inst",
            "insta",
            "instal",
            "isnt",
            "isnta",
            "isntal",
        ):
            _npm_install(args[1:], origin, out)
        elif exe == "npm" and sub in ("exec", "x"):
            _npm_install(args[1:], origin, out, exec_mode=True)
        elif exe in ("npx", "bunx", "pnpx"):
            _npm_install(args, origin, out, exec_mode=True)
        elif (exe in ("pnpm", "bun") and sub in ("add", "install", "i")) or (exe == "yarn" and sub == "add"):
            _npm_install(args[1:], origin, out, exe=exe)
        elif exe == "yarn" and sub == "global" and args[1:2] == ["add"]:
            _npm_install(args[2:], origin, out)
        elif exe in ("yarn", "pnpm") and sub == "dlx":
            _npm_install(args[1:], origin, out, exec_mode=True)
        elif exe == "cargo" and sub in ("add", "install"):
            pos, opts = _positionals(args[1:], _CARGO_VALUE_OPTS)
            if opts.get("--git") or opts.get("--path"):
                continue
            for p in pos:
                if req := _simple_spec("crates", p, origin):
                    out.requests.append(req)
        elif exe == "go" and sub in ("get", "install"):
            pos, _ = _positionals(args[1:], {"-modfile", "-C", "-tags", "-ldflags", "-gcflags", "-o"})
            for p in pos:
                if p.startswith((".", "/")) or "." not in p.split("/")[0] or p in ("all", "std", "cmd"):
                    continue
                if req := _simple_spec("go", p, origin):
                    out.requests.append(req)
        elif exe == "gem" and sub == "install":
            pos, opts = _positionals(args[1:], _GEM_VALUE_OPTS)
            notes = ("custom gem source",) if opts.get("--source") or opts.get("-s") else ()
            for p in pos:
                if not p.endswith(".gem") and (req := _simple_spec("rubygems", p, origin, sep=":")):
                    out.requests.append(Request(req.ecosystem, req.name, req.spec, req.kind, origin, notes))
    return out


# -- manifests ---------------------------------------------------------------------------


def manifest_kind(path: str) -> str | None:
    name = PurePath(path).name.lower()
    if name == "package.json":
        return "package.json"
    if name == "pyproject.toml":
        return "pyproject.toml"
    if name == "cargo.toml":
        return "Cargo.toml"
    if name == "go.mod":
        return "go.mod"
    if name == "gemfile":
        return "Gemfile"
    if re.match(r"^(.*requirements.*|constraints.*)\.(txt|in)$", name):
        return "requirements"
    return None


def from_manifest(path: str, content: str) -> Parsed:
    """Parse a manifest. Malformed content yields a warning, never an exception."""
    kind = manifest_kind(path)
    out = Parsed()
    origin = PurePath(path).name
    try:
        if kind == "requirements":
            for line in content.splitlines():
                line = line.split(" #", 1)[0].strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("-"):
                    if line.startswith("--extra-index-url"):
                        out.warnings.append(f"{origin}: --extra-index-url mixes indexes (dependency confusion risk)")
                    elif line.startswith(("-r", "--requirement")):
                        out.requirement_files.append(line.split(None, 1)[1] if " " in line else line[2:])
                    elif line.startswith(("-e", "--editable")):
                        target = line.split(None, 1)[1] if " " in line else line[2:]
                        if req := _py_spec(target, origin):
                            out.requests.append(
                                Request("pypi", req.name, "", "path" if req.kind == "registry" else req.kind, origin)
                            )
                    continue
                if req := _py_spec(line, origin):
                    out.requests.append(req)
        elif kind == "pyproject.toml":
            data = tomllib.loads(content)
            specs = list(data.get("project", {}).get("dependencies", []))
            for group in data.get("project", {}).get("optional-dependencies", {}).values():
                specs.extend(group)
            for group in data.get("dependency-groups", {}).values():
                specs.extend(s for s in group if isinstance(s, str))
            poetry = data.get("tool", {}).get("poetry", {})
            tables = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {})]
            tables += [g.get("dependencies", {}) for g in poetry.get("group", {}).values()]
            for table in tables:
                for name, val in table.items():
                    if name.lower() == "python":
                        continue
                    if isinstance(val, dict) and any(k in val for k in ("path", "git", "url")):
                        out.requests.append(Request("pypi", name, "", "git" if "git" in val else "path", origin))
                    else:
                        specs.append(name)
            for s in specs:
                if isinstance(s, str) and (req := _py_spec(s, origin)):
                    out.requests.append(req)
        elif kind == "package.json":
            data = json.loads(content)
            for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                for name, spec in (data.get(section) or {}).items():
                    if not isinstance(spec, str):
                        continue
                    if spec.startswith(("file:", "link:", "workspace:", "portal:")):
                        out.requests.append(Request("npm", name, spec, "path", origin))
                    elif spec.startswith("npm:"):
                        if req := _npm_spec(spec[4:], origin):
                            out.requests.append(
                                Request("npm", req.name, req.spec, req.kind, origin, (f"alias '{name}'",))
                            )
                    elif "://" in spec or spec.startswith(("git", "github:")) or re.match(r"^[\w.\-]+/[\w.\-]+", spec):
                        out.requests.append(Request("npm", name, spec, "git", origin))
                    else:
                        out.requests.append(Request("npm", name, spec, "registry", origin))
        elif kind == "Cargo.toml":
            data = tomllib.loads(content)
            tables = [data.get(k, {}) for k in ("dependencies", "dev-dependencies", "build-dependencies")]
            for target in data.get("target", {}).values():
                tables += [target.get(k, {}) for k in ("dependencies", "dev-dependencies", "build-dependencies")]
            tables.append(data.get("workspace", {}).get("dependencies", {}))
            for table in tables:
                for name, val in table.items():
                    if isinstance(val, dict) and (val.get("path") or val.get("git") or val.get("workspace")):
                        continue
                    real = val.get("package", name) if isinstance(val, dict) else name
                    out.requests.append(
                        Request(
                            "crates",
                            real,
                            val if isinstance(val, str) else str(val.get("version", "")),
                            "registry",
                            origin,
                        )
                    )
        elif kind == "go.mod":
            in_block = False
            for line in content.splitlines():
                s = line.split("//")[0].strip()
                if s.startswith("require ("):
                    in_block = True
                    continue
                if in_block and s == ")":
                    in_block = False
                    continue
                if s.startswith("require ") and not s.startswith("require ("):
                    s = s[len("require ") :]
                elif not in_block:
                    continue
                parts = s.split()
                if len(parts) >= 2:
                    out.requests.append(Request("go", parts[0], parts[1], "registry", origin))
        elif kind == "Gemfile":
            for m in re.finditer(r"""(?m)^\s*gem\s+['"]([A-Za-z0-9_.\-]+)['"](.*)$""", content):
                rest = m.group(2)
                kind_ = "git" if re.search(r"\b(git|github|path):", rest) else "registry"
                out.requests.append(Request("rubygems", m.group(1), "", kind_, origin))
    except (ValueError, tomllib.TOMLDecodeError, AttributeError, TypeError) as exc:
        out.warnings.append(f"{origin}: could not parse ({type(exc).__name__})")
    return out


def added_requests(path: str, old: str, new: str) -> Parsed:
    """Requests present in ``new`` but not in ``old`` (by ecosystem and name)."""
    before = {r.key for r in from_manifest(path, old).requests} if old else set()
    after = from_manifest(path, new)
    after.requests = [r for r in after.requests if r.key not in before]
    return after
