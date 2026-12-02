# Decision rules

Each package request is evaluated in this order. The verdict is the most severe level any rule
reaches, and every rule that fires adds its reason.

| # | Rule | Verdict | Network? |
|---|---|---|---|
| 1 | On the **deny** list | block | no |
| 2 | On the **allow** list | allow (stop) | no |
| 3 | Not from the registry (git, URL, local path) | warn (stop): cannot be verified | no |
| 4 | Custom index or registry (`-i`, `--registry`, `--source`) | warn (stop) | no |
| 5 | `--extra-index-url` | warn: dependency-confusion risk | no |
| 6 | Python **import name** used as a package name (`sklearn`, `cv2`, `PIL`, `yaml`, `bs4`, `dotenv`, `jwt`…) | warn, or block with `alias_level: block`; suggests the real package | — |
| 7 | In the bundled **popular** list (top 5,000 PyPI, 6,000 npm, 500 crates) | allow (stop) | no |
| 8 | Registry unreachable | warn, or block with `fail_closed` | yes |
| 9 | **Does not exist** | block, with "did you mean" when a popular name is close | yes |
| 10 | Within 1 edit (names of 6 characters or fewer) or 2 edits of a popular name, or the same letters with different separators | block, unless the look-alike has `typosquat_trusted_weekly` (10,000) weekly downloads and is a year old (then warn) | yes |
| 11 | First published less than `block_if_newer_than_days` (7) ago | block | yes |
| 12 | Under a year old, 1-2 releases and fewer than `profile_max_weekly` (200) weekly downloads: the **slopsquatting profile** | block | yes |
| 13 | First published less than `warn_if_newer_than_days` (30) ago | warn | yes |
| 14 | Fewer than `min_weekly_downloads` (50) weekly downloads and at most 3 releases | warn | yes |
| 15 | npm `preinstall` / `install` / `postinstall` / `prepare` scripts | warn | yes |
| 16 | Deprecated, or latest release yanked | warn | yes |
| 17 | Only release is a placeholder version (`0.0.0`, `0.0.1-security`…) | warn | yes |

Notes:

- Name comparison normalises PyPI names (`-`, `_` and `.` are equivalent) and crate names (`-` and `_`).
- npm download counts come from the npm downloads API, PyPI from pypistats.org, and crates from crates.io
  (90-day figure ÷ 13). The Go proxy has no download data, so Go modules are checked for existence only.
- Registry answers are cached for `cache_ttl_hours` (24h). "Not found" answers are cached for at most
  1 hour. Errors are never cached.
