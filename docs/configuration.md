# Configuration

Settings are read from `~/.realdep/config.json` (or `$REALDEP_HOME/config.json`), then from the
nearest `.realdep.json` walking up from the working directory. Project values override user values.
`allow` and `deny` lists are merged. Unknown keys are rejected, so typos cannot silently disable a
setting.

| Key | Default | Meaning |
|---|---|---|
| `allow` | `[]` | Never checked. `"name"` or `"ecosystem:name"`, e.g. `"pypi:internal-lib"` |
| `deny` | `[]` | Always blocked |
| `block_if_newer_than_days` | `7` | Block packages first published more recently than this |
| `warn_if_newer_than_days` | `30` | Warn below this age |
| `min_weekly_downloads` | `50` | "Very little use" threshold |
| `typosquat_trusted_weekly` | `10000` | A popular-name look-alike is only downgraded to a warning above this many weekly downloads |
| `profile_max_weekly` | `200` | Download ceiling of the slopsquatting profile (new, 1-2 releases) |
| `alias_level` | `"warn"` | `"block"` to block import-name confusion such as `sklearn` |
| `fail_closed` | `false` | Block when the registry cannot be reached, or when Realdep errors in hook mode |
| `block_on_warn` | `false` | In hook mode, treat warnings as blocks |
| `cache_ttl_hours` | `24` | Registry answer cache lifetime |

## Environment

| Variable | Purpose |
|---|---|
| `REALDEP_HOME` | Config and cache directory (default `~/.realdep`) |
