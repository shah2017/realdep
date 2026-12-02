# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.1] - 2026-12-02

### Added

- `realdep doctor`: prints de-identified diagnostics (versions, platform, configuration shape, health
  checks) ready to paste into an issue. Paths become `~`, the user name and secrets are removed, and
  settings such as webhook URLs or allow/deny lists are reported only as set or as counts.
- Structured GitHub issue forms: bug report, a wrong-result form (false positive or missed detection),
  and feature request, each asking for the `doctor` output and a privacy confirmation.

### Changed

- The slopsquatting profile (new, 1-2 releases, little use) now warns instead of blocks when download
  statistics are unavailable (for example, when pypistats.org rate-limits), so a genuine new package
  is not blocked for missing data.
- `doctor --online` reports the HTTP status of each registry, flagging rate limiting.

## [0.1.0] - 2026-12-02

### Added

- Command parsing for pip, uv, uvx, poetry, pipenv, pdm, rye, pipx, npm, npx, yarn, pnpm, bun, bunx,
  cargo, go and gem, including chained commands, aliases and `-r` requirement files.
- Manifest parsing for requirements files, pyproject.toml, package.json, Cargo.toml, go.mod and Gemfile,
  with added-dependency diffing for agent edits.
- Registry checks against PyPI, npm, crates.io, the Go module proxy and RubyGems (existence, age,
  releases, downloads, install scripts, deprecation), cached for 24 hours.
- Verdicts: hallucinated names, typosquats, the slopsquatting profile, brand-new packages, import-name
  confusion, dependency-confusion flags, with "did you mean" suggestions.
- Bundled popularity lists (5,000 PyPI, 6,000 npm, 500 crates) for offline fast paths.
- `realdep hook` (pre-tool-use, exit 2 blocks), `check`, `pkg`, `scan`, JSON output, GitHub Action.
- Agent skill (`skills/realdep`).
