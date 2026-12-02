# Getting started

## Install

```bash
pip install git+https://github.com/shah2017/realdep
realdep --version
```

## Try it

```bash
realdep check -- pip install requests reqeusts sklearn
realdep check -- "cd web && npm i react expresss"
realdep pkg npm react-codeshift
```

Exit codes: `0` nothing blocked, `3` something blocked (or warned, with `--strict`), `2` error.

## Protect your coding agent

```bash
realdep hook --print-config
```

Merge the printed block into your agent's hooks settings, user-wide or per project. From then on,
every shell command and every edit to a dependency manifest is checked before it runs. See
[hooks.md](hooks.md).

## Gate pull requests

```bash
realdep scan requirements.txt pyproject.toml package.json
```

See [ci.md](ci.md).

## Tune it

Create `.realdep.json` in your project (or `~/.realdep/config.json` for all projects):

```json
{
  "allow": ["pypi:our-internal-lib", "npm:@acme/ui"],
  "deny": ["event-stream"],
  "block_if_newer_than_days": 7,
  "alias_level": "block"
}
```

All settings: [configuration.md](configuration.md).
