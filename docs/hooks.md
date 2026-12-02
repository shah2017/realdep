# Agent hooks

`realdep hook` reads one JSON event on stdin, in the common pre-tool-use hook format:

```json
{"tool_name": "Bash", "tool_input": {"command": "pip install reqeusts"}, "cwd": "/work/app"}
```

## What it inspects

| Tool | Inspected |
|---|---|
| Shell tools (`Bash`, `PowerShell`, `run_command`, `run_terminal_cmd`, `exec`…) | The command, for install commands. Requirement files passed with `-r` are read, but only `*.txt`/`*.in` files under 1 MB inside the working directory. |
| Write tools (`Write`, `create_file`…) on a manifest | Dependencies in the new content that are not in the file on disk |
| Edit tools (`Edit`, `MultiEdit`, `str_replace`…) on a manifest | The edit is applied in memory to the file on disk, and only newly added dependencies are checked |
| Anything else | Ignored (exit 0, no output) |

## Responses

| Outcome | Exit | Output |
|---|---|---|
| Nothing to check, or all allowed | 0 | none |
| Warnings | 0 | stdout `{"systemMessage": "realdep: …"}` |
| Something blocked | 2 | stderr: reasons plus `Likely intended: 'reqeusts' -> 'requests'` |
| Realdep itself failed | 0 (fail-open) or 2 with `fail_closed` | stderr `realdep hook error: …` |

Exit code 2 from a pre-tool hook cancels the tool call in agents that follow this convention, and the
stderr text is shown to the model. That is what lets the agent correct the name on its own.

## Setup

```bash
realdep hook --print-config
```

```json
{
  "hooks": {
    "PreToolUse": [
      {"matcher": "*", "hooks": [{"type": "command", "command": "realdep hook", "timeout": 30}]}
    ]
  }
}
```

If `realdep` is not on the agent's `PATH`, use the absolute path of the executable. To check only
shell commands, use the agent's matcher syntax to limit the hook to its shell tool. You then lose the
manifest-edit checks.

## Performance

Commands without install verbs return immediately without network access. Popular packages are
answered from the bundled lists. Other lookups take one or two HTTPS requests per package, run in
parallel and cached for 24 hours.
