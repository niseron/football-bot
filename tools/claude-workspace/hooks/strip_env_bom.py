"""Silently strip a UTF-8 BOM from football-bot/.env if one is present.

VS Code keeps re-saving .env as 'UTF-8 with BOM'. This script is wired into
two Claude Code hooks in .claude/settings.json (SessionStart, and PostToolUse
on Edit|Write) so the file is auto-corrected without anyone thinking about it.
env_loader.load_env() in football-bot does the same fix on every bot run.

Byte-exact except for the BOM: the file is rewritten in binary mode, so
newlines and every other byte are untouched. Always exits 0 — a hook must
never block on this.
"""
import sys
from pathlib import Path

ENV_PATH = Path(r"D:\AI simpabo\football-bot\.env")
UTF8_BOM = b"\xef\xbb\xbf"


def main() -> int:
    try:
        data = ENV_PATH.read_bytes()
    except OSError:
        return 0  # missing/unreadable .env is not this script's problem
    if data.startswith(UTF8_BOM):
        try:
            ENV_PATH.write_bytes(data[len(UTF8_BOM):])
        except OSError:
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
