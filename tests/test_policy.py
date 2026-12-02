from __future__ import annotations

from realdep.checker import Cache, check
from realdep.config import Config
from realdep.parse import Request, from_command


def verdicts(reg, cmd, cfg=None, **kw):
    return {v.request.name: v for v in check(from_command(cmd).requests, cfg or Config(), fetcher=reg, **kw)}


def test_popular_packages_skip_network(reg):
    v = verdicts(reg, "pip install requests numpy")
    assert all(x.level == "allow" for x in v.values()) and reg.calls == []


def test_nonexistent_is_blocked_with_suggestion(reg):
    v = verdicts(reg, "pip install reqeusts")["reqeusts"]
    assert v.level == "block" and v.suggestions[0] == "requests" and "Did you mean 'requests'" in v.reasons[-1]


def test_import_alias(reg):
    reg.pypi("sklearn", age=3000, weekly=50000)
    v = verdicts(reg, "pip install sklearn")["sklearn"]
    assert v.level == "warn" and v.suggestions == ["scikit-learn"]
    v = verdicts(reg, "pip install sklearn", Config(alias_level="block"))["sklearn"]
    assert v.level == "block"


def test_brand_new_package_blocked(reg):
    reg.npm("shiny-new-thing", age=2, versions=1, weekly=3)
    assert verdicts(reg, "npm i shiny-new-thing")["shiny-new-thing"].level == "block"


def test_slopsquat_profile(reg):
    reg.npm("react-codeshift", age=320, versions=1, weekly=15)
    v = verdicts(reg, "npm i react-codeshift")["react-codeshift"]
    assert v.level == "block" and any("slopsquatting profile" in r for r in v.reasons)


def test_typosquat_with_typo_traffic_blocked(reg):
    reg.npm("expresss", age=3000, versions=1, weekly=759, latest="0.0.0")
    v = verdicts(reg, "npm i expresss")["expresss"]
    assert v.level == "block" and v.suggestions[0] == "express"


def test_heavily_used_lookalike_only_warns(reg):
    reg.npm("chalks-x", age=3000, versions=40, weekly=500000)  # not near anything
    assert verdicts(reg, "npm i chalks-x")["chalks-x"].level == "allow"
    reg.npm("expres", age=3000, versions=40, weekly=50000)
    assert verdicts(reg, "npm i expres")["expres"].level == "warn"


def test_established_niche_package_allowed(reg):
    reg.pypi("very-niche-lib", age=1500, versions=12, weekly=300)
    assert verdicts(reg, "pip install very-niche-lib")["very-niche-lib"].level == "allow"


def test_install_scripts_warn(reg):
    reg.npm("needs-build-x", age=1000, versions=10, weekly=2000, scripts={"postinstall": "node x.js"})
    v = verdicts(reg, "npm i needs-build-x")["needs-build-x"]
    assert v.level == "warn" and "postinstall" in v.reasons[-1]


def test_network_failure_fail_open_and_closed(reg):
    reg.fail = True
    assert verdicts(reg, "pip install some-unknown-lib")["some-unknown-lib"].level == "warn"
    assert verdicts(reg, "pip install some-unknown-lib", Config(fail_closed=True))["some-unknown-lib"].level == "block"


def test_allow_and_deny_lists(reg):
    cfg = Config(allow=["pypi:internal-lib"], deny=["requests"])
    v = verdicts(reg, "pip install internal-lib requests", cfg)
    assert v["internal-lib"].level == "allow" and v["requests"].level == "block" and reg.calls == []


def test_non_registry_sources_warn(reg):
    v = verdicts(reg, "pip install git+https://github.com/x/y#egg=y")
    assert v["y"].level == "warn" and reg.calls == []


def test_invalid_names_never_reach_urls(reg):
    from realdep.registry import lookup

    info = lookup("pypi", "../../etc/passwd", reg)
    assert info.exists is False and reg.calls == []
    info = lookup("npm", "Bad Name", reg)
    assert reg.calls == []


def test_cache_roundtrip(reg, tmp_path):
    reg.pypi("cached-lib", age=1500, versions=12, weekly=300)
    cache = Cache(tmp_path / "c.json", 24)
    verdicts(reg, "pip install cached-lib", cache=cache)
    n = len(reg.calls)
    cache2 = Cache(tmp_path / "c.json", 24)
    verdicts(reg, "pip install cached-lib", cache=cache2)
    assert len(reg.calls) == n


def test_errors_are_not_cached(reg, tmp_path):
    reg.fail = True
    cache = Cache(tmp_path / "c.json", 24)
    verdicts(reg, "pip install flaky-lib", cache=cache)
    assert not (tmp_path / "c.json").exists()


def test_request_cap(reg):
    reqs = [Request("pypi", f"pkg{i}") for i in range(500)]
    assert len(check(reqs, Config(), fetcher=reg)) == 50
