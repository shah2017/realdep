"""Run requests through cache, registry lookups and policy."""

from __future__ import annotations

import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import Config, home
from .parse import Request
from .policy import Verdict, evaluate, needs_lookup
from .registry import Fetcher, HttpFetcher, PackageInfo, lookup

MAX_REQUESTS = 50  # per command or file; protects against pathological input
NOT_FOUND_TTL = 3600.0


class Cache:
    """Small JSON cache of registry answers. Errors are never cached."""

    def __init__(self, path: Path | None, ttl_hours: float) -> None:
        self.path = path
        self.ttl = ttl_hours * 3600
        self._data: dict[str, dict] = {}
        self._dirty = False
        if path and path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = raw
            except (OSError, ValueError):
                self._data = {}

    def get(self, key: str) -> PackageInfo | None:
        entry = self._data.get(key)
        if not isinstance(entry, dict):
            return None
        info = entry.get("info") or {}
        ttl = self.ttl if info.get("exists") else min(self.ttl, NOT_FOUND_TTL)
        if time.time() - float(entry.get("at", 0)) > ttl:
            return None
        try:
            return PackageInfo.from_dict(info)
        except TypeError:
            return None

    def put(self, key: str, info: PackageInfo) -> None:
        if info.exists is None:
            return
        self._data[key] = {"at": time.time(), "info": info.to_dict()}
        self._dirty = True

    def save(self) -> None:
        if not (self.path and self._dirty):
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".cache-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def default_cache(cfg: Config) -> Cache:
    return Cache(home() / "cache.json", cfg.cache_ttl_hours)


def check(
    requests: list[Request], cfg: Config, *, fetcher: Fetcher | None = None, cache: Cache | None = None
) -> list[Verdict]:
    fetcher = fetcher or HttpFetcher()
    unique: dict[str, Request] = {}
    for r in requests[:MAX_REQUESTS]:
        unique.setdefault(f"{r.key}|{r.kind}|{r.notes}", r)
    reqs = list(unique.values())

    infos: dict[str, PackageInfo | None] = {}
    todo = []
    for r in reqs:
        if not needs_lookup(r, cfg):
            continue
        cached = cache.get(r.key) if cache else None
        if cached:
            infos[r.key] = cached
        elif r.key not in [t.key for t in todo]:
            todo.append(r)
    if todo:
        with ThreadPoolExecutor(max_workers=min(8, len(todo))) as pool:
            results = list(pool.map(lambda r: lookup(r.ecosystem, r.name, fetcher), todo))
        for r, info in zip(todo, results, strict=True):
            infos[r.key] = info
            if cache:
                cache.put(r.key, info)
        if cache:
            cache.save()
    return [evaluate(r, infos.get(r.key), cfg) for r in reqs]
