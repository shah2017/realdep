from __future__ import annotations

import json

from realdep.cli import EXIT_OK, main
from realdep.config import Config
from realdep.parse import Request
from realdep.policy import evaluate
from realdep.registry import PackageInfo

from .conftest import days_ago


def test_doctor_offline(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".realdep.json").write_text('{"allow": ["secret-internal-pkg"], "deny": ["x"]}')
    assert main(["doctor"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "realdep doctor" in out and "not tested" in out
    assert "secret-internal-pkg" not in out and "allow: 1 entry" in out


def test_doctor_json(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["doctor", "--json"]) == EXIT_OK
    info = json.loads(capsys.readouterr().out)
    assert info["bundled_popularity_data"]["pypi"] > 1000


def test_profile_only_warns_when_downloads_unknown():
    info = PackageInfo(
        "pypi",
        "brand-new-real-lib",
        True,
        created=days_ago(60),
        versions=1,
        weekly_downloads=None,
        repository="https://github.com/x/y",
    )
    v = evaluate(Request("pypi", "brand-new-real-lib"), info, Config())
    assert v.level == "warn"
    info.weekly_downloads = 5
    assert evaluate(Request("pypi", "brand-new-real-lib"), info, Config()).level == "block"
