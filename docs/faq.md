# FAQ

**Does it slow my agent down?**
Commands without install verbs are answered instantly, without network access. Popular packages are
answered from bundled lists. Everything else costs one or two HTTPS calls (typically 0.3 to 1 s) and is
then cached for a day.

**What if a legitimate new package is blocked?**
Add it to `allow` in `.realdep.json`. The block message says exactly which rule fired.

**What data leaves my machine?**
Only package names, sent to the public registry APIs (pypi.org, pypistats.org, registry.npmjs.org,
api.npmjs.org, crates.io, proxy.golang.org, rubygems.org). Nothing else is sent, and nothing at all for
popular packages.

**Why are popular packages not checked against the registry?**
They exist and are not newly registered by definition. Skipping them keeps the hook fast and works
offline. The lists are refreshed with each release.

**Does it replace `npm audit` / `pip-audit`?**
No. Those find known vulnerabilities in real packages. Realdep stops fake, squatted and suspicious names
from being installed at all. Use both.
