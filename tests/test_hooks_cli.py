from __future__ import annotations

import io
import json

from realdep.cli import EXIT_FINDING, EXIT_OK, main
from realdep.config import Config
from realdep.hooks import handle_event, hook_config, run_hook


def ev(tool, **inp):
    return {"session_id": "s", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": inp}


def test_shell_block_message_guides_the_model(reg):
    code, out, err = handle_event(ev("Bash", command="pip install reqeusts"), Config(), fetcher=reg)
    assert code == 2 and "reqeusts" in err and "'reqeusts' -> 'requests'" in err


def test_shell_warn_is_system_message(reg):
    reg.pypi("sklearn", age=3000, weekly=50000)
    code, out, err = handle_event(ev("Bash", command="pip install sklearn"), Config(), fetcher=reg)
    assert code == 0 and "scikit-learn" in json.loads(out)["systemMessage"]


def test_unrelated_commands_are_silent(reg):
    assert handle_event(ev("Bash", command="ls -la && git status"), Config(), fetcher=reg) == (0, "", "")
    assert handle_event(ev("Read", file_path="package.json"), Config(), fetcher=reg) == (0, "", "")


def test_edit_to_package_json_checks_only_new_deps(reg, tmp_path):
    pj = tmp_path / "package.json"
    pj.write_text('{\n  "dependencies": {\n    "react": "^18"\n  }\n}\n')
    e = ev(
        "Edit", file_path=str(pj), old_string='"react": "^18"', new_string='"react": "^18",\n    "reacct-dom": "^18"'
    )
    code, _, err = handle_event(e, Config(), fetcher=reg)
    assert code == 2 and "reacct-dom" in err and "react-dom" in err
    assert not any("react/" in c or c.endswith("/react") for c in reg.calls)


def test_write_requirements(reg, tmp_path):
    e = ev("Write", file_path=str(tmp_path / "requirements.txt"), content="requests\nhuggingface-cli-tools-pro\n")
    code, _, err = handle_event(e, Config(), fetcher=reg)
    assert code == 2 and "huggingface-cli-tools-pro" in err


def test_multiedit(reg, tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("flask\n")
    e = ev("MultiEdit", file_path=str(req), edits=[{"old_string": "flask\n", "new_string": "flask\nflaskk-login\n"}])
    assert handle_event(e, Config(), fetcher=reg)[0] == 2


def test_pip_r_reads_requirements(reg, tmp_path):
    (tmp_path / "reqs.txt").write_text("numpy\nnumpyy-extra\n")
    e = ev("Bash", command="pip install -r reqs.txt")
    e["cwd"] = str(tmp_path)
    assert handle_event(e, Config(), fetcher=reg)[0] == 2


def test_block_on_warn(reg):
    reg.pypi("sklearn", age=3000, weekly=50000)
    assert handle_event(ev("Bash", command="pip install sklearn"), Config(block_on_warn=True), fetcher=reg)[0] == 2


def test_run_hook_fail_open(capsys):
    assert run_hook(stdin=io.StringIO("not json")) == 0
    assert "realdep hook error" in capsys.readouterr().err


def test_hook_config():
    assert hook_config()["hooks"]["PreToolUse"][0]["hooks"][0]["command"] == "realdep hook"


def test_cli_scan(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "requirements.txt").write_text("requests\nnumpy\n")
    assert main(["scan", "requirements.txt"]) == EXIT_OK
    assert "requests" in capsys.readouterr().out


def test_project_config_and_unknown_keys(tmp_path, monkeypatch):
    from realdep.config import ConfigError, load

    (tmp_path / ".realdep.json").write_text('{"deny": ["left-pad"], "block_if_newer_than_days": 3}')
    cfg = load(tmp_path)
    assert cfg.deny == ["left-pad"] and cfg.block_if_newer_than_days == 3
    (tmp_path / ".realdep.json").write_text('{"deny_typo": []}')
    try:
        load(tmp_path)
        raise AssertionError("expected ConfigError")
    except ConfigError:
        pass


def test_cli_deny_list(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".realdep.json").write_text('{"deny": ["left-pad"]}')
    assert main(["check", "--no-cache", "--", "npm", "i", "left-pad"]) == EXIT_FINDING


def test_pip_r_never_reads_files_outside_project_or_non_requirements(reg, tmp_path):
    secret = tmp_path / "id_rsa"
    secret.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabcdefghijklmnop\nqrstuvwxyz012345\n")
    project = tmp_path / "proj"
    project.mkdir()
    for cmd in (f"pip install -r '{secret.as_posix()}'", "pip install -r ../id_rsa", "pip install -r ~/.ssh/id_rsa"):
        e = ev("Bash", command=cmd)
        e["cwd"] = str(project)
        code, out, _ = handle_event(e, Config(), fetcher=reg)
        assert code == 0 and "not checked" in json.loads(out)["systemMessage"]
    assert reg.calls == []  # nothing from the key ever reached a registry


def test_hostile_command_is_fast(reg):
    import time

    t = time.perf_counter()
    handle_event(ev("Bash", command="pip install " + "a" * 150_000 + " && " * 5000), Config(), fetcher=reg)
    assert time.perf_counter() - t < 3.0
