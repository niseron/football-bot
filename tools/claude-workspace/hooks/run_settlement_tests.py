"""Run football-bot's settlement regression suite after an edit that can break it.

Wired into the PostToolUse (Edit|Write) hook in .claude/settings.json. Reads
the hook payload from stdin; when the edited file is a Python file inside
football-bot/, runs the FULL suite (`python -m unittest discover -s tests -t .`)
there. A failing suite exits 2 with the unittest output on stderr, which Claude
Code feeds back as a blocking message, so a change to evaluate_pick, fixture
matching or tennis settlement cannot break the book unnoticed. Anything else
exits 0 silently.

Added 8 Sep 2026 with tests/test_settlement.py. Tennis files (tennis_*.py) were
skipped until 18 Dec 2026, when the suite did not cover them; tests/test_tennis.py
does now, so every football-bot .py edit runs everything. There is no CI on this
repo and Railway never runs tests, so this hook is the only automatic check.

Run by the full interpreter path in .claude/settings.json: bare `python` on this
machine is the Microsoft Store stub, and until 18 Dec 2026 that meant this hook
never ran at all.
"""
import json
import subprocess
import sys
from pathlib import Path

BOT_DIR = Path(r"D:\AI simpabo\football-bot")
TESTS_DIR = BOT_DIR / "tests"


def _edited_path() -> Path | None:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        return None
    raw = (payload.get("tool_input") or {}).get("file_path")
    if not raw:
        return None
    try:
        return Path(raw).resolve()
    except OSError:
        return None


def main() -> int:
    edited = _edited_path()
    if edited is None or edited.suffix != ".py":
        return 0
    try:
        edited.relative_to(BOT_DIR)
    except ValueError:
        return 0
    if not TESTS_DIR.is_dir():
        return 0

    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
        cwd=str(BOT_DIR),
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode == 0:
        return 0
    sys.stderr.write(
        f"football-bot settlement tests FAILED after editing {edited.name}. "
        "Fix the code (or the test, if the behaviour change is intended) before "
        "committing — this suite guards the most common bet type.\n\n"
    )
    sys.stderr.write(proc.stderr[-6000:])
    sys.stderr.write(proc.stdout[-2000:])
    return 2


if __name__ == "__main__":
    sys.exit(main())
