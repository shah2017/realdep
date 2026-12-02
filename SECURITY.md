# Security policy

## Reporting a vulnerability

**Do not open a public issue.** Report privately via **Security → Report a vulnerability**
(<https://github.com/shah2017/realdep/security/advisories/new>) with the affected version, impact and a
reproduction.

| Step | Target |
|---|---|
| Acknowledgement | 3 business days |
| Assessment | 7 days |
| Fix for critical/high issues | 30 days |

## In scope

- Install commands or manifest edits that install a package without being checked (parser bypasses)
- Ways to make Realdep send local file contents or other data to a registry
- Requests to hosts other than the documented registries
- Super-linear processing of hostile input
- Terminal escape injection through package names
- Allow-listing by an attacker-controlled file outside the documented config locations

## Out of scope

Documented limitations in [docs/threat-model.md](docs/threat-model.md), such as established packages that
turn malicious, or misjudgements that a threshold change in `.realdep.json` resolves.
