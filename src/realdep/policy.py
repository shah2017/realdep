"""Verdicts: allow, warn or block, with reasons an agent can act on."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .names import import_alias, normalize, popularity_rank, similar_popular
from .parse import Request
from .registry import REGISTRY_NAMES, PackageInfo

LEVELS = ("allow", "warn", "block")
RANK = {lvl: i for i, lvl in enumerate(LEVELS)}


@dataclass
class Verdict:
    request: Request
    level: str
    reasons: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    info: PackageInfo | None = None

    def raise_to(self, level: str, reason: str) -> None:
        if RANK[level] > RANK[self.level]:
            self.level = level
        self.reasons.append(reason)

    def to_dict(self) -> dict[str, Any]:
        r = self.request
        return {
            "ecosystem": r.ecosystem,
            "name": r.name,
            "spec": r.spec,
            "kind": r.kind,
            "origin": r.origin,
            "level": self.level,
            "reasons": self.reasons,
            "suggestions": self.suggestions,
            "info": self.info.to_dict() if self.info else None,
        }


def _listed(cfg_list: list[str], req: Request) -> bool:
    n = normalize(req.ecosystem, req.name)
    return any(item == f"{req.ecosystem}:{n}" or item == n for item in (normalize(req.ecosystem, x) for x in cfg_list))


def needs_lookup(req: Request, cfg: Config) -> bool:
    if req.kind != "registry" or _listed(cfg.allow, req) or _listed(cfg.deny, req):
        return False
    if any("custom" in n for n in req.notes):
        return False
    return popularity_rank(req.ecosystem, req.name) is None or import_alias(req.ecosystem, req.name) is not None


def evaluate(req: Request, info: PackageInfo | None, cfg: Config) -> Verdict:
    v = Verdict(req, "allow", info=info)
    registry = REGISTRY_NAMES.get(req.ecosystem, req.ecosystem)
    for note in req.notes:
        if "dependency confusion" in note:
            v.raise_to("warn", note)
        elif "alias" in note:
            v.reasons.append(note)
    if _listed(cfg.deny, req):
        v.raise_to("block", "on the deny list")
        return v
    if _listed(cfg.allow, req):
        v.reasons.append("on the allow list")
        return v
    if req.kind != "registry":
        v.raise_to("warn", f"installs from a {req.kind} source, not {registry}: not verified")
        return v
    if any("custom" in n for n in req.notes):
        v.raise_to("warn", "uses a custom index or registry: not verified")
        return v

    alias = import_alias(req.ecosystem, req.name)
    if alias:
        v.suggestions.append(alias)
        v.raise_to(cfg.alias_level, f"'{req.name}' is an import name; the package that provides it is '{alias}'")

    rank = popularity_rank(req.ecosystem, req.name)
    if rank is not None and not alias:
        v.reasons.append(f"widely used (top {rank} on {registry})")
        return v

    if info is None or info.exists is None:
        why = info.error if info and info.error else "registry unreachable"
        v.raise_to("block" if cfg.fail_closed else "warn", f"could not verify on {registry} ({why})")
        return v

    similar = similar_popular(req.ecosystem, req.name)
    if not info.exists:
        hint = similar[:1] or v.suggestions[:1]
        v.suggestions = list(dict.fromkeys(v.suggestions + similar))
        msg = f"'{req.name}' does not exist on {registry}; it may be a hallucinated name"
        if hint:
            msg += f". Did you mean '{hint[0]}'?"
        v.raise_to("block", msg)
        return v

    age = info.age_days()
    weekly = info.weekly_downloads
    established = (age is not None and age >= 365) and (weekly is None or weekly >= cfg.min_weekly_downloads)

    if similar:
        v.suggestions = list(dict.fromkeys(v.suggestions + similar))
        msg = f"name is one or two characters away from the popular package '{similar[0]}' (possible typosquat)"
        # A look-alike is only trusted if it is heavily used in its own right;
        # typo traffic alone gives squats hundreds of downloads a week.
        trusted = established and weekly is not None and weekly >= cfg.typosquat_trusted_weekly
        v.raise_to("warn" if trusted else "block", msg)

    if (
        age is not None
        and age < 365
        and (info.versions or 0) <= 2
        and (weekly is None or weekly < cfg.profile_max_weekly)
    ):
        # Without download data (statistics service down or rate limited) the
        # profile is incomplete, so warn rather than block a possibly real package.
        v.raise_to(
            "block" if weekly is not None else "warn",
            f"matches the slopsquatting profile: first published {age} day(s) ago, "
            f"{info.versions or 0} release(s), {weekly if weekly is not None else 'unknown'} downloads last week",
        )
    if (info.versions or 0) == 1 and info.latest in ("0.0.0", "0.0.1", "0.0.1-security", "1.0.0-placeholder"):
        v.raise_to("warn", f"only release is a placeholder version ({info.latest})")

    if age is not None and age < cfg.block_if_newer_than_days:
        v.raise_to("block", f"first published {age} day(s) ago (newly registered names are the slopsquatting pattern)")
    elif age is not None and age < cfg.warn_if_newer_than_days:
        v.raise_to("warn", f"first published only {age} day(s) ago")

    if weekly is not None and weekly < cfg.min_weekly_downloads and (info.versions or 0) <= 3:
        v.raise_to("warn", f"very little use ({weekly} downloads last week, {info.versions or 0} release(s))")
    if info.install_scripts:
        v.raise_to("warn", f"runs install scripts: {', '.join(info.install_scripts)}")
    if info.deprecated:
        v.raise_to("warn", f"deprecated: {info.deprecated[:160]}")
    if not info.repository and (age is None or age < 365):
        v.reasons.append("no source repository linked")
    return v
