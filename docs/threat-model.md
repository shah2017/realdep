# Threat model

## Stops

| Attack | How |
|---|---|
| Agent installs a hallucinated name that an attacker registered (slopsquatting) | Not found → block. Registered recently with few releases and downloads → block (profile) |
| Agent typo (`reqeusts`, `expresss`, `requests_oauth`) | Edit distance and separator comparison against popular names → block unless the look-alike is heavily used itself |
| Import-name confusion (`pip install sklearn`) | Alias table → warn or block, with the real name |
| Dependency confusion through `--extra-index-url` | Warn |
| Hallucinated dependencies written into manifests | Write/Edit hook diffing, plus `realdep scan` in CI |
| Install-time code execution in npm packages | Install scripts flagged |

## Does not stop

| Gap | Mitigation |
|---|---|
| A long-established package that is hijacked or turns malicious | Malware and vulnerability scanners, pinned versions, lockfiles |
| Packages installed by build scripts or other tools the hook never sees | Run `realdep scan` on manifests in CI. Use network egress controls. |
| Private registries | Flagged as unverifiable. Allow-list your internal names. |
| Novel squats that look established (old, many releases, inflated downloads) | Heuristic limits. Keep a deny list. |

## Realdep's own attack surface

| Surface | Control |
|---|---|
| Network | HTTPS only; fixed official registry hosts; redirects only within the same host; 6 s timeout; responses capped at 25 MB |
| Names in URLs | Validated per ecosystem before use, then URL-quoted. Path traversal and odd characters never reach a request. |
| Reading files | Hook mode reads only the manifest being edited and `-r` requirement files that are `*.txt`/`*.in`, under 1 MB, inside the working directory. `pip install -r ~/.ssh/id_rsa` is refused, so file contents can never be sent to a registry as "package names". |
| Hostile input | Commands capped at 200,000 characters, at most 50 lookups per event, linear-time parsing (regression-tested) |
| Terminal output | Control and bidi characters stripped from names before printing |
| Failure mode | Fail-open by default (configurable) so a registry outage does not stop work |
| Supply chain | Zero runtime dependencies |
