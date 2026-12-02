from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest


def days_ago(n: int) -> str:
    return (datetime.now(UTC) - timedelta(days=n)).isoformat().replace("+00:00", "Z")


class FakeRegistry:
    """Serves canned registry responses keyed by URL; everything else is 404."""

    def __init__(self) -> None:
        self.routes: dict[str, tuple[int, object]] = {}
        self.calls: list[str] = []
        self.fail = False

    def pypi(self, name, *, age=2000, versions=30, weekly=100000, repo=True):
        files = [{"upload_time_iso_8601": days_ago(age)}]
        releases = {f"1.{i}": files for i in range(versions)}
        urls = {"Source": f"https://github.com/x/{name}"} if repo else {}
        self.routes[f"https://pypi.org/pypi/{name}/json"] = (
            200,
            {"info": {"name": name, "version": "1.0", "project_urls": urls}, "releases": releases},
        )
        self.routes[f"https://pypistats.org/api/packages/{name.lower()}/recent"] = (
            200,
            {"data": {"last_week": weekly}},
        )

    def npm(self, name, *, age=2000, versions=30, weekly=100000, scripts=None, latest="1.0.0"):
        enc = name.replace("/", "%2F")
        vers = {f"1.{i}.0": {} for i in range(versions - 1)}
        vers[latest] = {"scripts": scripts or {}}
        self.routes[f"https://registry.npmjs.org/{enc}"] = (
            200,
            {
                "time": {"created": days_ago(age)},
                "dist-tags": {"latest": latest},
                "versions": vers,
                "repository": {"url": "git+https://github.com/x/y"},
            },
        )
        self.routes[f"https://api.npmjs.org/downloads/point/last-week/{name}"] = (200, {"downloads": weekly})

    def get(self, url, headers=None):
        self.calls.append(url)
        if self.fail:
            raise OSError("network down")
        return self.routes.get(url, (404, None))


@pytest.fixture
def reg():
    return FakeRegistry()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("REALDEP_HOME", str(tmp_path / "home"))
