"""Registry client behaviour under hostile or broken networks."""

from __future__ import annotations

import io
import urllib.error
import urllib.request

import pytest

from realdep.checker import check
from realdep.config import Config
from realdep.parse import from_command
from realdep.registry import HttpFetcher, PackageInfo, _SameHostRedirect, lookup

PORTAL = "<html><body>Please sign in to the hotel Wi-Fi</body></html>"

ROUTES = {
    "pypi": "https://pypi.org/pypi/zzpkg/json",
    "npm": "https://registry.npmjs.org/zzpkg",
    "crates": "https://crates.io/api/v1/crates/zzpkg",
    "rubygems": "https://rubygems.org/api/v1/gems/zzpkg.json",
}


@pytest.mark.parametrize("eco", sorted(ROUTES))
def test_captive_portal_is_unknown_not_missing(reg, eco):
    reg.routes[ROUTES[eco]] = (200, PORTAL)
    info = lookup(eco, "zzpkg", reg)
    assert info.exists is None and "captive portal" in info.error


@pytest.mark.parametrize("eco", sorted(ROUTES))
def test_404_is_missing(reg, eco):
    assert lookup(eco, "zzpkg", reg).exists is False


def test_go_captive_portal_is_unknown(reg):
    reg.routes["https://proxy.golang.org/github.com/acme/tool/@latest"] = (200, PORTAL)
    assert lookup("go", "github.com/acme/tool", reg).exists is None


def test_go_all_404_is_missing(reg):
    assert lookup("go", "github.com/acme/tool/cmd/x", reg).exists is False


@pytest.mark.parametrize(
    "body",
    [
        {"info": "not-a-dict"},
        {"info": {}, "releases": {"1.0": "garbage"}},
        {"info": {}, "releases": {"1.0": [None]}},
    ],
)
def test_malformed_pypi_json_never_crashes(reg, body):
    reg.routes[ROUTES["pypi"]] = (200, body)
    info = lookup("pypi", "zzpkg", reg)
    assert isinstance(info, PackageInfo) and info.exists in (None, True)


def test_crates_without_crate_object_is_unknown(reg):
    reg.routes[ROUTES["crates"]] = (200, {"errors": []})
    assert lookup("crates", "zzpkg", reg).exists is None


def test_network_down_is_unknown(reg):
    reg.fail = True
    info = lookup("pypi", "zzpkg", reg)
    assert info.exists is None and "network down" in info.error


def test_download_stats_failure_is_ignored(reg):
    reg.pypi("zzpkg")
    del reg.routes["https://pypistats.org/api/packages/zzpkg/recent"]
    reg.routes["https://pypistats.org/api/packages/zzpkg/recent"] = (200, PORTAL)
    info = lookup("pypi", "zzpkg", reg)
    assert info.exists is True and info.weekly_downloads is None


def test_invalid_names_never_reach_the_network(reg):
    for bad in ["../../etc/passwd", "a b", "x?y=1", "@evil/../x", "-rf", ""]:
        assert lookup("pypi", bad, reg).exists is False
        assert lookup("npm", bad, reg).exists is False
    assert reg.calls == []


def test_captive_portal_warns_instead_of_blocking(reg):
    reg.routes[ROUTES["pypi"]] = (200, PORTAL)
    v = check(from_command("pip install zzpkg").requests, Config(), fetcher=reg)[0]
    assert v.level == "warn" and "could not verify" in v.reasons[-1]
    v = check(from_command("pip install zzpkg").requests, Config(fail_closed=True), fetcher=reg)[0]
    assert v.level == "block"


# -- HttpFetcher ----------------------------------------------------------------------


class _Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Opener:
    def __init__(self, result):
        self.result = result
        self.requests = []

    def open(self, req, timeout):
        self.requests.append((req, timeout))
        if isinstance(self.result, Exception):
            raise self.result
        return _Resp(self.result)


def _fetcher(result, **kw):
    f = HttpFetcher(**kw)
    f._opener = _Opener(result)
    return f


def test_fetcher_refuses_plain_http():
    with pytest.raises(ValueError):
        _fetcher(b"{}").get("http://pypi.org/pypi/x/json")


def test_fetcher_caps_response_size():
    assert _fetcher(b"x" * 101, max_bytes=100).get("https://pypi.org/x") == (200, {"__too_large__": True})


def test_fetcher_non_json_body_returns_text():
    assert _fetcher(PORTAL.encode()).get("https://pypi.org/x") == (200, PORTAL)


def test_fetcher_404_and_5xx():
    gone = urllib.error.HTTPError("https://pypi.org/x", 404, "nf", {}, None)
    assert _fetcher(gone).get("https://pypi.org/x") == (404, None)
    boom = urllib.error.HTTPError("https://pypi.org/x", 503, "down", {}, None)
    with pytest.raises(urllib.error.HTTPError):
        _fetcher(boom).get("https://pypi.org/x")
    assert lookup("pypi", "zzpkg", _fetcher(boom)).exists is None


def test_fetcher_sends_timeout_and_user_agent():
    f = _fetcher(b"{}", timeout=3.0)
    f.get("https://pypi.org/x")
    req, timeout = f._opener.requests[0]
    assert timeout == 3.0 and req.get_header("User-agent").startswith("realdep/")


@pytest.mark.parametrize(
    ("new", "allowed"),
    [
        ("https://pypi.org/simple/x/", True),
        ("http://pypi.org/pypi/x/json", False),
        ("https://evil.example/pypi/x/json", False),
        ("https://pypi.org.evil.example/x", False),
    ],
)
def test_redirects_stay_on_https_same_host(new, allowed):
    req = urllib.request.Request("https://pypi.org/pypi/x/json")
    out = _SameHostRedirect().redirect_request(req, None, 302, "Found", {}, new)
    assert (out is not None) is allowed
