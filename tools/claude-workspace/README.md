# Claude workspace backup

A backup of the Claude Code setup that lives **outside** this repo, in the
parent workspace `D:\AI simpabo\` (that folder is not under git):

| File here | Live copy |
|---|---|
| `CLAUDE.md` | `D:\AI simpabo\CLAUDE.md` |
| `settings.json` | `D:\AI simpabo\.claude\settings.json` (the hook wiring) |
| `hooks/strip_env_bom.py` | `D:\AI simpabo\.claude\hooks\strip_env_bom.py` |
| `hooks/run_settlement_tests.py` | `D:\AI simpabo\.claude\hooks\run_settlement_tests.py` |

Everything in this folder is inert: nothing reads or runs it, Railway ignores
it, and the hooks still run from `D:\AI simpabo\.claude\hooks\`. Do not point
`settings.json` at this folder. Not backed up: `settings.local.json` (local
permissions only) and `__pycache__/`.

## Restore

Run from `D:\AI simpabo\football-bot\tools\claude-workspace` in PowerShell:

```powershell
New-Item -ItemType Directory -Force "D:\AI simpabo\.claude\hooks" | Out-Null
Copy-Item hooks\*.py "D:\AI simpabo\.claude\hooks\"
Copy-Item CLAUDE.md "D:\AI simpabo\CLAUDE.md"
Copy-Item settings.json "D:\AI simpabo\.claude\settings.json"
```

If `.claude\settings.json` already exists and has other settings, merge in only
its `"hooks"` block instead of overwriting the file.

Paths are hard-coded:

- `settings.json` runs the hooks with `C:\Users\User\AppData\Local\Python\bin\python.exe`.
  Keep that full path. Never use bare `python`: on this machine it is the
  Microsoft Store stub, so a hook written that way never runs.
- Both scripts point at `D:\AI simpabo\football-bot` (`BOT_DIR` / `ENV_PATH`).
  If the workspace or the interpreter moves, change these paths in the restored
  copies.

To check the test hook works (exit code 0 means the tests passed, 2 means they
failed):

```powershell
'{"tool_input":{"file_path":"D:\\AI simpabo\\football-bot\\auto_results.py"}}' |
  & "C:\Users\User\AppData\Local\Python\bin\python.exe" "D:\AI simpabo\.claude\hooks\run_settlement_tests.py"
$LASTEXITCODE
```

Then restart Claude Code so it loads the hooks.

## Keeping this current

This is a snapshot, so it goes stale when the live files change. After editing
a hook, `settings.json` or the workspace `CLAUDE.md`, copy the files back here
and commit:

```powershell
Copy-Item "D:\AI simpabo\.claude\hooks\*.py" hooks\
Copy-Item "D:\AI simpabo\CLAUDE.md", "D:\AI simpabo\.claude\settings.json" .
```
