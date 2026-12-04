# CI

`realdep scan` checks every dependency in the given manifests and exits 3 if anything is blocked
(or warned, with `--strict`).

## GitHub Actions

```yaml
name: dependencies
on: [pull_request]
permissions:
  contents: read
jobs:
  realdep:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: shah2017/realdep@v0.1.3  # installs this exact release
        with:
          files: requirements.txt package.json
```

## Anywhere else

```bash
pip install realdep
realdep scan requirements.txt pyproject.toml package.json --format json
```

Large manifests: up to 50 packages per run are checked against the registry, so run it per manifest
for big projects. Popular packages never need a lookup.
