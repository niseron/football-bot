# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this directory is

`D:\AI simpabo` is a multi-project workspace, **not a git repository itself**. Each sub-project manages its own git state; run all git commands from inside the relevant sub-directory.

| Directory | What it is |
|---|---|
| `football-bot/` | **The main active project.** Python betting-picks bot (football + separate tennis pipeline), its own git repo → `github.com/niseron/football-bot`, auto-deployed to Railway on every push to `main`. |
| `football-website/` | Single static landing page (`index.html`) for the FootballPicks brand. No build step. |
| `Football Picks Logo/` | Branding image assets (PNGs) for the picks bot. |
| `caveman-main/` | Vendored copy of the third-party Caveman plugin (JuliusBrussee/caveman). Do not modify — reinstall/update from upstream instead. |
| `.claude/skills/` | The live project-scoped custom skills loaded by Claude Code. |
| `Claude Skills Albert Olgaard/` | Downloaded source copies of those same skills. Treat `.claude/skills/` as the active copy; keep this folder as the archive. |
| `AI projects to build/` | `projects.txt` — a short list of project ideas. |

## Working in football-bot

Before touching anything in `football-bot/`, read `football-bot/CLAUDE.md` and `football-bot/PROJECT_SUMMARY.md` — they carry the binding rules (env loading via `env_loader.load_env()`, Discord-only delivery repo-wide since 18 Aug 2026 — Telegram fully removed, fail-silent Discord layer) and the full architecture, environment variables, and command reference.

Non-negotiables that apply from anywhere in this workspace:

- Any change in `football-bot/` must be committed **and pushed to `main`** before ending the task — Railway auto-deploys from `main`, so an unpushed change means production is stale.
- Production runs on Railway (Linux). Local Windows runs cannot prove what production rendered or delivered; verify delivered artifacts via Discord/the Google Sheet, not local output.
- The local `picks.db` and `picks_tracker.xlsx` are stale local artifacts — the Google Sheet is the durable log.
- This folder is not under git: `football-bot/tools/claude-workspace/` is the only versioned copy of this `CLAUDE.md`, `.claude/settings.json` and `.claude/hooks/*.py`. After editing any of them, copy them back there in the same change, then commit and push football-bot (full rule in `football-bot/CLAUDE.md` → Working Rules).

Common commands (run from `football-bot/`; full list in `PROJECT_SUMMARY.md` §9):

```
python _run_now.py                 # one-shot: fetch + analyse + post football picks now
python tennis_main.py --now        # one-shot tennis picks
python auto_results.py --results   # check + settle football results now
python discord_bot.py --test       # test every configured Discord channel
python calibration.py              # print calibration / edge / CLV reports
```

There is no linter. The only tests are in `football-bot/tests/` (pure, no network: `python -m unittest discover -s tests -t . -v` from `football-bot/`): `test_settlement.py` pins football settlement — `evaluate_pick`, fixture matching and the PENDING reason — `test_staking.py` pins Kelly stake sizing, `test_summary.py` pins the Summary tab layout, and `test_leagues.py` pins how a competition is registered plus the discovery ranking that decides whether a small competition is ever found at all. `test_tennis.py` pins the tennis pipeline (Opus-only model, settlement, stranded rows, result routing, the daily `tennis-picks` overview). `.claude/hooks/run_settlement_tests.py` runs the full suite after every Edit/Write to a football-bot `.py` file, `tennis_*.py` included since 18 Dec 2026, and blocks on failure. Everything else is verified by running the pipeline scripts above and checking the delivered output.

## Environment notes

- Windows machine, no Node.js installed (the Caveman plugin hooks use PowerShell for this reason).
- **`python` on PATH is the Microsoft Store stub** ("Python was not found", exit 49/9009). The real interpreter is `C:\Users\User\AppData\Local\Python\bin\python.exe`; the commands above and the test command need that full path. Every hook in `.claude/settings.json` names it in exec form (`"command"` = that path, `"args"` = the script). Never write a hook as bare `python`: until 18 Dec 2026 all three hooks did, so none of them ever ran.
- `football-bot/.env` must be UTF-8 **without BOM**; always load it through `env_loader.load_env()`, never `dotenv.load_dotenv()` directly. A BOM is now **auto-corrected** at three layers (VS Code keeps re-adding one on save): `load_env()` rewrites the file BOM-free on every bot run, and `.claude/settings.json` hooks run `.claude/hooks/strip_env_bom.py` at session start and after every Edit/Write. Do not add warnings or manual re-save steps for this.
