from __future__ import annotations

import pytest

from realdep.parse import added_requests, from_command, from_manifest


def names(cmd):
    return [(r.ecosystem, r.name, r.kind) for r in from_command(cmd).requests]


@pytest.mark.parametrize(
    ("cmd", "expected"),
    [
        ("pip install requests", [("pypi", "requests", "registry")]),
        (
            "pip3 install -U 'fastapi[all]>=0.110' uvicorn==0.29",
            [("pypi", "fastapi", "registry"), ("pypi", "uvicorn", "registry")],
        ),
        ("python -m pip install --user rich", [("pypi", "rich", "registry")]),
        ("py -m pip install -i https://pypi.org/simple httpx", [("pypi", "httpx", "registry")]),
        ("uv pip install polars", [("pypi", "polars", "registry")]),
        ("uv add 'pydantic>=2' --dev", [("pypi", "pydantic", "registry")]),
        ("poetry add django@^5.0", [("pypi", "django", "registry")]),
        ("uvx ruff check .", [("pypi", "ruff", "registry")]),
        ("pipx install black", [("pypi", "black", "registry")]),
        ("pip install git+https://github.com/x/y.git#egg=y", [("pypi", "y", "git")]),
        ("pip install ./dist/pkg-1.0.whl", [("pypi", "./dist/pkg-1.0.whl", "path")]),
        ("npm install express", [("npm", "express", "registry")]),
        ("npm i -D @types/node@20 typescript", [("npm", "@types/node", "registry"), ("npm", "typescript", "registry")]),
        ("cd web && npm i left-pad && npm test", [("npm", "left-pad", "registry")]),
        ("yarn add react-dom", [("npm", "react-dom", "registry")]),
        ("pnpm add -w zod", [("npm", "zod", "registry")]),
        ("bun add hono", [("npm", "hono", "registry")]),
        ("npx create-next-app@latest my-app", [("npm", "create-next-app", "registry")]),
        ("npm i lodash-alias@npm:lodash@4", [("npm", "lodash", "registry")]),
        ("npm i user/repo", [("npm", "user/repo", "git")]),
        ("cargo add serde --features derive", [("crates", "serde", "registry")]),
        ("go get github.com/spf13/cobra@v1.8.0", [("go", "github.com/spf13/cobra", "registry")]),
        ("gem install rails -v 7.1", [("rubygems", "rails", "registry")]),
        ("sudo -E pip install numpy", [("pypi", "numpy", "registry")]),
        ("FOO=1 npm install axios; echo done", [("npm", "axios", "registry")]),
        ("npm test && npm run build", []),
        ("pip list", []),
        ("echo 'pip install requests'", []),
        ("git commit -m 'npm install fix'", []),
    ],
)
def test_commands(cmd, expected):
    assert names(cmd) == expected


def test_requirement_file_and_index_notes():
    p = from_command("pip install -r requirements.txt --extra-index-url https://my.example/simple flask")
    assert p.requirement_files == ["requirements.txt"]
    assert any("dependency confusion" in n for n in p.requests[0].notes)
    p = from_command("pip install -i https://my.example/simple internal-lib")
    assert any("custom" in n for n in p.requests[0].notes)


def test_unbalanced_quotes_do_not_crash():
    assert from_command("pip install 'requests").requests


def test_manifests():
    req = from_manifest("requirements.txt", "requests==2.31\n# comment\n-e ./local\nflask>=3 ; python_version>'3.8'\n")
    assert [(r.name, r.kind) for r in req.requests] == [
        ("requests", "registry"),
        ("./local", "path"),
        ("flask", "registry"),
    ]
    pkg = from_manifest(
        "package.json",
        '{"dependencies":{"react":"^18","local":"file:../x","gh":"user/repo"},"devDependencies":{"vitest":"1"}}',
    )
    assert {(r.name, r.kind) for r in pkg.requests} == {
        ("react", "registry"),
        ("local", "path"),
        ("gh", "git"),
        ("vitest", "registry"),
    }
    py = from_manifest(
        "pyproject.toml",
        '[project]\ndependencies=["httpx>=0.27"]\n[project.optional-dependencies]\ndev=["pytest"]\n'
        '[tool.poetry.dependencies]\npython="^3.11"\nrich="*"\n',
    )
    assert {r.name for r in py.requests} == {"httpx", "pytest", "rich"}
    cargo = from_manifest(
        "Cargo.toml", '[dependencies]\nserde={version="1",features=["derive"]}\nlocal={path="../l"}\n'
    )
    assert [r.name for r in cargo.requests] == ["serde"]
    gomod = from_manifest(
        "go.mod", "module x\n\nrequire (\n\tgithub.com/a/b v1.0.0\n)\nrequire github.com/c/d v2.0.0\n"
    )
    assert [r.name for r in gomod.requests] == ["github.com/a/b", "github.com/c/d"]
    gem = from_manifest("Gemfile", "source 'https://rubygems.org'\ngem 'rails', '~> 7'\ngem 'x', git: 'https://g/x'\n")
    assert [(r.name, r.kind) for r in gem.requests] == [("rails", "registry"), ("x", "git")]


def test_malformed_manifest_is_a_warning():
    out = from_manifest("package.json", "{not json")
    assert out.warnings and not out.requests


def test_added_requests():
    old = '{"dependencies":{"react":"^18"}}'
    new = '{"dependencies":{"react":"^18","reqct-dom":"^18"}}'
    assert [r.name for r in added_requests("package.json", old, new).requests] == ["reqct-dom"]
