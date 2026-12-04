"""Registry metadata lookups.

Only public, read-only HTTPS endpoints of the official registries are
contacted, with fixed hosts, short timeouts, capped response sizes and no
redirects to other hosts. Package names are validated before they are put
into a URL.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote

from ._version import __version__

USER_AGENT = f"realdep/{__version__} (+https://github.com/shah2017/realdep)"
MAX_BYTES = 25 * 1024 * 1024
TIMEOUT = 6.0

_NAME_RULES = {
    "pypi": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,200}[A-Za-z0-9])?$"),
    "npm": re.compile(r"^(?:@[a-z0-9][a-z0-9._~-]{0,213}/)?[a-z0-9][a-z0-9._~-]{0,213}$"),
    "crates": re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"),
    "go": re.compile(r"^[a-z0-9][a-z0-9.\-]*\.[a-z]{2,}(?:/[A-Za-z0-9._~\-]+){0,10}$"),
    "rubygems": re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$"),
}
REGISTRY_NAMES = {
    "pypi": "PyPI",
    "npm": "npm",
    "crates": "crates.io",
    "go": "the Go module proxy",
    "rubygems": "RubyGems",
}


@dataclass
class PackageInfo:
    ecosystem: str
    name: str
    exists: bool | None  # None: could not be determined
    created: str | None = None  # ISO date of first release
    latest: str | None = None
    versions: int | None = None
    weekly_downloads: int | None = None
    repository: str | None = None
    install_scripts: list[str] = field(default_factory=list)
    deprecated: str | None = None
    error: str | None = None

    def age_days(self, now: datetime | None = None) -> int | None:
        if not self.created:
            return None
        try:
            dt = datetime.fromisoformat(self.created.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return max(0, ((now or datetime.now(UTC)) - dt).days)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PackageInfo:
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if k in d})


class Fetcher(Protocol):
    def get(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, Any]: ...


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new, old = urllib.request.urlparse(newurl), urllib.request.urlparse(req.full_url)
        if new.scheme != "https" or new.hostname != old.hostname:
            return None  # never leave the registry host or downgrade to plain http
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpFetcher:
    """urllib-based fetcher: HTTPS only, capped, same-host redirects only."""

    def __init__(self, timeout: float = TIMEOUT, max_bytes: int = MAX_BYTES) -> None:
        self.timeout = timeout
        self.max_bytes = max_bytes
        self._opener = urllib.request.build_opener(_SameHostRedirect)

    def get(self, url: str, headers: dict[str, str] | None = None) -> tuple[int, Any]:
        if not url.startswith("https://"):
            raise ValueError("only https URLs are fetched")
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
        req = urllib.request.Request(url, headers=hdrs)  # noqa: S310 - scheme checked above
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                body = resp.read(self.max_bytes + 1)
                status = resp.status
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                return exc.code, None
            raise
        if len(body) > self.max_bytes:
            return status, {"__too_large__": True}
        try:
            return status, json.loads(body)
        except ValueError:
            return status, body.decode("utf-8", "replace")


def _unexpected(ecosystem: str, name: str, status: int) -> PackageInfo:
    """A response that is neither "found" nor "not found" means "unknown", never "missing".

    Captive portals, corporate proxies and outages can answer with an HTML page
    and a 200 status; treating that as "this package does not exist" would block
    legitimate installs.
    """
    return PackageInfo(
        ecosystem,
        name,
        None,
        error=f"unexpected response from {REGISTRY_NAMES[ecosystem]} (HTTP {status}); "
        "a proxy or captive portal may be intercepting requests",
    )


def valid_name(ecosystem: str, name: str) -> bool:
    rule = _NAME_RULES.get(ecosystem)
    return bool(rule and rule.match(name))


def lookup(ecosystem: str, name: str, fetcher: Fetcher, *, want_downloads: bool = True) -> PackageInfo:
    if not valid_name(ecosystem, name):
        return PackageInfo(ecosystem, name, False, error="not a valid package name for this registry")
    try:
        return _LOOKUPS[ecosystem](name, fetcher, want_downloads)
    except Exception as exc:  # noqa: BLE001 - network errors become "unknown"
        return PackageInfo(ecosystem, name, None, error=f"{type(exc).__name__}: {str(exc)[:120]}")


# -- PyPI -------------------------------------------------------------------------------


def _pypi(name: str, f: Fetcher, want_downloads: bool) -> PackageInfo:
    status, data = f.get(f"https://pypi.org/pypi/{quote(name)}/json")
    if status in (404, 410):
        return PackageInfo("pypi", name, False)
    if not isinstance(data, dict) or not isinstance(data.get("info", {}), dict):
        return _unexpected("pypi", name, status)
    if data.get("__too_large__"):
        return PackageInfo("pypi", name, True, versions=999, created="2000-01-01T00:00:00Z")
    info = data.get("info", {})
    releases = data.get("releases", {}) or {}
    uploads = [
        f2.get("upload_time_iso_8601") for files in releases.values() for f2 in files if f2.get("upload_time_iso_8601")
    ]
    urls = info.get("project_urls") or {}
    repo = next(
        (u for u in urls.values() if isinstance(u, str) and re.search(r"github|gitlab|bitbucket|codeberg", u)), None
    )
    pkg = PackageInfo(
        "pypi",
        info.get("name", name),
        True,
        created=min(uploads) if uploads else None,
        latest=info.get("version"),
        versions=sum(1 for files in releases.values() if files),
        repository=repo,
        deprecated="latest release is yanked" if info.get("yanked") else None,
    )
    if want_downloads:
        try:
            st, dl = f.get(f"https://pypistats.org/api/packages/{quote(name.lower())}/recent")
            if st == 200 and isinstance(dl, dict):
                pkg.weekly_downloads = int(dl.get("data", {}).get("last_week") or 0)
        except Exception:  # noqa: BLE001,S110 - downloads are optional context
            pass
    return pkg


# -- npm --------------------------------------------------------------------------------


def _npm(name: str, f: Fetcher, want_downloads: bool) -> PackageInfo:
    encoded = name.replace("/", "%2F")
    status, data = f.get(f"https://registry.npmjs.org/{encoded}")
    if status in (404, 410):
        return PackageInfo("npm", name, False)
    if not isinstance(data, dict):
        return _unexpected("npm", name, status)
    if data.get("error"):
        return PackageInfo("npm", name, False)
    if data.get("__too_large__"):
        return PackageInfo("npm", name, True, versions=999, created="2000-01-01T00:00:00Z")
    times = data.get("time", {}) or {}
    latest = (data.get("dist-tags") or {}).get("latest")
    manifest = (data.get("versions") or {}).get(latest, {}) if latest else {}
    scripts = manifest.get("scripts") or {}
    repo = data.get("repository") or manifest.get("repository")
    if isinstance(repo, dict):
        repo = repo.get("url")
    pkg = PackageInfo(
        "npm",
        name,
        True,
        created=times.get("created"),
        latest=latest,
        versions=len(data.get("versions") or {}),
        repository=repo if isinstance(repo, str) else None,
        install_scripts=sorted(k for k in ("preinstall", "install", "postinstall", "prepare") if k in scripts),
        deprecated=manifest.get("deprecated") if isinstance(manifest.get("deprecated"), str) else None,
    )
    if want_downloads:
        try:
            st, dl = f.get(f"https://api.npmjs.org/downloads/point/last-week/{name}")
            if st == 200 and isinstance(dl, dict):
                pkg.weekly_downloads = int(dl.get("downloads") or 0)
        except Exception:  # noqa: BLE001,S110
            pass
    return pkg


# -- crates.io ------------------------------------------------------------------------------


def _crates(name: str, f: Fetcher, want_downloads: bool) -> PackageInfo:
    status, data = f.get(f"https://crates.io/api/v1/crates/{quote(name)}")
    if status in (404, 410):
        return PackageInfo("crates", name, False)
    if not isinstance(data, dict) or not isinstance(data.get("crate"), dict):
        return _unexpected("crates", name, status)
    c = data["crate"]
    recent = c.get("recent_downloads")
    return PackageInfo(
        "crates",
        c.get("id", name),
        True,
        created=c.get("created_at"),
        latest=c.get("max_stable_version") or c.get("max_version"),
        versions=len(data.get("versions") or []) or None,
        weekly_downloads=int(recent / 13) if isinstance(recent, int) else None,  # 90-day figure
        repository=c.get("repository"),
    )


# -- Go module proxy -------------------------------------------------------------------------


def _go_escape(path: str) -> str:
    return re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), path)


def _go(name: str, f: Fetcher, want_downloads: bool) -> PackageInfo:
    parts = name.split("/")
    unclear: int | None = None
    # `go install` names a package; its module may be a parent path.
    for end in range(len(parts), max(1, len(parts) - 4), -1):
        module = "/".join(parts[:end])
        status, data = f.get(f"https://proxy.golang.org/{_go_escape(module)}/@latest")
        if status == 200 and isinstance(data, dict):
            return PackageInfo(
                "go",
                module,
                True,
                latest=data.get("Version"),
                repository=f"https://{module}" if module.startswith(("github.com/", "gitlab.com/")) else None,
            )
        if status not in (404, 410):
            unclear = status
    if unclear is not None:
        return _unexpected("go", name, unclear)
    return PackageInfo("go", name, False)


# -- RubyGems -------------------------------------------------------------------------------


def _rubygems(name: str, f: Fetcher, want_downloads: bool) -> PackageInfo:
    status, data = f.get(f"https://rubygems.org/api/v1/gems/{quote(name)}.json")
    if status in (404, 410):
        return PackageInfo("rubygems", name, False)
    if not isinstance(data, dict):
        return _unexpected("rubygems", name, status)
    created = None
    versions = None
    st, vers = f.get(f"https://rubygems.org/api/v1/versions/{quote(name)}.json")
    if st == 200 and isinstance(vers, list) and vers:
        versions = len(vers)
        created = min((v.get("created_at") for v in vers if v.get("created_at")), default=None)
    return PackageInfo(
        "rubygems",
        data.get("name", name),
        True,
        created=created,
        latest=data.get("version"),
        versions=versions,
        repository=data.get("source_code_uri") or data.get("homepage_uri"),
    )


_LOOKUPS = {"pypi": _pypi, "npm": _npm, "crates": _crates, "go": _go, "rubygems": _rubygems}
