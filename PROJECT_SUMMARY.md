# Football Picks Bot — Project Summary

## 1. Project Overview

An automated football betting analysis bot that:
- Fetches upcoming fixtures from a live football API (RapidAPI)
- Enriches each fixture with last-5 team form and head-to-head history from the same API
- Sends the enriched fixture list to Claude AI (claude-sonnet-4-6) for betting analysis
- Posts the day's picks to Discord at 12:00 Brussels time: a branded PNG card to `picks-cards` and each pick as an embed in its own per-league channel
- Discord is the ONLY delivery surface — Telegram was removed from the whole repo on 18 Aug 2026 (see section 5)
- Automatically checks match results every 30 minutes and updates Google Sheets
- Polls closing odds every 15 minutes as kickoff approaches, for closing line value (CLV) tracking
- Posts a weekly performance summary every Monday at 09:05 Brussels time with a PNG card
- Tracks all picks and P&L in a Google Sheet with conditional formatting, a Picks tab and a Summary tab

Covered competitions: Premier League, Belgian Jupiler Pro League, Bundesliga, La Liga, Serie A, Ligue 1 (the last four added 19 Jul 2026; their 2026-27 seasons open 15-28 Aug 2026, so they produce no fixtures before then), UEFA Champions League (added 4 Aug 2026 — qualifying rounds, league phase and knockouts; **already producing fixtures**, Q3 is under way), UEFA Conference League (added 30 Jul 2026, same three stages), UEFA Nations League (added 22 Sep 2026 — all four tiers A-D, first matchday in the window 24-26 Sep 2026), and FIFA World Cup 2026 (ended 19 Jul 2026). The three UEFA club competitions, the Nations League and the Jupiler Pro League are all matched by stable parent id rather than a pinned feed id — see "Parent-id leagueId resolution" below.

⚠️ **The Jupiler Pro League produced zero picks from the initial commit until 8 Aug 2026.** It was pinned in `LEAGUES` as leagueId `900433`, which the live feed never returns — the Belgian fixtures carry a season-scoped id (`937988` in 2026-27, parent `40`). `partition_fixtures()` therefore matched nothing for it on every run, so its fixtures were never fetched, never analysed and never rejected: the pipeline simply never saw them. Confirmed 8 Aug 2026 against the Google Sheet's Picks tab — 187 logged picks, **0 with League = Jupiler Pro League** (164 FIFA World Cup 2026, 21 Conference League, 2 Friendlies). Fixed 8 Aug 2026 by moving Belgium onto the parent-resolution path. Consequence for calibration: there is no Belgian sample at all, and the League Breakdown's Jupiler row reading zero is a real absence of data, not variance.

Since 9 Jul 2026 the repo also hosts a **fully separate tennis picks system** (ATP/WTA) — see the "Tennis System — SEPARATE from football" section below. The two systems share the Railway process and API keys but no data paths, tabs, or calibration samples. Since 6 Aug 2026 tennis no longer uses The Odds API at all (football-only) — tennis CLV is disabled by choice; see section 7.

---

## 2. File Structure

```
football-bot/
│
├── run_all.py            Entry point for Railway — combines all 4 schedulers into one process
├── main.py               Daily picks: fetches fixtures, enriches with form/H2H, runs Claude analysis, posts to Discord
├── auto_results.py       Automatic result checker — polls API every 30 min, updates Sheets, posts result cards
├── feed_names.py         The ONE place team names are read from the RapidAPI feed (longName → name → shortName; nameless match skipped + logged) — added 4 Nov 2026
├── tests/test_settlement.py  Settlement regression suite (evaluate_pick, fixture matching, PENDING reason, loop) — `python -m unittest discover -s tests -t .`
├── tests/test_feed_names.py  Feed-shape regression suite: picks run + settlement on a feed with no `longName`, nameless-match skip, job-failure alerts
├── feed_status.py        The ONE place a feed match's status is read (string status since 30 Nov 2026 → legacy dict; unreadable status skipped + logged; Postponed never finished; aggregate_known=False) — added 30 Nov 2026
├── tests/test_feed_status.py  Regression suite on verbatim 30 Nov 2026 matches: string status, Postponed/statusId 4, ET margin left PENDING, new leagueId namespace + name gate
├── odds_fixtures.py      Odds API fixtures (/events, free) for a LEAGUE competition the feed carries none of (Jupiler since 30 Nov 2026), and its final scores (/scores, 2 credits) for settling such rows — added 1 Dec 2026
├── tests/test_odds_fixtures.py  1 Dec 2026 suite: new Conference/Nations League ids + discovery by name, the Odds API fixture/result fallback, the flat stats payload, the Opus no-blind-stats gate, the paused referee batch
├── _recovery_picks_nov30.py  One-off: the lost 30 Nov 12:00 slate re-run through daily_picks_job with a kickoff cutoff (guarded by __main__)
├── tests/test_staking.py     Kelly staking regression suite (shrinkage, €0 below break-even, per-pick and daily caps, market-odds basis, club-only sample)
├── closing_odds.py       Closing line value (CLV) tracker — polls odds every 15 min near kickoff, writes 'Closing Odds'
├── weekly_summary.py     Posts Monday performance summary + monthly calibration report to Discord with PNG card
├── excel_tracker.py      Google Sheets data layer — all read/write to the spreadsheet
├── tracker.py            SQLite layer — local backup of every pick in picks.db
├── card_generator.py     Generates branded 1080×1080 PNG cards (picks, results, weekly summary)
├── discord_bot.py        Discord delivery layer — send_to_discord() via Discord REST API (send-only, fail-silent)
├── env_loader.py         .env loading with a UTF-8 BOM guard — all entry points use load_env(), never load_dotenv() directly
│
├── calibration.py        Probability calibration engine — calibration_report() + edge_report() + clv_report()
├── update_result.py      CLI script to manually mark a pick WIN/LOSS/VOID/HALF WIN/HALF LOSS
├── backtest.py           Backtesting script against 2023-24 historical data (CSV output)
├── _run_now.py           Manual one-shot trigger — fetch + analyse + post immediately
│
├── tennis_main.py            TENNIS system (separate) — daily ATP/WTA picks pipeline
├── tennis_excel_tracker.py   TENNIS Sheets layer — 'Tennis Opus' (live) + 'Tennis Picks' (read-only history)
├── tennis_auto_results.py    TENNIS automatic result checker — polls every 30 min via run_all.py
├── tennis_closing_odds.py    TENNIS closing line value (CLV) tracker — **DISABLED 6 Aug 2026** (no-op; tennis makes no Odds API calls)
├── tennis_calibration.py     TENNIS calibration engine — independent reports & 300-pick threshold
├── tennis_update_result.py   CLI to manually settle/override a tennis pick WIN/LOSS/VOID
│
├── cards/                Output folder for generated PNG cards (gitignored)
├── START_BOT.bat         Windows launcher — opens 4 cmd windows for local development
├── Procfile              Railway process definition: worker: python run_all.py
├── runtime.txt           Python version for Railway: python-3.12
├── fonts/                Bundled DejaVu Sans Mono TTFs (+ license) — card text on any OS
├── requirements.txt      Python dependencies
│
├── .env                  Local secrets (not committed — in .gitignore)
├── .gitignore            Excludes .env, picks.db, picks_tracker.xlsx, __pycache__, cards/
└── PROJECT_SUMMARY.md    This file
```

---

## 3. Environment Variables

All of these must be set in Railway's Variables tab (and in `.env` for local use):

> **.env encoding:** save the file as plain UTF-8 **without BOM**. A BOM once made python-dotenv silently fail to load the first line's variable (10 Jul 2026). All entry points now load `.env` via `env_loader.load_env()`, which tolerates a BOM (`utf-8-sig`) and logs a warning when one is present — never call `dotenv.load_dotenv()` directly in new code.

| Variable | Purpose |
|---|---|
| `RAPIDAPI_KEY` | RapidAPI key for the live football data API |
| `ODDS_API_KEY` | The Odds API key for real market odds (h2h/totals/spreads) used to flag value picks |
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude AI analysis |
| `GOOGLE_SHEETS_ID` | ID from the Google Sheet URL (between /d/ and /edit) |
| `GOOGLE_CREDENTIALS_JSON` | Full service account JSON (minified, single line) |
| `DISCORD_BOT_TOKEN` | **Required.** Discord bot token (Developer Portal → Bot → Reset Token). If unset, all delivery is skipped silently and NOTHING is posted anywhere — since 18 Aug 2026 Discord is the only surface, so this is no longer an optional extra. |
| `DISCORD_CHANNELS_JSON` | *Optional per key.* Single-line JSON dict mapping channel keys to Discord channel IDs, e.g. `{"picks-cards":"111...","results-cards":"222...","extended-results":"223...","weekly-cards":"333...","premier-league":"444...","jupiler-pro-league":"555...","world-cup":"666...","bundesliga":"999...","la-liga":"aaa...","serie-a":"bbb...","ligue-1":"ccc...","tennis-picks":"777...","tennis-results":"888..."}`. Any missing key is skipped silently; several keys may point at the same channel ID. The `tennis-picks` / `tennis-picks-lower` / `tennis-results` keys carry ALL tennis delivery. |
| `TENNIS_RAPIDAPI_HOST` | *Optional (tennis system).* Overrides the tennis data API host. Defaults to `tennis-api-atp-wta-itf.p.rapidapi.com` ("Tennis API - ATP WTA ITF" by MatchStat). The RapidAPI account behind `RAPIDAPI_KEY` must be subscribed to this API. |
| `TENNIS_RANK_THRESHOLD` | *Optional (tennis system).* Rank tier cutoff, default `150`. No fixtures are excluded by rank — picks where BOTH players rank inside the top N go to the `tennis-picks` Discord channel; all others (either player outside, or unranked) go to `tennis-picks-lower`. The tier ('Top 150' / 'Lower Ranked') is also logged to the Sheet's 'Rank Tier' column. Per-tier pick counts are logged every run. |
| ~~`TENNIS_MODEL`~~ | **Removed 18 Dec 2026** — the code no longer reads it. Tennis is made by `claude-opus-5-5` only (`tennis_main.TENNIS_MODEL`), into 'Tennis Opus'; the Sonnet path is gone. It was never set on Railway (checked 18 Dec 2026), so every tennis pick since 17 Nov 2026 was already Opus. Do not set it, and do not bring the switch back. |

---

## 4. Railway Deployment

- **Platform:** Railway (railway.app)
- **GitHub repo:** https://github.com/niseron/football-bot
- **Auto-deploy:** Yes — every push to `main` triggers a redeploy
- **Process type:** `worker` (defined in Procfile — no HTTP port needed)
- **Entry point:** `python run_all.py`
- **Python version:** 3.12 (runtime.txt)
- **Font support:** DejaVu Sans Mono TTFs are bundled in `fonts/` and tried first by `card_generator._font()` — no system font package needed. (A `nixpacks.toml` installing `fonts-dejavu` was documented here before, but that file was never committed, and `_font()` only searched `C:\Windows\Fonts` paths — so every Railway render fell back to Pillow's ~11px bitmap font and cards collapsed, e.g. 1080×460 on 11 Jul 2026. Fixed 11 Jul 2026.)
- **Process:** Single process running six APScheduler jobs — four football, two tennis (the tennis jobs share the process but no data paths):
  - Daily picks (football) — cron, 12:00 Europe/Brussels
  - Weekly summary (football) — cron, Monday 09:05 Europe/Brussels
  - Live result checks (football) — interval, every 30 minutes
  - Closing odds check (football CLV) — interval, every 15 minutes
  - Daily tennis picks — cron, 12:30 Europe/Brussels (30 min after football's daily picks)
  - Tennis live result checks — interval, every 30 minutes
  - _(A tennis closing-odds job ran every 15 min until 6 Aug 2026; removed when The Odds API was switched off for tennis — see section 7.)_
  - Opus referee table nightly batch (shadow only) — cron, 23:15 UTC, ≤ 600 RapidAPI calls, never below 30% of the monthly quota; idle once the table is complete (added 14 Oct 2026)

**To deploy a change:**
1. Edit code locally
2. `git add . && git commit -m "message" && git push origin main`
3. Railway auto-redeploys within ~2 minutes

### Pre-calibration restore point (14 Oct 2026)

Recorded **before any calibration-driven change**, so the version that was live
before the calibration verdict can be put back exactly.

| | |
|---|---|
| **Git tag** | `pre-calibration-2026-10-14` (annotated, tag object `ac6b31e`, pushed to GitHub) |
| **Commit** | `029474bdc7abc2e49771326eb782d2c7cb166d60` ("Feed Opus last-10 stat averages; mark stats picks as estimated odds") |
| **Railway deployment** | `823f2d4b-6da3-4b04-b964-41aa6cd05124`: status SUCCESS, built 2026-10-04 03:08:29 UTC, branch `main`, image `sha256:13233e203f921eb501c6ea779011e8d00f35f9c532fb8aad9c06b4c7477343ac` |
| **Railway target** | project `exquisite-celebration` / environment `production` / service `FootballPickaAI` |

How the live commit was confirmed: `railway deployment list --json` showed the
active (SUCCESS) deployment's `commitHash` as `029474b`, and `railway status`
showed the same deployment ID. That commit was also the tip of both local `main`
and `origin/main`, so nothing pushed was waiting to deploy.

**Staking and Core values at this commit.** These are hard-coded constants and
no Railway variable overrides them, so the commit pins them:

| Setting | Constant | Value |
|---|---|---|
| Real bankroll | `excel_tracker.REAL_BANKROLL` | **3500.0** (€) |
| Kelly fraction | `KELLY_FRACTION` | **0.5** (half-Kelly) |
| Per-pick cap | `KELLY_MAX_FRACTION` | **0.05** (5% → €175) |
| Daily cap | `DAILY_STAKE_CAP_FRACTION` | **0.15** (15% per run → €525) |
| Shrinkage | `KELLY_SHRINK_K` | **50**, i.e. bucket weight n/(n+50) |
| Flat-fallback threshold | `KELLY_MIN_CLUB_SAMPLE` | 50 club Core picks |
| Core picks per run | `main.CORE_PICKS_PER_RUN` | **5** |
| Per-league ceiling | `main.MAX_PICKS_PER_LEAGUE` | 10 |

**Bankroll note, 14 Oct 2026.** The real total balance across all bookmakers is
**€4,600**. `REAL_BANKROLL` was **deliberately left at 3500** until the
calibration verdict is in. The €1,100 gap is a decision, not drift: do not
"correct" it as part of an unrelated change. If the calibration change raises
the constant, both caps scale with it (5% of €4,600 = €230 per pick, 15% =
€690 per run).

**To restore this version.** The *durable* path is git. The Railway rollback is
a fast stopgap, and any later push to `main` replaces it. Use both if speed
matters: roll back on Railway first, then do the git restore.

*A. Git (durable).* This puts the code back to the tag with a new commit on
`main`: no force-push, no history rewrite. It keeps `PROJECT_SUMMARY.md` and
`CLAUDE.md` so this record and later notes survive. Run from `football-bot/`:

```
git fetch origin --tags
git checkout main
git pull --ff-only
git restore --source=pre-calibration-2026-10-14 --staged --worktree -- . ':(exclude)PROJECT_SUMMARY.md' ':(exclude)CLAUDE.md'
git diff --cached --stat                     # review: only the post-tag code changes, reversed
python -m unittest discover -s tests -t . -v # must be green
git commit -m "Restore code to pre-calibration-2026-10-14 (029474b)"
git diff --stat pre-calibration-2026-10-14 HEAD -- . ':(exclude)PROJECT_SUMMARY.md' ':(exclude)CLAUDE.md'   # must print NOTHING
git push origin main                         # Railway auto-deploys the restored code (~2 min)
```

`git restore --source` with `--staged --worktree` runs in no-overlay mode. It
reverts modified files, re-adds files deleted since the tag, and removes tracked
files added since the tag. Untracked local files are left alone. This was
checked on 14 Oct 2026 in a throwaway worktree: a simulated change editing
`REAL_BANKROLL`, adding a file and deleting a test restored to an empty code
diff against the tag. Then add a dated note here saying the restore was done
and why.

*B. Railway (fast).* railway.com → project `exquisite-celebration` → service
`FootballPickaAI` → **Deployments** → find deployment `823f2d4b-6da3-…` (commit
`029474b`, 4 Oct 2026) → **⋮** → **Rollback** → confirm. Railway restores
that deployment's Docker image **and its custom variables**. Caveats:

- The Railway CLI (v5.26) has **no rollback-to-ID command**. `railway redeploy`
  only redeploys the *latest* deployment, and `railway down` only removes the
  latest one. Neither is a rollback.
- Deployments older than the plan's retention window lose the Rollback option.
  If it is missing, use path A.
- It does not touch git. The next push to `main` deploys whatever `main` holds,
  calibration changes included, so follow it with path A.

*Verify either path:*

```
railway deployment list --json   # newest SUCCESS entry: commitHash = the restore commit (A) or 029474b (B)
railway status                   # FootballPickaAI ● Online, deployment ID matches
railway logs --since 10m         # scheduler started; no tracebacks
```

Then confirm on the next 12:00 Brussels slate that the Core embeds' `Stake`
fields are sized on €3,500 (per-pick cap €175, run cap €525).

**What a restore does NOT undo:** rows already written to the Google Sheet under
calibration-era code, and any Railway variable changed by hand. Path B restores
variables and path A does not, so record any variable's old value here before
changing it.

---

## 5. Telegram — REMOVED (18 Aug 2026)

Telegram was the original delivery channel and is now entirely gone: no
`python-telegram-bot` dependency, no `TELEGRAM_*` environment variable, no
`telegram` import, no send anywhere in the repo. Discord is the only surface for
football and tennis alike (section 5b). Do not reintroduce it.

**Railway variables to delete:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`,
`TELEGRAM_IG_CHANNEL_ID`. Nothing reads them; leaving them set is harmless but
`TELEGRAM_BOT_TOKEN` is a live credential and should be revoked in @BotFather as
well, because it appeared in plaintext in the Railway deploy logs (see below).

**What moved, so nothing was lost.** Three things were Telegram-only and were
ported rather than dropped:

| Was Telegram-only | Now |
|---|---|
| Weekly summary TEXT (Monday 09:05) | `weekly-cards`, via `send_long_to_discord` |
| Monthly calibration report (first Monday) | `weekly-cards`, via `send_long_to_discord` |
| Kelly suggested stake (in the picks digest) | `Stake` field on each **Core** pick embed |
| `auto_results.py --results` per-pick + P&L lines (CLI only) | `results-cards` |

The MarkdownV2 builders in `weekly_summary.py` are unchanged; a
`_to_discord_markdown()` converter at the send boundary turns `*bold*` into
`**bold**` and strips MarkdownV2's backslash escapes, so the escaping rules stay
in one place.

**What was dropped deliberately:** the Telegram picks digest itself (the numbered
text list of the day's Core picks). The per-pick embeds already carry the same
picks in richer form, and its one unique element — the Kelly stake — moved into
the Core embed. The dedicated Instagram Telegram channel is also gone; the IG
card is still generated, saved to `/cards`, and posted to `picks-cards`.

**Credential leak, now closed.** `httpx` logs the full request URL at INFO, and
`python-telegram-bot` put its bot token in the URL PATH — so
`api.telegram.org/bot<TOKEN>/sendMessage` was written to the Railway logs in
plaintext (5 occurrences in the 15-18 Aug window). Removing Telegram removes the
leak; `httpx`/`httpcore` are additionally pinned to WARNING in `main.py` and
`tennis_main.py`. Audited at the same time: the Anthropic SDK is httpx-backed but
sends its key as a header, and RapidAPI / The Odds API use `requests`, which
never logs URLs — no other key leaks.

---

## 5b. Discord Delivery (added 9 Jul 2026)

Delivery via `discord_bot.py` — no changes to pick generation or calibration. Since 18 Aug 2026 this is **the** delivery layer for football and tennis alike, not a mirror: a failed send here is the delivery failing, not a duplicate going missing. Send-only: uses Discord's REST API directly through `requests` (no discord.py dependency, no gateway/event client).

`send_to_discord()` truncates message content at 2000 characters. Long reports (weekly summary, monthly calibration) must therefore go through **`send_long_to_discord()`**, which splits on line boundaries and paces the chunks.

**Channel mapping** (`DISCORD_CHANNELS_JSON` keys → what gets posted there):

| Key | Content | Sent from |
|---|---|---|
| `picks-cards` | Daily picks PNG card, **plus** the Instagram-variant card (`generate_picks_card_ig`) — both land in this same channel every run (since 11 Jul 2026, intentional). On a day with **no Core picks** neither card is posted and `_notify_no_core_picks()` posts a short note instead (22 Sep 2026), so the channel is never silent on a healthy run. Also carries the picks-failed alert | `main.py` (after the Telegram card send; IG card sent right after its optional `TELEGRAM_IG_CHANNEL_ID` send) |
| `results-cards` | **Core** football result notifications (text, with the `P&L: ±x.xx units` line) from the 30-min automatic trigger; plus the results PNG card when the manual football `--results` path runs. Core-only since 20 Sep 2026 — see `extended-results` | `run_all.py` `live_results_check` / `auto_results.py --live` / `auto_results.py --results` |
| `extended-results` | **Extended** football result notifications (text) from the same 30-min trigger, same dedup — verdict (WIN / LOSS / VOID / HALF …) and score ONLY, **no P&L, bankroll or unit figure**: an Extended pick carries no stake, so units would read as money bet. Routed by `auto_results.result_notification()` off the row's `Pick Tier` (added 20 Sep 2026) | `run_all.py` `live_results_check` / `auto_results.py --live` |
| `weekly-cards` | Weekly summary PNG card | `weekly_summary.py` |
| `premier-league` | Each Premier League pick as an embed | `main.py` |
| `jupiler-pro-league` | Each Jupiler Pro League pick as an embed | `main.py` |
| `world-cup` | Each World Cup 2026 pick as an embed | `main.py` |
| `bundesliga` | Each Bundesliga pick as an embed (league tracked since 19 Jul 2026; first fixtures ~28 Aug 2026) | `main.py` |
| `la-liga` | Each La Liga pick as an embed (league tracked since 19 Jul 2026; first fixtures ~15 Aug 2026) | `main.py` |
| `serie-a` | Each Serie A pick as an embed (league tracked since 19 Jul 2026; first fixtures ~22 Aug 2026) | `main.py` |
| `ligue-1` | Each Ligue 1 pick as an embed (league tracked since 19 Jul 2026; first fixtures ~21 Aug 2026) | `main.py` |
| `champions-league` | Each Champions League pick as an embed (tracked since 4 Aug 2026; live immediately — Q3 fixtures were already in the 48h window that day) | `main.py` |
| `conference-league` | Each Conference League pick as an embed (key added 12 Aug 2026; channel id `1537177968999268444` mapped and verified reachable 13 Aug 2026) | `main.py` |
| `europa-league` | Each Europa League pick as an embed (tracked since 13 Aug 2026; live immediately — 12 Q3 fixtures were already in the 48h window that day). Channel id `1537453739252908123`, verified reachable 13 Aug 2026 | `main.py` |
| `nations-league` | Each UEFA Nations League pick as an embed (tracked since 22 Sep 2026; live two days later — the 24-26 Sep matchday was the first the pipeline saw). **Always Extended**, so these embeds never carry a `Stake` field — see "Extended-only probation". Channel id `1552041023314731058`; Send permission verified 22 Sep 2026 with one test message, read back from the channel | `main.py` |
| `tennis-picks` | **TENNIS (Discord-only)** — FIRST the daily overview embed (19 Dec 2026: every published pick of both tiers, one line each — start time in Brussels, match, pick, odds, confidence — by start time; or the no-picks note on an empty day), then each TOP-TIER tennis pick as an embed (both players inside `TENNIS_RANK_THRESHOLD`) at 12:30 Brussels, plus the picks-failed alert. The overview replaced both the dated text header and the branded PNG card here (`generate_tennis_picks_card` kept in `card_generator.py`, no longer posted; posted 11 Jul - 18 Dec 2026) | `tennis_main.py` |
| `tennis-picks-lower` | **TENNIS (Discord-only)** — dated header (text) + each LOWER-TIER tennis pick as an embed (either player outside the threshold, or unranked). *New key 10 Jul 2026 — awaiting a Discord channel ID; until it is added to `DISCORD_CHANNELS_JSON`, lower-tier picks are skipped silently (still logged to Sheets).* | `tennis_main.py` |
| `tennis-results` | **TENNIS (Discord-only)** — each settled tennis pick's result text from the 30-min automatic checker | `run_all.py` `tennis_live_results_check` |
| `opus-shadow` | **Opus 5 shadow experiment only** (13 Aug 2026) — every Opus pick as a text embed, all leagues, both tiers, author line `OPUS 5 SHADOW · <league> · <tier> #<rank>` and a `SIM` stake tag. No cards. Results are **never** posted here — settlement writes to the sheet only. Channel id `1537471803440762992`, verified reachable 13 Aug 2026. Also the experiment's master gate: while this key is absent from `DISCORD_CHANNELS_JSON` the whole shadow is inert (no model call, no cost, no sheet or Odds API usage). | `opus_shadow.py` |
| `usage` | Daily API usage + cost report at 23:50 Brussels — Anthropic tokens/cost per job, The Odds API units against the 20,000/month tier (football-only spend since 6 Aug 2026), RapidAPI football + tennis quotas (added 4 Aug 2026) | `run_all.py` `usage_summary_job` → `usage_tracker.py` |

The league-name → key routing lives in `main.py`'s `DISCORD_LEAGUE_CHANNEL_KEYS`.

**Conference League got its own channel on 12 Aug 2026**, reversing the 30 Jul 2026
decision to leave it off `DISCORD_LEAGUE_CHANNEL_KEYS`. Reason: card-only routing
made it the one tracked competition whose picks had a *single* Discord surface, so
anything dropped from the card vanished from Discord entirely — while a Premier
League pick in the same situation still reached its league channel. That mattered
because Conference League qualifying has been carrying most of the book since
early Aug. Both UEFA competitions now route identically.

**Europa League joined them on 13 Aug 2026** — the last of the three UEFA club
competitions to be tracked. All three now route identically: parent-id resolution,
own Discord channel, own Odds API key entry. See "Europa League added" below for
why it was excluded until then.

Both channel ids are mapped as of 13 Aug 2026 (`conference-league`
`1537177968999268444`, `europa-league` `1537453739252908123`), each confirmed with
a read-only `GET /v10/channels/{id}` — same guild `1524850408852291754` and same
category as `champions-league`. Remember `DISCORD_CHANNELS_JSON` must be set on
**Railway** as well as locally; a key missing there makes `send_to_discord()` log
`Discord channel key '<key>' not mapped — skipping` and those picks reach Discord
via the card only. Nothing errors; the rest of the run is untouched. (Same pattern
as `tennis-picks-lower` above.)

**Pick embed format** (built by `discord_bot.py`'s `build_pick_embed()`, since 10 Jul 2026 — previously plain text): title = match name; stripe colour by confidence (High = green `#00c853`, Medium = blue `#2196f3`, Low = orange `#ff6f00`); a full-width **Pick** field with the selection; inline **Bet Type** / **Odds** / **Confidence** fields side by side (Odds shows a SINGLE figure — the real market price when one was matched, otherwise the estimate; see "Model-name-free output" below); the full reasoning as the description; a `🔥 VALUE` footer only when the pick beat the market by ≥5pp. Context renders as the small author line — the league for football, `Tour | Tournament | Surface` for tennis. Card/result sends (`picks-cards`, `results-cards`, `weekly-cards`, `tennis-results`) are unchanged plain text/images.

**Model-name-free output (4 Aug 2026).** No user-facing string names the model. Two rules:

1. **One odds figure, never two.** Every surface shows the real market price when
   one was matched, and falls back to the estimate when it wasn't — labelled just
   `Odds`. The old `Claude 1.85 · Mkt 1.93` / `Claude X | Market Y` comparison is
   gone from Discord embeds, both picks cards (Telegram + IG) and the Telegram
   message. The `🔥 VALUE` / `[VALUE]` flag survives unchanged — it is the useful
   half of the comparison and names nothing.
2. **This is display-only.** `Claude Prob %` and `Market Prob %` are still written
   to the sheet exactly as before, because `calibration.py` (Brier/edge) and the
   CLV job read them. Do not "tidy" those columns away.

Internal logs, docstrings, exception text and column headers may still say Claude.
The one trap: `_notify_picks_failed(reason)` / `_notify_tennis_picks_failed(reason)`
relay `reason` verbatim into a Discord alert, so reason strings passed to
them are user-facing — keep model names in the adjacent `log.error` instead.

**Fail-silent guarantee:** `send_to_discord(channel_key, message=None, image_path=None)` never raises. Missing `DISCORD_BOT_TOKEN`, missing/malformed `DISCORD_CHANNELS_JSON`, an unmapped key, a bad image path, or a Discord API error each log one line and return `False` — the Telegram flow can never be affected. Rate limits (HTTP 429) get one retry after Discord's `retry_after`.

**Bot setup (already done):** application + bot in the Discord Developer Portal, no privileged intents, invited with the `bot` OAuth2 scope and View Channels / Send Messages / Attach Files / Embed Links permissions.

**To test all configured channels** (sends a text + image to each):
```
python discord_bot.py --test
```
Verified 9 Jul 2026: all 6 channels received the test message and image.

---

## 6. Google Sheets Setup

- **Spreadsheet name:** Football Picks Tracker
- **Spreadsheet ID:** `1wY7_Y1QB2Cl-X3s5QqC3LGaCEjjwcGmhY-VPTxLa46U`
- **Service account:** `football-bot@football-bot-499516.iam.gserviceaccount.com`
- **GCP project:** `football-bot-499516`
- **APIs enabled:** Google Sheets API, Google Drive API

**Sheet tabs:**

| Tab | Columns |
|---|---|
| Picks | Date, Match, Bet Type, Pick, Odds, Confidence, Result, Profit/Loss, Running Total P&L, Bankroll (€), Claude Prob %, Market Prob %, League, Kickoff UTC, Closing Odds, Market Odds, **Pick Tier** (added 13 Aug 2026). **'Odds' is Claude's estimate; 'Market Odds' is the matched market price and is what settlement pays out at** (see 'Settlement pays the market price', 9 Aug 2026). **'Pick Tier' is `Core` (the 5 highest-conviction picks across all competitions that day) or `Extended` (every other pick; up to 10 per competition per day — it was `Core` = ranks 1-5 / `Extended` = ranks 6-10 of one 10-pick list until 15 Aug 2026); BLANK MEANS CORE and the 217 rows logged before 13 Aug 2026 are deliberately left blank — never backfill them** (see 'Ranked picks and the Core/Extended split'). Running Total P&L and Bankroll are Core-only and stay blank on Extended rows. |
| Summary | **Core-tier only** (13 Aug 2026) for every headline figure and for the first table of each pair — computed from Core rows, so Extended picks never move the headline win rate, P&L or bankroll. Since 20 Sep 2026 the Extended tier has its own **EXTENDED BET TYPE BREAKDOWN** and **EXTENDED LEAGUE BREAKDOWN**, each placed directly under its Core twin with the same columns and sort, built by the same tier-agnostic helpers (`_bet_type_breakdown_rows` / `_league_breakdown_rows`) on `_extended_rows` only; both Core tables gained a 'Core tier only' label line and both Extended tables carry a standing caveat and head their money column **'Total P&L (unstaked units)'**, because Extended carries no stake. The layout is pure (`_summary_data`) and pinned by `tests/test_summary.py`. A **Pick Tier Breakdown** table is appended at the bottom (wins / losses / win rate / total P&L / picks for Core vs Extended) — the one section that deliberately sees both tiers. Auto-calculated stats: win rate, total P&L, bankroll, ROI, best bet type, best confidence level, Bet Type Breakdown table, and (4 Aug 2026) a **League Breakdown** table — wins / losses / win rate / total P&L / picks per competition, sorted by P&L descending. Built from the Picks tab's League column; deliberately one section in this tab, never per-league tabs, so calibration data stays unified. Every tracked competition gets a row even at zero picks (most open their 2026-27 season mid-to-late August — zeros are expected, not a bug), leagues found in the sheet but not in `TRACKED_LEAGUES` are appended rather than dropped, and the 119 picks logged before the League column existed group under `(no league recorded)` so the section's P&L reconciles exactly with the headline total. Note `Picks` here counts every logged pick incl. pending/void, unlike Bet Type Breakdown's `Total Picks` (settled wins + losses only). Below it sits a **Bet Type × League Breakdown** (4 Aug 2026) — win rate, P&L and pick count for every league/bet-type cell, leagues ordered by P&L to match the section above. A cell shows a win rate only at `_MIN_CELL_SAMPLE` (10) or more **decided** picks and otherwise reads `insufficient data`; the gate is on the rate's own denominator (wins + losses), not on settled count, because 10 settled picks that are 8 VOIDs and 2 decided would otherwise print exactly the 2-sample rate the rule exists to hide. P&L and pick count always show — only the rate is unsafe at low n. Only leagues with ≥1 settled pick appear, so not-yet-started competitions add no rows here (they stay visible at zero in the League Breakdown). On 4 Aug 2026, 11 of 18 cells read `insufficient data` — slicing two ways splits an already-small sample hard, and that is the honest state, not a gap to fill. |
| Tennis Picks | **Tennis system only** — Date, Match, Bet Type, Pick, Odds, Confidence, Result, P&L, Claude Prob %, Market Prob %, Kickoff/Start Time, Closing Odds, Rank Tier ('Top 150' / 'Lower Ranked', for future per-tier calibration), Stake € (SIM), Running P&L (u), Bankroll € (SIM), Player IDs. Written exclusively by `tennis_excel_tracker.py`; no football code ever touches this tab and no tennis code ever touches Picks/Summary. |
| Tennis Opus | **Tennis system only, from 17 Nov 2026** — the Opus 5.5 tennis book: same columns as Tennis Picks (incl. 'Market Odds' and 'Settlement Note', appended 17 Nov 2026), its own SIM €100 bankroll. Summary in 'Tennis Opus Summary'. The ONLY tab new tennis picks go to (18 Dec 2026). 'Tennis Picks' is the Sonnet history (10 Jul - 16 Nov 2026): **read-only** — `log_tennis_pick` refuses it — and kept with all its data; its last pending rows settle there through the daily stranded pass, Sheet-only (never announced). |
| Tennis Summary | **Tennis system only** — mirror of football's Summary tab, rebuilt by `_refresh_tennis_summary()` whenever a tennis result settles (`finalize_tennis_workbook()`, called from auto-results and the manual override): overall record, win rate, units P&L, simulated bankroll + ROI, best bet type / confidence level, Bet Type Breakdown (win-rate-desc), plus a tennis-only Rank Tier Breakdown (Top 150 vs Lower Ranked; pre-10-Jul rows show as '(untracked)'). Header labels the staking as SIMULATED. |
| Opus Shadow Picks | **Opus 5 shadow experiment only** (13 Aug 2026) — mirrors the football Picks columns including `Pick Tier`, plus two SIMULATED staking columns appended at the end: `Stake EUR (SIM)` and `Bankroll EUR (SIM)` (€100 start, half-Kelly capped at 5%, same logic as the tennis tab). Written exclusively by `opus_tracker.py`; **no football code reads it and it reads no football tab**, which is what keeps Opus out of calibration/edge/CLV and the football Summary. Running Total P&L here is tier-BLIND (both tiers move it) — the shadow has no baseline to protect. `Closing Odds` stays empty: the shadow does no closing-odds polling, so it cannot eat football's CLV budget. Last column `Market Tag` (4 Oct 2026): `Extended market` on a pick from the shadow-only extra markets (Draw No Bet, Over/Under on lines other than 2.5, team totals, win to nil) — never Core; blank otherwise. Corners / cards / shots-on-target picks read `Extended market · Estimated odds`: Result only, blank Profit/Loss, out of the running total and SIM bankroll. |
| Opus Referee Cards | **Opus shadow only** (4 Oct 2026; 2025-26 domestic leagues added 14 Oct 2026) — one row per finished tracked match since 1 Jul 2026, plus the six domestic leagues' 2025-26 season: Match ID, Date, Competition, Home, Away, team ids, Referee, Country, Country Code, Cards Home/Away/Total (90 min, second yellow = 2), Note (why cards are blank). Written by `opus_referees.update_table()`; the durable cache behind the referee average. |
| Opus Referee Meta | **Opus shadow only** (4 Oct 2026) — `day` rows (past dates fully scanned; a date before 1 Jul 2026 means scanned for the six domestic leagues only) and `league` rows (feed leagueId → tracked competition, blank when not tracked). |
| Opus Stats Markets | **Opus shadow only** (4 Oct 2026) — hit rate per (stat, match/team, Over/Under, line) for the estimated-odds stats picks, rebuilt from the Opus tab by `opus_tracker.write_opus_stats_market_summary()` on every settlement. No P&L column by design. |
| Fable Picks | **HISTORICAL — discontinued experiment data, kept for reference.** Rows logged by the Fable 5 shadow experiment (12-18 Jul 2026) with the football Picks structure minus staking/bankroll columns (units P&L only). Nothing reads or writes this tab anymore — the Fable pipeline was removed on 19 Jul 2026 (see the discontinued-experiment note in section on the Fable 5 shadow pipeline). |

**Conditional formatting (applied via batchUpdate on every write):**

| Result | Cell colour |
|---|---|
| WIN | Green (`#00c853`) |
| HALF WIN | Amber (`#ffab00`) |
| HALF LOSS | Deep orange (`#ff6d00`) |
| LOSS | Red (`#d50000`) |
| Bankroll ≥ €100 | Light green row |
| Bankroll < €100 | Light red row |

---

## 7. Current Bot Features

### Core picks pipeline
- Up to **10** ranked value picks **per competition** per day (so 30+ on a busy slate across up to
  10 competitions), of which the **best 5 across the whole slate are Core** and every other pick is
  **Extended** — see "Per-league picks and global Core selection" below. Was up to 10 globally
  13-15 Aug 2026, and a flat top 5 before that.
- Picks use actual team names (never generic "Home Win" / "Away Win")
- Supported bet types: Match Winner, Both Teams to Score, Over/Under Goals, Asian Handicap, Double Chance. A bare `Draw` bet-type label is also settled (since 6 Sep 2026) — it is folded into Match Winner
  with pick `Draw`, so it follows that market's 90-minute and two-legged extra-time rules exactly.
  The prompt never offers `Draw` as a bet type (only as a Match Winner PICK), so the label is
  Claude's own; it first appeared on row 340 (Fiorentina vs Torino, 5 Sep 2026), matched no
  settlement branch, and stranded as PENDING until settled by hand. `Draw No Bet` is deliberately
  NOT matched — it is a different market with a refund leg.
- Knockout Match Winner picks carry an explicit time scope (since 12 Jul 2026): "(90 min)" =
  regulation only (3-way market, a 90-minute draw loses it), "(Full-Time incl. ET/Pens)" = team to
  advance (2-way market). WC fixtures on non-group-stage leagueIds are sent to Claude with
  `knockout: true`; `auto_results.py` settles each scope from the API's status.reason (FT/AET/Pen) —
  a match reaching extra time was by definition level at 90, and a shootout winner can't be read
  from the score, so full-time picks decided on penalties stay PENDING for manual settlement via
  `update_result.py`. Unscoped picks follow the bookmaker default: 90 minutes only — for EVERY bet
  type, not just Match Winner (since 12 Jul 2026). The API only returns the final (incl.-ET) score,
  so when a match goes past 90 each bet type derives what the guaranteed 90-minute draw implies:
  Asian Handicap settles on a goal difference of 0, Double Chance 'or draw' wins / '12' loses,
  Over/Under settles when the max possible regulation total (2 × the lower final score) is below
  the line, BTTS 'No' wins when either side finished scoreless; anything still ambiguous (e.g.
  Over 2.5 with a 3-2 AET score) stays PENDING for manual settlement via `update_result.py`.
- Estimated decimal odds from Claude's market knowledge
- Confidence rating per pick (High / Medium / Low)
- 2–3 sentence reasoning per pick citing form, head-to-head, and value
- Duplicate pick prevention (won't re-post same pick same day)
- Single daily job at 12:00 Brussels — evening picks job removed

### Parent-id leagueId resolution (Conference League 30 Jul 2026; Champions League 4 Aug 2026; Jupiler Pro League 8 Aug 2026; Europa League 13 Aug 2026; Nations League 22 Sep 2026)
The by-date fixtures feed returns no competition name — only a `leagueId`, and for
some competitions that id is **season-specific** (and for UEFA, stage-specific too).
It rotates when qualifying ends and the league phase begins, and again every season,
so pinning it makes the competition silently vanish from the picks. Champions League
is the clearest proof: its feed id was `904988` in the 2025-26 league phase and is
`937348` in 2026-27 qualifying. **This is why those competitions are not in
`LEAGUES`** — that dict is only for leagues the feed tags with a stable id.

Instead `partition_fixtures()` matches against the *stable* fotmob parent ids in
`PARENT_RESOLVED_IDS`:

| Competition | Qualification parent | Main parent |
|---|---|---|
| Jupiler Pro League | — | `40` |
| Champions League | `10611` | `42` |
| Europa League | `10613` | `73` |
| Conference League | `10615` | `10216` |
| Nations League | — | `9806` A, `9807` B, `9808` C, `9809` D |

- Fast path: any match whose `leagueId` is in `FEED_LEAGUE_IDS[competition]` (seeded
  with `937988` / `937348` / `937349` / `937351`, plus the Nations League's fourteen
  group ids `920741`-`920754`) is bucketed straight away — **zero extra API calls**.
- **The Nations League is the one competition whose feed id is not one id.** Every
  group carries its own, and each resolves to its *tier's* parent rather than to a
  single competition id: `920743` → `9806` (League A), `920745` → `9807` (B),
  `920749` → `9808` (C), `920754` → `9809` (D). All fourteen were resolved
  individually on 22 Sep 2026 — the range is contiguous but was not assumed to be,
  since `920748` and `920753` only appear on matchdays the others skip.
- Self-heal: only when some tracked competition yields nothing does
  `_discover_feed_ids()` run. It resolves unfamiliar `leagueId`s to their
  `parentLeagueId` via `football-get-match-detail` (one lookup per distinct id,
  capped at `MAX_PARENT_LOOKUPS_PER_RUN = 12`) and files each hit under the
  competition that owns that parent.
- **Candidate ranking is what makes that cap survivable, and fixture count alone is
  not enough.** A UEFA round is one of the bigger blocks on its matchday, so
  largest-first finds it; a domestic matchday is small. Measured on the live
  8 Aug 2026 slate: 138 unfamiliar ids, and the 3-match Belgian block ranked **#62**
  by size — far outside the cap. Ranking by size alone would have left the Jupiler
  fix cosmetic, self-healing in theory and never in practice.
  So blocks are ranked by **roster overlap first** (what fraction of the block's own
  team ids appear in a missing competition's known roster, from `ROSTER_PARENTS`
  via `football-get-all-matches-by-league` — one cached call per parent), then by
  fixture count. That moved the Belgian block from #62 to **#1**.
- **A national-team competition cannot be ranked that way at all**, which is why
  `NATION_ROSTERS` exists beside `ROSTER_PARENTS` and the ranking scores a block
  against both, keeping the better result. `_roster_team_ids()` reads
  `football-get-all-matches-by-league`, and that endpoint answers **0 matches** for
  all four Nations League parents (checked 22 Sep 2026) — so an id-based overlap
  would be `0.00` for every block and the ranking would silently fall back to
  fixture count. Which is fatal here: a group plays two matches on a matchday (one
  for a group of three), so its block is among the *smallest* on the feed. Measured
  on the live 3-4 Oct 2026 window — 114 unfamiliar ids, the nine Nations League
  blocks ranked **#90 to #112**. That is the Jupiler failure mode again and worse;
  Jupiler at least ranked #62. `NATION_ROSTERS` ranks by team **name** instead, and
  names are the sturdier key: a national team is never promoted or relegated out of
  existence and its feed name is fixed, so unlike a club roster it cannot go stale
  between seasons. Women's sides carry a `(W)` suffix and so never collide.
- One limit of the roster ranking, worth knowing before adding another competition
  like this: a competition leaves `missing` — and so leaves the roster ranking — as
  soon as **any** of its ids is known. A competition whose ids rotate as a *set*
  therefore wants all of them found in one sweep. For the Nations League that holds
  comfortably: at most nine of the fourteen groups play inside any 48-hour window,
  against a cap of twelve.
- Roster overlap only *ranks*; the `parentLeagueId` lookup still decides. That split
  matters: the roster is the parent's last completed season, so it misses promoted
  clubs — on 8 Aug 2026 parent `40` covered 13 of the 16 clubs in the 2026-27 Belgian
  slate (Kortrijk, Lommel, Beveren had just come up). Ranking absorbs a 13/16 roster
  without trouble; deciding membership on it would have dropped every fixture
  involving a promoted club. **Never promote roster overlap to a membership test.**
- **One shared sweep serves every competition, and it must.** `_parent_league_cache`
  records each id exactly once, so a second per-competition sweep would skip every
  id the first had already resolved — including its own, filed as cached misses.
  Anything added here goes in `PARENT_RESOLVED_IDS`, never in a parallel sweep.
- `_parent_league_cache` caches hits *and* misses for the process lifetime, so a
  rotated id costs one discovery sweep and never again. `main.py` runs as a
  long-lived scheduler, so the cache resets only on redeploy.

Verified 30 Jul 2026: 19 Conference League Q2 fixtures bucketed, Europa League
Qualification (`937349`, parent `10613`) correctly excluded *at that time*, wiped
seed rediscovered. (That exclusion was deliberate and is now reversed — Europa
League has been tracked since 13 Aug 2026; see "Europa League added" below. The
30 Jul run is what first identified `937349` → parent `10613`, and that mapping was
re-confirmed live on 13 Aug before seeding it.)
Re-verified 4 Aug 2026 for Champions League: `937348` resolved live to parent `10611`
("Champions League Qualification"), `904988` (17 Sep 2025) to parent `42`
("Champions League"); 2 Q3 fixtures bucketed on the fast path with no extra calls; a
wiped CL seed rediscovered `937348` and produced an identical fixture set with
Conference League unaffected.
Verified 8 Aug 2026 for Belgium: 3 Jupiler fixtures bucketed on the fast path
(Standard–Cercle, St.Truiden–Lommel, Westerlo–Union SG); with the seed and both
caches wiped, discovery rediscovered `937988` via parent `40` on the **first** lookup
and returned an identical fixture set, UEFA competitions unaffected.

### Europa League added (13 Aug 2026)
The last of the three UEFA club competitions to be tracked, completing the set.
Until this date Europa League fixtures were **invisible to the pipeline** — not
dropped late, never fetched: `_discover_feed_ids()` resolved the block to parent
`10613`, matched it against no entry in `PARENT_RESOLVED_IDS`, and rejected it
(`main.py` `_discover_feed_ids`, the `break` on a parent hit). Because rejection
happens before analysis, **no Europa League pick has ever existed** — the Sheet has
zero Europa rows all-time, so there was no backlog to recover when the competition
was switched on.

Five edits, mirroring exactly what Conference League needed:

| Where | Added |
|---|---|
| `PARENT_RESOLVED_IDS` | `"Europa League": {73, 10613}` |
| `FEED_LEAGUE_IDS` | `{937349}` (Europa League Qualification 2026-27) |
| `ODDS_API_SPORT_KEYS` | `soccer_uefa_europa_league` (qualifying is Claude-odds-only — see the odds caveat above) |
| `DISCORD_LEAGUE_CHANNEL_KEYS` | `"Europa League": "europa-league"` |
| `SYSTEM_PROMPT` | named in the competition list **and** in the two-legged-tie paragraph, which previously said "Champions League and Conference League" — that paragraph carries the this-leg-only betting rule, so leaving it out would have let Europa ties be priced as elimination games |

Verified 13 Aug 2026 immediately after the change: `partition_fixtures()` bucketed
**12 Europa League fixtures** (Rangers–Jagiellonia, Hearts–Benfica, Anderlecht–PAOK,
Beşiktaş–Hradec Kralove et al.) on the fast path with zero extra API calls, alongside
25 Conference League and 1 Jupiler — Conference League's count unchanged, confirming
the new bucket takes nothing from it. `937349` re-resolved live to parent `10613`
before seeding.

**Live on the day it shipped, mid-window.** Unlike Bundesliga/La Liga/Serie A/Ligue 1
(tracked 19 Jul, first fixtures weeks later), Europa League Q3 was already playing —
12 fixtures kicked off 17:00–19:00Z on 13 Aug, hours after the change. The 12:00 run
that day predated the wiring, so it produced 5 Conference League picks and no Europa
ones. Whether to backfill that gap with a supplementary run is the same call as
30 Jul (see `_post_conference_league_jul30.py`); the mechanics that make it safe are
in section 9.

### Nations League added (22 Sep 2026)

The first **national-team** competition tracked since the World Cup ended, and it
behaves differently enough from a club competition to be worth reading before the
next one is added. Live on the 24-26 Sep 2026 matchday, two days after the change.

| Where | Added |
|---|---|
| `PARENT_RESOLVED_IDS` | `"Nations League": {9806, 9807, 9808, 9809}` — one parent per tier; there is no competition id above them, so omitting one drops a whole tier |
| `FEED_LEAGUE_IDS` | all fourteen group ids, `920741`-`920754` (A1-A4, B1-B4, C1-C4, D1-D2) |
| `NATION_ROSTERS` / `UEFA_NATIONS` | **new** — name-based discovery ranking, see below |
| `ODDS_API_SPORT_KEYS` | `soccer_uefa_nations_league` — one key covers all four tiers, with no qualifying/main split |
| `DISCORD_LEAGUE_CHANNEL_KEYS` | `"Nations League": "nations-league"` (channel `1552041023314731058`) |
| `SYSTEM_PROMPT` / `LEAGUE_SYSTEM_PROMPT` | named in the competition list of both heads, plus a national-team paragraph in the shared body — see "the enrichment is empty" below |
| `_TEAM_ALIASES` | **new** — `czechia` → `czech republic`, the one measured name failure against The Odds API |

**Verified 22 Sep 2026 against the live feed.** `partition_fixtures()` bucketed
**26 fixtures** across 24-26 Sep (8 + 8 + 10) on the fast path with zero extra API
calls. Those three days carried **no other tracked competition at all** — an
international break stops club football, so on a Nations League matchday this is the
only thing the bot has to work with, and before 22 Sep those days produced nothing.

#### Its blocks are tiny, and that nearly hid it
A Nations League group plays two matches a matchday. Simulated against the live
3-4 Oct 2026 window under the old ranking: **114 unfamiliar leagueIds, and the nine
Nations League blocks ranked #90 to #112** against a 12-lookup cap — the Jupiler
failure mode over again, and worse (Jupiler ranked #62). `ROSTER_PARENTS` cannot
rescue it, because `football-get-all-matches-by-league` returns 0 matches for parents
`9806`-`9809`. With `NATION_ROSTERS` the same simulation, feed ids wiped, puts all
nine blocks at **ranks #1 to #9** of 76 (24-25 Sep) and of 136 (25-26 Sep), every one
inside the cap, at overlap `1.00`. `tests/test_leagues.py` pins that ordering and
carries the negative control: with `NATION_ROSTERS` emptied the same slate must fail
to find the block.

#### Form enrichment is EMPTY for national teams — by measurement, not by theory
A national side plays about ten matches a year, in short windows. `FORM_LOOKBACK_DAYS`
is 35. Running the real `_build_form_index()` over the real 24-26 Sep pool as of
23 Sep 2026:

| | Teams |
|---|---|
| Full 5-match history | **0** |
| Partial (1-4 matches) | **0** |
| Nothing at all | **52 of 52** |

Not thin — **empty**. The last competitive window before it was the World Cup, which
ended 19 Jul 2026, 65 days earlier. So every Nations League fixture reaches Claude with
no `home_form`, no `away_form` and no `home_recent`/`away_recent`. `h2h` is the one
field that usually survives, because national sides meet repeatedly over many years —
but those meetings can be seasons old with the squads entirely turned over.

This is a standing property of the competition, not a season-start edge case, and
widening the window does not fix it: 65 days would have to become ~120 to reach the
World Cup, which would pull in a tournament played under different conditions and cost
a proportional number of by-date calls. It is left as it is, and the prompt now
**says** it outright — that the absence is the international calendar rather than a
signal about the teams, that h2h may be old, and that it is a reason for *lower*
conviction and fewer picks, never higher. Without that, an empty enrichment block
reads as "no recent losses".

One cost note: `_build_form_index()` stops early only when *every* team in the pool has
5 matches, which on an international matchday can never happen — so the walk always
runs the full 35 days (~34 by-date calls). `_day_feed_cache` holds those for the process
lifetime, so it is a one-off per Railway deploy plus one new day per day, and the club
pool already rarely reached full coverage anyway.

#### Extended-only probation (22 Sep 2026)
Nations League picks are tagged **Extended and can never be promoted to Core**, via
`main.EXTENDED_ONLY_COMPETITIONS`. This is not a judgement on the individual bets —
each is still a bet the model judged worth placing, and it is logged, settled and
posted to `nations-league` exactly like any other Extended pick. What it does not do
is enter the staked book.

The reason is the measurement above: these picks are made on an empty form context,
so they are priced on squad quality and market knowledge alone. Folding that into a
Core series running unbroken since 30 Jun 2026 would move the measured calibration
curve without the model having changed, and the bankroll would be staking a profile
nothing has measured yet.

| Consequence | Mechanism |
|---|---|
| No Kelly stake, no `Stake` embed field | Already Core-gated — `daily_picks_job` sizes Core only |
| Out of calibration, edge and CLV | All three read through `excel_tracker._core_rows()`; `_settled_prob_rows()` serves calibration and edge, `clv_report()` filters the same way |
| Out of the running total, bankroll, Summary headline and the picks card | Same `_core_rows()` filter, plus the card is passed `core_picks` explicitly |
| **Still visible**, in its own right | The Summary tab's EXTENDED LEAGUE BREAKDOWN gives the competition its own settled row |

That last row is the point: the probation is reviewed on evidence, and being Extended
is what generates it. Revisit when that row carries a sample worth reading.

**Enforced in exactly one place** — `_select_core_picks()`, which filters candidates
*before* the Core selection call rather than demoting after it. Filtering before
matters: a demoted pick would have consumed a Core slot on the way out, silently
shrinking the day's book from five to four. Everything downstream keys off the
resulting tier, so there is no second league check anywhere and none should be added.

Two consequences worth knowing:

- **A Nations League matchday can produce ZERO Core picks**, because an international
  break stops club football and leaves this competition as the entire slate — as it
  did on 24-26 Sep 2026, where no other tracked competition had a single fixture. The
  run still logs, posts and settles; it just stakes nothing. `generate_picks_card([])`
  does not fail, it renders the header over empty space, which would read as "the bot
  found nothing today" on a day it found plenty — so **the picks card and the
  Instagram card are skipped entirely when there are no Core picks**, and
  `_notify_no_core_picks()` posts a short note in their place. Posting nothing was the
  first answer and it was the wrong one: an empty channel is indistinguishable from a
  failed run, which is the exact ambiguity that let three dead slates pass unnoticed in
  Aug 2026. The note is deliberately NOT shaped like `_notify_picks_failed` — no
  warning sign, no "Check logs" — because its whole job is to say the run worked, and
  it checks its own delivery for the same reason that alert does. It has three forms,
  and picks the true one:

  | Situation | What it says |
  |---|---|
  | Core empty, Extended picks exist | "No staked picks today" + how many, linked to the channel(s) they are in as clickable `<#id>` mentions, + "no stake, and outside the running total" |
  | No picks at all | "No picks today — today's fixtures were analysed and none met the bar. **Nothing failed.**" |
  | Picks made but all withheld as already tracked | "No new picks today — everything today's fixtures produced is already on the book from an earlier run" |

  The third exists because the 48-hour window offers a fixture on two consecutive days
  and the book carries one open bet per fixture, so "no picks" would be false there.
- **The Opus 5 shadow honours the same list** (`opus_shadow.analyse_with_opus`). It is
  the one production constant the shadow deliberately inherits, and the experiment is
  the reason: its whole value is Core-vs-Core, so if its Core could hold a competition
  production's cannot, then on an international break production would post 0 Core
  while the shadow posted 5 and the two series would stop measuring the same thing. It
  costs nothing to inherit — same single call, same 10-pick cap, same 5 Core; only
  which picks carry the Core tag changes. Rank and tier decouple there as a result,
  exactly as they did in production on 15 Aug 2026.

#### The Odds API does cover it
`soccer_uefa_nations_league` is **active** and listed all 45 fixtures of the Sep 24-29
matchdays on 22 Sep 2026 — no qualifying-key gap of the kind that leaves Conference
League and Europa League qualifying Claude-odds-only. Matching the live fotmob fixture
names against that event list resolved **25 of 26**:

- Three spelling divergences already bridge on their own: Turkiye/Turkey,
  Ireland/Republic of Ireland, Bosnia and Herzegovina/Bosnia & Herzegovina.
- **Czechia/Czech Republic did not** — 0.48 character ratio against a 0.72 floor, which
  no scoring bridges. Fixed with `_TEAM_ALIASES`, a whole-name exact substitution
  applied inside `_normalize_team()`. Keyed on the *entire* name, it rewrites one name
  to one other name and cannot widen what a partial name matches, so it cannot reopen
  the 23 Aug 2026 substring collapse (`tests/test_leagues.py` pins both).
- The last one, **Albania vs Belarus, is genuinely absent from the bookmakers' list** —
  a coverage gap, not a matching failure. That fixture falls back to Claude's estimated
  odds, as designed.

### Which pinned ids can go stale (audit, 8 Aug 2026)
Run this check before adding any league, and re-check if a league ever goes quiet:
resolve one of its live fixtures through `football-get-match-detail` and compare
`parentLeagueId` to the id you intend to pin. **Self-resolving → safe in `LEAGUES`;
anything else is season-scoped and belongs in `PARENT_RESOLVED_IDS`.**

| League | Pinned id | Resolves to | Verdict |
|---|---|---|---|
| Premier League | `47` | `47` | Stable parent — safe |
| Bundesliga | `54` | `54` | Stable parent — safe |
| La Liga | `87` | `87` | Stable parent — safe |
| Serie A | `55` | `55` | Stable parent — safe |
| Ligue 1 | `53` | `53` | Stable parent — safe |
| Jupiler Pro League | ~~`900433`~~ | `40` (feed `937988`) | **Season-scoped — moved out of `LEAGUES`** |

So this does **not** recur next August: all five remaining `LEAGUES` entries are
stable parent ids that the feed uses directly, and Belgium — the only season-scoped
one — is now on the self-healing path. The shape is a loose tell: season-scoped ids
are 6-digit (`900433`, `937988`, `937348`, and the Nations League's `920741`-`920754`),
while stable parents are shorter — though not always 2 digits (`10216` Conference
League, `9806`-`9809` Nations League). **Digit count is a hint; the self-resolution
check above is the actual test.** Run that, not the eyeball.

**Odds caveat (Conference League and Europa League):** The Odds API has no key for
either competition's *qualifying* rounds — only `soccer_uefa_europa_conference_league`
and `soccer_uefa_europa_league` for the main competitions, both inactive until the
league phase. Qualifying picks in both are therefore Claude-odds-only (no market
odds, no value flag).

Re-checked for Europa League on 13 Aug 2026: `soccer_uefa_europa_league` answers
`200` with an **empty** event list, and `soccer_uefa_europa_league_qualification`
does not exist at all (`404 UNKNOWN_SPORT`). Same provider gap as Conference
League, same non-fix: the plan tier is irrelevant.

**Measured 6 Aug 2026 — this is a provider gap, NOT a quota or mapping problem,
and upgrading the plan does not fix it.** Verified by sweeping the `/events`
listing of **all 67 soccer keys** in the catalogue (that endpoint is quota-free —
confirmed, it does not move `x-requests-used`) against the day's six
Europa/Conference qualifying fixtures:

- **Zero** of them appear under *any* sport key. The only hits for those clubs
  were their own domestic fixtures days later (Ajax → Eredivisie, Braga →
  Primeira Liga, Twente → Eredivisie, Lugano → Swiss Super League, Shelbourne
  and Bohemians → League of Ireland, Rapid Wien → Austrian Bundesliga).
- `soccer_uefa_europa_league` → **0 events**. `soccer_uefa_europa_conference_league`
  → **0 events**. Neither has a qualifying key anywhere in the catalogue.
- `soccer_uefa_champs_league_qualification` → **10 events** listed for 11 Aug.

So UEFA qualifying is not categorically excluded by the provider: **Champions
League qualifying is covered, Europa and Conference qualifying are not.** Any
card built solely from Europa/Conference qualifiers will show estimated odds on
every pick regardless of tier or quota. Do not re-diagnose this as a budget
issue. Re-test with the free `/events` sweep before assuming the gap has closed —
the league phase from September is the point at which the main-competition keys
go active.
**Champions League does not have this problem:** it maps to a *tuple* of keys,
`("soccer_uefa_champs_league", "soccer_uefa_champs_league_qualification")`, tried in
order with the first non-empty result winning. Measured 4 Aug 2026: an out-of-season
key answers HTTP 200 with `[]` and is **not billed** against the quota (only a key
returning fixtures costs the 6 units of 2 regions × 3 markets), so the fallback is
free and CL qualifying picks get real market odds today. `_fetch_odds_events()`
accepts a plain string or a tuple, so every other competition is unchanged.

### API usage & cost tracking (`usage_tracker.py`, added 4 Aug 2026)

All four paid sources were verified **programmatically readable** on 4 Aug 2026 — nothing here is
dashboard-only, estimated, or recalled:

| Source | Mechanism | Verified reading |
|---|---|---|
| Anthropic | `message.usage` on every response | `input_tokens`, `output_tokens`, cache read/write, `service_tier` |
| The Odds API | `x-requests-used` / `x-requests-remaining` headers | 3/20,000 used (6 Aug 2026 — **paid tier live** on a regenerated key; the original key never picked the upgrade up, see below) |
| RapidAPI football | `X-RateLimit-Requests-*` headers | 407/20,000, resets ~11.7d |
| RapidAPI tennis | same headers, **separate subscription** on the same key | 6,003/150,000, resets ~5.8d |

**Anthropic is the only one that must be recorded rather than read.** Its usage is per-response and
ephemeral, and there is no org-level usage/cost API — so `record_anthropic_usage()` appends a row to
the **`API Usage` Sheets tab** on every Claude call, in both `main.py` and `tennis_main.py`, *before*
the JSON parse can raise (the call is billed whether or not the parse succeeds). It never raises: a
dropped row costs a line of reporting accuracy, an exception would cost the day's picks.

**Storage is Sheets, not `picks.db`** — Railway's filesystem is ephemeral and SQLite would not
survive a redeploy.

**The monthly figure is labelled "since tracking started", not month-to-date.** Calls made before
4 Aug 2026 cannot be recovered from any API, so presenting a true MTD number would be fiction. The
report says so in the message itself.

**Odds API units ≠ requests.** One call bills `regions × markets` — measured, not assumed. The bot
sends **one** region since 6 Aug 2026: `eu` × `h2h,totals,spreads` = **3 units** (verified: one call
moved `x-requests-used` 432 → 435, exactly half the old `eu,uk` cost of 6). Dropping the `uk` region
loses 3 of 12 bookmakers per event — `betfair_ex_uk`, `betfair_sb_uk`, `boylesports`, `paddypower` —
and **keeps `betfair_ex_eu`**, so the sharpest price source survives and the averaged consensus in
`_parse_odds_event()` barely moves.

**Paid tier since 6 Aug 2026: 20,000 units/month ($30/mo)**, up from the 500 free tier. The original
key never picked the upgrade up (it kept reporting `used + remaining = 500`); the fix that worked was
**regenerating the key** in The Odds API dashboard, not waiting for propagation. The replacement key
(set in Railway and in local `.env` on 6 Aug 2026) reports the full 20,000 and bills normally.

**Tennis pick-time prices back on since 17 Nov 2026** (`tennis_main.TENNIS_ODDS_API_ENABLED = True`): one 3-unit request per active tennis sport key per picks run, capped at 12, skipped when `odds_budget_exhausted()` says the reserve is reached — so tennis yields first. The Odds API lists only tour-level tennis events (53 keys, ~1-4 active at once), so this costs ~90-360 units/month. Tennis closing-odds polling stays OFF under its own switch (`TENNIS_CLOSING_ODDS_ENABLED = False`) — it would cost ~2,000-4,000 units/month and 7 of its 15 Jul-Aug prices were in-play. The paragraph below describes 6 Aug - 17 Nov 2026.

**Football-only since 6 Aug 2026.** The tennis pipeline no longer calls The Odds API at all — no
picks-run enrichment, no closing-odds polling — so the entire allowance is football's. See section 7
for the tennis consequences. Single switch: `tennis_main.TENNIS_ODDS_API_ENABLED = False`.

A **hard stop** (`odds_budget_exhausted()`) halts *all* closing-odds polling below the reserve, so
the quota can never hit zero mid-month and take the picks-run odds enrichment down with it —
enrichment produces live value flags, so polling is what yields. The reserve is **derived from the
limit the API reports**, not hardcoded: `odds_api_reserve()` returns
`max(50, 0.10 × reported_limit)` → 2,000 units on the paid tier, 50 on the free one. That matters
operationally: a key that has not yet picked up a plan change still gets a sane stop instead of
either halting polling outright (hardcoded 2,000 against a 500 key) or failing to protect anything.
The daily summary prints an explicit ❗ when the reported tier is smaller than `ODDS_API_MONTHLY_LIMIT`.

The check uses `GET /v4/sports`, which is **free** (verified: it does not move `x-requests-used`),
and it **fails open** — an unreadable quota must not silently disable polling for a month. The daily
summary warns below 25% remaining.

**Budget at the current caps** (3 units/call), tennis contributing zero. Re-costed 13 Aug 2026 —
the previous figure understated enrichment because it predated two changes on that date:

| Source | Requests/day | Units/day |
|---|---|---|
| Football closing-odds polling (self-imposed cap) | 60 | 180 |
| Football picks enrichment | 0-10 | **0-30** |
| Opus 5 shadow enrichment (separate pick set) | 0-10 | **0-30** |
| **Worst case** | 80 | **240 ≈ 7,300/month, ~36% of the tier** |

**Enrichment is one billed `/odds` call per COMPETITION, not per pick** (15 Aug 2026). `/odds`
returns every event in a competition in one 3-unit request, so `enrich_picks_with_real_odds` fetches
once per competition and matches each pick client-side — the same shape `closing_odds.py` has always
had. Its cache used to be keyed `(home, away, league)`, i.e. per fixture, which bought the identical
league-wide response once per pick.

That re-key is why the table above still holds after the per-league cap took a busy run from 10 picks
to 30+: the picks-run cost now scales with the number of **competitions** with fixtures (10 at the
absolute most, and 4.3 on the measured average day), not with the pick count. Under the old
per-fixture key the same change would have taken enrichment to ~100 requests / ~300 units a day and
the worst case to ~510 units/day ≈ 15,500/month ≈ 78% of the tier. The Opus shadow row is unaffected —
it makes its own enrichment pass over its own (still ≤10) picks.

Live meter on 13 Aug 2026: **150 units used of 20,000** since the 6 Aug reset — actual burn sits far
under the worst case, because the 60-request polling cap is rarely reached. (Before tennis was
switched off on 6 Aug 2026 the same caps projected 351 units/day ≈ 10,900/month, ~54% — tennis
polling 40/day + tennis enrichment 12/day were the difference.)

> ⚠️ The 25% warning is a *fraction of the tier*, so it rescales automatically — but at 20,000 units
> that is 5,000 remaining, which a healthy month reaches around day 17. Expect it to fire routinely;
> it is now a calendar artefact rather than a signal. Replacing it with a burn-rate projection
> (warn when projected month-end usage exceeds the limit) is the real fix and is **not yet done**.

#### Odds API key outage, ~10-16 Nov 2026: silent fallback, then an alert (fixed 16 Nov 2026)

**What happened.** The subscription lapsed and the key returned `401 DEACTIVATED_KEY`. The last good
call was the 9 Nov 22:50 UTC quota read (858/20,000). The first failure was the 10 Nov 22:50 UTC read.
The bot made no Odds API call in between, so the exact moment is not known. Renewing did NOT
reactivate the old key: it issued a NEW one, set on Railway and in `.env` on 16 Nov 2026 (verified
200, `0 + 20,000`). Every pick in the window, 17 Nations League Extended picks (rows 812-828,
11-15 Nov), was logged with no `Market Odds` and no `Closing Odds`, and settles at the estimate. There
were **zero Core picks** in the window (international break), so calibration, edge, CLV, Kelly and the
Summary headline are untouched. The Nations League probation sample is where it lands: Sep 18/18 and
Oct 18/22 market-priced, Nov 0/17. The Opus shadow lost the same data on its 22 rows.

**Why nobody knew.** `_fetch_odds_events` caught every failure and logged it at DEBUG under an INFO
root logger, and the picks run's fallback to the estimate is silent by design. The embeds print one
`Odds` figure either way. The daily summary printed `_quota unavailable_`, the same line a network
blip produces. `alert_anthropic_failure` covered Anthropic only. The one line that did reach the logs
made things worse: `fetch_odds_quota` logged the `requests` HTTPError, whose message embeds the full
URL, so **34 plaintext copies of the key** went to Railway between 10 and 16 Nov. That key is dead and
replaced. The old CLAUDE.md claim that `requests` "never logs URLs" was wrong on the error path.

**The fix.** `usage_tracker.note_odds_api_failure(job, resp=|exc=)` handles every failed Odds API
call (`_fetch_odds_events` for jobs `football-picks` / `closing-odds` / `opus-shadow`, and
`fetch_odds_quota` as `odds-quota-check`):
- It logs at WARNING as **status + `error_code`, or the exception type** (`describe_odds_api_failure`),
  never `str(exc)` or `resp.url`. `urllib3` is pinned to WARNING beside httpx in `main.py` and
  `tennis_main.py`, and the inert tennis Odds API paths use the same safe description.
- It alerts `usage` **once per day** (the shared `_alerted_failures` guard; a still-broken key alerts
  again the next day) on an account-level `error_code`: `MISSING_KEY`, `INVALID_KEY`,
  `DEACTIVATED_KEY` ("ODDS API REJECTED THE KEY"), `OUT_OF_USAGE_CREDITS` ("OUT OF USAGE CREDITS"), or
  a 401 whose body cannot be read. A 429 `EXCEEDED_FREQ_LIMIT`, a 5xx, a timeout or an empty list
  self-heals and is logged only. The trigger is the body's `error_code` (error codes per The Odds API
  docs, checked 16 Nov 2026), not the HTTP status.
- The daily summary prints `🛑 KEY REJECTED — DEACTIVATED_KEY` (or `OUT OF USAGE CREDITS`) instead of
  `_quota unavailable_`. That line now means a network failure only, with the exception type beside it.
- It writes nothing to the **API Failures** tab, because `anthropic_status()` reads every row there as
  an Anthropic failure.

Cost: zero extra Odds API units (it reads responses the bot already gets), no Anthropic or Sheets
calls, at most one Discord post a day. With it in place, this outage would have alerted at 10 Nov
22:50 UTC. Pinned by `tests/test_odds_api_alerts.py` (16 cases, network-free by construction).

### Form & H2H enrichment (added 29 Jun 2026 — **dead on arrival, repaired 14 Aug 2026**)

Before calling Claude, `enrich_with_context()` adds per-fixture `home_form` /
`away_form` (W/D/L, oldest → newest), `home_recent` / `away_recent` (scorelines
with H/A venue), `h2h` (recent meetings with dates and scores) and `h2h_record`
(the all-time tally, labelled by team name). Data is injected into the JSON
payload so Claude can weigh recent form.

**It produced nothing at all for its first 46 days.** Both endpoints it called
answered `404 Endpoint does not exist` — `football-get-team-matches` has no
equivalent on this host under any name, and the H2H route is really
`football-get-head-to-head`. The failures were logged at `log.debug` while
`basicConfig` sets `INFO`, so nothing was ever emitted, and the summary line
printed a healthy-looking `home=N/A away=N/A h2h=0` at INFO. Confirmed by three
independent lines: the strings were introduced in `4077b69` and never edited;
every recorded run 5-14 Aug billed 37-100 input tokens per fixture where
enrichment costs ~505; and of 64 archived Discord pick embeds none cite form or
H2H while three (14, 15, 19 Jul) explicitly say the data was unavailable. So
**every football pick from 29 Jun to 14 Aug 2026 was made on team names alone** —
which is what the calibration/edge/CLV series over that period actually measures.

How the two feeds work now:

| | Source | Cost |
|---|---|---|
| Form | `football-get-matches-by-date` walked backwards from yesterday, capped at `FORM_LOOKBACK_DAYS = 35`, stopping early once every team has `FORM_MATCHES = 5` | 1 call per **date**, shared by every team in the pool — 35 on a cold start, **1/day** thereafter |
| H2H | `football-get-head-to-head?eventid=` per fixture | 1 call per fixture, cached by event id; the 48-hour window offers each fixture twice, so only its first appearance pays |

Projected RapidAPI football cost: **40-73 calls on a cold-start day** (35 + pool
size) and **3-20/day in steady state**. A cold start is a *deploy*, not a
calendar day — the caches live for the process lifetime and Railway redeploys on
every push to `main`. Worst case (a redeploy every day plus 38-fixture pools) is
~2,200/month, **11% of the 20,000 tier**; realistic steady state is under 3%.
Measured baseline before this change was ~47 calls/day.

- **The H2H payload sits under `response.lineup`, not `response.matches`** like
  every other endpoint here, and its rows carry their own shape: names under
  `home.name` (not `longName`) and the score as one `status.scoreStr` string.
  `_summarize_h2h_match` exists for exactly that reason — do not point
  `_summarize_match` at these rows. The list also contains future fixtures, so
  it is filtered on `status.finished` first.
- `lineup.summary` is `[home wins, draws, away wins]` **oriented on the queried
  fixture** — verified against Cercle Brugge vs St.Truiden, where `[14, 6, 7]`
  reproduced the home side's W14/D6/L7 across all 27 played meetings. It is
  emitted with team names spelled out so the orientation cannot be misread.
- `_day_feed_cache` is permanent (past results never change) and is deliberately
  **not** `auto_results._matches_cache`, which wraps the same endpoint behind a
  30-minute TTL because it settles in-progress fixtures. Same endpoint, opposite
  lifetime.
- A form string may hold fewer than 5 results, or none — near a season start a
  club genuinely has not played five matches. Measured on the 14 Aug pool: 35
  days gave 5 matches for 6 of 16 teams and 3+ for 11 of 16, and widening to 42
  recovered one more, so the limit is the calendar rather than the window.
  SYSTEM_PROMPT tells Claude to read the field as "up to 5" and to lower
  conviction rather than invent form it was not given.
- **Failures are logged at WARNING, never below**, a fixture that retrieved
  nothing logs `Context EMPTY` instead of a success line, and a run where
  nothing at all was retrieved logs at ERROR. This is the guard against a repeat:
  the original bug was invisible precisely because its only log statement was
  the one that made it look fine.
- The three `time.sleep(1)` calls per fixture were removed with the rewrite —
  they paced requests that were failing anyway, costing ~23s per run for no
  data. Verified safe: 10 back-to-back calls return 200 with no 429.

### Asian Handicap half results (added)
- Quarter-line handicaps (±0.25, ±0.75, ±1.25, ±1.75 …) are detected automatically
- Each quarter line is split into its two component half-lines and evaluated separately
- Combined result: WIN+VOID → HALF WIN, VOID+LOSS → HALF LOSS
- P&L: HALF WIN = `+0.50 × (odds − 1)` units; HALF LOSS = `−0.50` units
- HALF WIN / HALF LOSS flow through the entire stack: Sheets, formatting, Summary, notifications

### Extra-time settlement: single match vs two-legged tie (fixed 12 Aug 2026)

Unscoped picks settle on **90 minutes** (the bookmaker default; knockout picks may
override with a `(90 min)` / `(Full-Time incl. ET/Pens)` suffix since 12 Jul 2026).
The API returns only the final score, so when a match runs past 90 minutes the
regulation score is unknown and `evaluate_pick()` derives what it can. What is
derivable depends on **why** it went past 90:

| | Single match | Two-legged tie |
|---|---|---|
| Why ET happened | scores level at 90' | **aggregate** level at 90' |
| 90' goal difference | guaranteed `0` | **derived from the aggregate** (below) |
| Match Winner / AH / Double Chance | settled off the derived margin | settled off the derived margin |
| BTTS | `LOSS`/`WIN` if a side was scoreless over 120' (goals are monotonic), else `PENDING` | same |
| Over/Under | `PENDING` unless the largest reachable 90' total is under the line | same |

Detected via `status.aggregatedStr`, which is present only on two-legged ties and
is passed to `evaluate_pick(..., two_legged=True, aggregate=...)`.

#### The 90-minute margin is derivable — the 90-minute SCORE is not (1 Sep 2026)

**The API publishes no period scores anywhere.** Checked exhaustively 1 Sep 2026,
so nobody has to check again: `football-get-match-detail` returns 792 bytes of
metadata with **no score of any kind** (matchId, round, team colours,
`parentLeagueId`, kickoff, started/finished); `football-get-match-score` returns
only the **final** score; and `football-get-match-events`, `-statistics`,
`-stats`, `-timeline`, `-lineups`, `-shotmap`, `-momentum`, `-goals`, `-period`,
`-halftime`, `-summary`, `-info`, `-h2h`, `-player-stats`, `-odds`,
`-live-matches` and `-list-events` **all 404 — they do not exist on this host**.
`status.halfs` carries period START TIMESTAMPS, never period scores.

**Correction (3 Oct 2026):** those exact names 404, but stats and lineups DO exist
under other names: `football-get-match-event-all-stats` (alias
`football-get-match-all-stats`), `football-get-match-firstHalf-stats` and
`football-get-match-secondhalf-stats` return corners, yellow/red cards, fouls,
shots, shots on target and xG per team (verified on Ligue 1, Serie A, Jupiler and
the Nations League) — still no per-half goals, so the paragraph above stands for
SCORES. `football-get-hometeam-lineup` / `football-get-awayteam-lineup` return the
XI, subs and an `unavailable` list (injury / suspension / international duty); a
non-null `lastMatch` key marks the previous match's XI shown as a placeholder.
`football-get-list-player?teamid=` returns the squad with injury flags. None of
these is used by the bot yet.

The 90-minute **margin**, however, follows from arithmetic. Extra time in a
two-legged tie is triggered by the aggregate being level at the end of 90 minutes
of the second leg, and each side's first-leg goals are `aggregate − this leg's
goals`, so:

```
h90 − a90 = (agg_away − final_away) − (agg_home − final_home)
```

That settles every market paying on the margin — Match Winner, Double Chance and
Asian Handicap — even though the score itself stays unknown. LASK 5-1 Celtic
(agg 5-4) yields **+3**: LASK led by exactly three at 90', whether the night was
3-0 or 4-1. Validated against **all 15** finished two-legged AET/shootout ties in
the 19-27 Aug feeds, UEFA and CONMEBOL alike.

Over/Under and BTTS stay `PENDING` when ambiguous: the margin does not pin the
TOTAL. The Over/Under bound is now computed from the margin
(`2 × min(final_away, final_home − reg_gd) + reg_gd`), which reduces to the old
`2 × min(home, away)` for a single match and is strictly tighter than the final
total for a two-legged one — so it settles `Under` in more cases without ever
guessing.

`_regulation_goal_difference()` returns `None` — leaving the pick `PENDING` —
when the aggregate is missing, unparseable, **below this leg's score for either
side** (bad data, or an aggregate published the other way round), or implies a
margin unreachable inside the final score. A margin that cannot be trusted is
never settled.

#### A shootout with no extra time settles exactly (1 Sep 2026)

`extra_time` now means **extra time was actually played**, read from
`status.halfs.firstExtraHalfStarted`, not "the tie needed separating". A shootout
straight after 90 minutes — the CONMEBOL format, and many domestic cups — leaves
the published score EQUAL to the 90-minute score, so *every* market settles
exactly. Treating "went to penalties" as "went past 90" sent all of those to
manual settlement for nothing. When the `halfs` block is missing entirely on a
shootout the code assumes extra time was played, which costs a manual settlement
rather than risking a bet settled off the wrong score.

Before this fix a two-legged tie was settled as though regulation had ended level.
A team can lead 1-0 on the night and still play extra time because the aggregate is
level, so a correct Match Winner pick could be booked as LOSS. The Over/Under case
was worse: the `2 × min` bound is *tighter* than the final total and is only valid
under the draw inference, so a 3-0 AET tie would have settled `Under 2.5` as WIN
even though all three goals may have come inside 90 minutes.

**Audit of the full history (12 Aug 2026):** all 207 settled picks were matched to
their API fixture (no gaps); 27 ran past 90 minutes. 24 were single matches (inference valid, unaffected). **3 were two-legged
— r170, r202, r203 — and none was mis-settled**: r170 (Gent vs LNZ Cherkasy, Over
2.5, pens 0-0) still settles LOSS under the corrected bound; r202 was settled by
hand on 12 Aug after external verification; r203 (CSKA 1948 vs Panathinaikos, MW
Panathinaikos Win, AET 1-2, agg 2-3) is correct as LOSS because leg 1 finished
**1-1** — a level first leg forces the second leg to be level at 90' too, which
collapses the two-legged case back to the single-match one.

*Update 1 Sep 2026:* the margin derivation reproduces that hand-analysis
automatically — `(3−2) − (2−1) = 0`, level at 90', so `Panathinaikos Win` settles
LOSS — and r203 was settled by the normal path on 1 Sep after sitting PENDING
since 10 Aug. The 12 Aug trade ("return PENDING rather than guess") is no longer
a trade for these markets: the margin is not a guess.

⚠️ The same audit found three **single-match** rows that *are* mis-settled, from
before the 12 Jul 2026 ET rules existed — see Known Limitations.

#### Two-legged audit of every settled pick (13 Aug 2026)

Run to confirm the 12 Aug fix landed and to find rows settled *before* it by the invalid inference.
Method: for every settled pick in a UEFA competition (the only ones that can be two-legged), re-fetch
the fixture from the API, read `status.aggregatedStr` and `status.reason`, and re-run the **current**
`evaluate_pick` against the stored Result.

- 207 settled picks total; **31** in UEFA competitions.
- **15** carried an aggregate score — but 12 of those finished in normal time (`FT`), so the extra-time
  inference never applied and they settled on the plain final score. Correct either way.
- **3** actually went past 90 minutes in a two-legged tie. Those are the only rows the bug could reach:

| Row | Date | Fixture | Pick | Leg / agg | Stored | Current logic | Verdict |
|---|---|---|---|---|---|---|---|
| 170 | 30 Jul | Gent vs LNZ Cherkasy | Over 2.5 Goals | 0-0 / 0-0, pens | LOSS | LOSS | **OK** — the monotonic bound settles it: the 120' total was 0, so the 90' total cannot have reached 2.5 |
| 202 | 10 Aug | Bodø/Glimt vs Union St.Gilloise | BTTS Yes | 3-2 / 6-5, AET | WIN (+0.75u) | PENDING | **Review** — see below |
| 203 | 10 Aug | CSKA 1948 vs Panathinaikos | Match Winner: Panathinaikos Win | 1-2 / 2-3, AET | LOSS (−1.00u) | PENDING | **Mis-settled** |

**Row 203 is a genuine mis-settlement.** It was auto-settled before the 12 Aug fix, when
`evaluate_pick` still inferred a regulation draw from extra time. That inference made the away pick a
LOSS mechanically. In reality the aggregate was level at 90' of the second leg (that is *why* extra
time happened) and the 1-2 leg score includes ET goals, so the 90-minute result — which is what an
unscoped pick settles on — is genuinely underivable. It should read PENDING and be settled by hand.

**Row 202 needs your confirmation rather than a verdict from me.** The current evaluator returns
PENDING (both sides scored across 120', but whether both scored inside 90' cannot be derived). It
currently reads WIN. This is the *same pick* the PENDING-alerting change of 12 Aug was written for —
`auto_results.py`'s comment names "the 10 Aug Bodø/Glimt BTTS pick" as the row that sat unsettled and
stranded. That strongly suggests the WIN was entered **manually** by someone who checked the real
90-minute score, in which case it is correct and should stay. I cannot distinguish a manual settlement
from an automatic one by reading the sheet, so it is flagged, not changed.

**Row 203 was reverted to PENDING on 13 Aug 2026; row 202 was deliberately left alone.** Reverting a
settlement that is probably correct would itself be a regression, and the manual-settlement inference
for row 202 is strong enough to leave standing.

Only the Result and Profit/Loss cells were cleared — odds, probability, league, kickoff and tier all
remain, so it is an ordinary unsettled pick again. Effect on the Core book:

| | Before | After |
|---|---|---|
| Core settled | 178 | **177** |
| Core W / L | 117 / 61 | **117 / 60** |
| Core win rate | 65.7% | **66.1%** |
| **Core settled P&L** | **+26.15u** | **+27.15u** |
| calibration sample | 81 | **80** |

⚠️ **Row 203 needs settling by hand and nothing will chase it.** The live 30-minute job calls
`run_auto_results(2)` — a **2-day** lookback — and the row is dated 10 Aug, so it already sits outside
that window and will not be re-checked. Even inside it, `evaluate_pick` correctly returns PENDING for
this fixture, so it would raise an alert rather than settle. Settle it with the real 90-minute result:

```
python update_result.py "CSKA 1948 vs Panathinaikos" "Panathinaikos Win" WIN|LOSS
```

Everything settled from **12 Aug onward** goes through the fixed evaluator, so the 20 Aug Europa and
Conference return legs — the first large block of two-legged second legs since the fix — settle
correctly: an aggregate-triggered extra time returns PENDING and raises a PENDING alert rather than
booking a false LOSS.

### Fixture name matching: transliteration and reversed sides (fixed 1 Sep 2026)

Three rows never settled and stranded past the 7-day lookback because
`_find_api_match` could not resolve them. The pick's match string is echoed back
through Claude, which silently rewrites names:

| Row | Sheet says | API says | Cause |
|---|---|---|---|
| 246 | `Egnatia vs Lillestrom` | `Egnatia vs Lillestrøm` | `ø` transliterated |
| 251 | `Nordsjaelland vs St. Gallen` | `Nordsjælland vs St. Gallen` | `æ` transliterated |
| 243 | `Bodø/Glimt vs NEC Nijmegen` | `NEC Nijmegen vs Bodø/Glimt` | home/away reversed |

`ø` and `æ` do **not** decompose under NFKD — Unicode treats them as distinct
letters, not accented forms — so stripping combining marks is not enough.
`_normalise_team()` transliterates them explicitly (plus `å ð þ đ ł ß œ ı`) before
the NFKD pass. Deliberately limited to case, diacritics and whitespace:
punctuation is left alone, because looser matching starts hitting genuinely
different clubs and a wrong fixture settles a real bet off someone else's result.

Reversed sides are tried **only after** the correct orientation has been
exhausted across every candidate date. In a two-legged tie both orientations
exist as real fixtures on different dates, so a greedy reversed match could
settle a pick against the wrong leg. Settlement then uses the API's own
home/away — scores, names and handicap sides all come from the matched fixture —
so a reversed match still settles correctly.

All three rows settled on 1 Sep 2026: r243 WIN (+0.70), r246 LOSS, r251 LOSS.

**The verdict and the duplicate guards fold names the same way (fixed 17 Nov 2026).**
The fixture search folded diacritics, but two later steps compared raw strings:

- `_match_winner_sides` lower-cased the pick and the API names only, so
  `'besiktas win'` never contained `'beşiktaş'`. Match Winner, Double Chance,
  Asian Handicap and Draw No Bet returned PENDING for any pick naming a side the
  model had transliterated. Row 579 (`Hoffenheim vs Besiktas`, 15 Oct 2026) was
  alerted that night and again after 24h, nobody settled it, and it aged out of
  the 2-day live lookback.
- The duplicate guards (`excel_tracker._duplicate_skip_reason`, the Opus tab's
  guard in `opus_tracker`) keyed on the raw match string, so rows 559 (`Lech
  Poznań vs Bayer Leverkusen`, Core, 14 Oct) and 578 (`Lech Poznan vs Bayer
  Leverkusen`, Extended, 15 Oct) — one fixture, one bet — were both published
  and both booked.

The normaliser moved to `feed_names.normalise_team` (`auto_results._normalise_team`
is the same function), so the Sheets layer can share it without a circular
import. `_match_winner_sides` folds the pick and both names through it, and both
duplicate guards compare fixtures with `feed_names.same_fixture`. Pinned by
`tests/test_settlement.py` (`AccentFoldingSidesAndDuplicates`), whose verdict and
guard tests fail on the previous code. The fix is forward-only: it does not by
itself settle row 579 (outside every lookback) or re-tag row 578.

Row 578 was tagged `Pick Tier = Duplicate` (duplicate of row 559) on 17 Nov 2026 by
`_rows_578_579_nov17.py --tag-578`. It stays on the sheet as the audit trail and,
like every Duplicate row, drops out of the Extended metrics.

Row 579 was settled on 17 Nov 2026 by `_rows_578_579_nov17.py --settle-579`: the feed
(fixture 6112353, Full-Time, not cancelled or awarded, no extra time) confirms
Hoffenheim 2-3 Beşiktaş, so `Besiktas Win` is a WIN, paid at the row's 3.43 market price:
+2.43 units. It is an Extended row, so those units are unstaked and outside the running total.

### Fixture name matching: other squads of the same club (fixed 8 Sep 2026)

Row 357 (8 Sep 2026, FC Porto vs Manchester City, Match Winner / Manchester City
Win, Core) alerted at 13:28 UTC as `no settlement rule matched bet type 'Match
Winner'` with a score of 3-1 — before the senior game had kicked off. The feed's
8 Sep bucket held that afternoon's UEFA Youth League game, `FC Porto U19 vs
Manchester City U19` (leagueId 1000001457, 3-1 at 13:00 UTC), while the senior
fixture (leagueId 943230, 19:00 UTC) sat in the 9 Sep bucket. `_find_api_match`
was plain substring containment searched bucket by bucket, so `fc porto` inside
`fc porto u19` won on the first bucket and the senior fixture was never looked at.
`evaluate_pick` then did the right thing — the pick named a side the youth fixture
did not have, so it refused to settle — but fell through to the generic reason,
which pointed at the Match Winner rule instead of the fixture. Rows 358 (Real
Madrid vs Inter) and 359 (Borussia Dortmund vs Villarreal) were matched to their
U19 games too and would have alerted the same way about two hours later; rows
354-356 escaped only because their senior fixture happened to be listed first.
Every row settled since the 6 Sep Draw fix (334-353) was re-checked against the
feed: all matched the senior fixture and every stored result agrees with a fresh
evaluation. Not caused by the Draw normalisation, which cannot match the label
`match winner`.

The danger was wider than one alert: a Match Winner pick refuses a fixture whose
names it does not recognise, but an Over/Under, BTTS or handicap pick has no such
guard and would have paid out on the youth score in silence.

Fix in `auto_results.py`:

- `_side_score()` scores each side — 3 for an identical normalised name, 1 for
  containment, **0 when the words left over after removing the shorter name mark
  another squad** (`_SQUAD_QUALIFIER`: `U19` / `U-19` / `Under 21`, `II`, `B`,
  `W`, `Women`, `Ladies`, `Reserves`, `Castilla`, `Jong`, …). The check runs only on
  the remainder, so a club whose real name carries such a word is unaffected.
- `_find_api_match()` returns the best-scoring candidate, so an exact fixture beats
  a containment hit wherever it sits in the list; two *different* fixtures tied at
  the top are ambiguous and refused with a warning (a wrong fixture settles a real
  bet off someone else's result).
- `run_auto_results` searches both date buckets as one pool (correct orientation
  first, then reversed — the two-legged rule is unchanged) instead of returning
  the first bucket's hit before looking at the next.
- A Match Winner pick that names neither side (or both sides) of the matched
  fixture returns PENDING with a reason that names that fixture, and the alert now
  carries a `Fixture:` line with the API's names so the mismatch is visible at a
  glance.

Verified 8 Sep 2026 against the live feed: rows 354-359 all resolve to their
senior Champions League fixture through the new matcher. Pinned by
`tests/test_settlement.py` (29 cases, including the loop end to end on row 357).

### Feed dropped `longName`: a lost slate and 21 hours of dead settlement (fixed 4 Nov 2026)

**What changed upstream.** Between **13:06 and 13:45 UTC on 3 Nov 2026** the
RapidAPI by-date feed (`football-get-matches-by-date`) stopped sending
`home.longName` / `away.longName` on **every** match, past and future dates
alike (0 of 559 matches on 2-5 Nov carried it). The full name moved to `name`,
and an optional `shortName` appeared on ~10% of sides:

```
before: "home": {"id": 8315, "name": …, "longName": "Athletic Club", "score": 2}
after:  "home": {"id": 8315, "name": "Athletic Club", "score": 2}
        "home": {"id": 130394, "name": "Seattle Sounders FC", "shortName": "Seattle Sounders", …}
```

Verified 4 Nov against the `Opus Referee Cards` tab, which stored the old
`longName` per match id: **118 of 118** sides (29-31 Dec 2025, 31 Oct-2 Nov 2026)
carry the identical string under the new `name`. So `UEFA_NATIONS`,
`WC_2026_PARTICIPANTS`, `_TEAM_ALIASES` and every match string already in the
Picks tab keep lining up — nothing needed re-keying.

**What it broke.** Seven direct `["longName"]` reads:

- `auto_results._find_api_match` — every settlement poll (football AND the Opus
  shadow) died on `KeyError: 'longName'` from the 13:45 UTC poll on 3 Nov. The
  last 13:06 poll still fetched the old shape; 13:15/13:36 ran off the 30-minute
  match cache, which is why the first error is 13:45 and not earlier.
- `main.build_fixture_summary` — the **4 Nov 12:00 CET picks run** (fired on
  time at 11:00 UTC, winter time correct) died 24 s in, inside
  `partition_fixtures`, before any Claude call: **no Core, no Extended, no Opus
  shadow, no card**. The exception escaped to APScheduler, which only logged it.
- Two **silent** ones that would have survived a fix of the crash alone:
  `_summarize_match`'s bare `except` would have returned `{}` for every form
  row, and `_discover_feed_ids`' `.get("longName")` would have scored every
  national-team block 0.00, sinking the Nations League below the lookup cap.
- `opus_referees` would have written blank Home/Away on its next current-season
  rows and lost its UEFA-nations block test (no rows were written blank — the
  table's newest day is 2 Nov).

**Why nobody was told.** `usage` alerted only on an exhausted Anthropic balance,
a Sheet write gap or a data-integrity breach; `picks-cards`' picks-failed alert
fired only when every competition's Claude call failed. A crash *before* analysis
and a crashing results poller matched none of them — the only trace was ERROR
lines in the Railway log. Tennis was unaffected (separate API).

**The fix.** `feed_names.py` is now the one place names are read:
`longName → name → shortName`; a side with none makes that ONE match unusable —
`partition_fixtures` and `_find_api_match` skip it and log it once per match id,
and a feed where *every* match is nameless logs at ERROR rather than reading as
an empty fixture day. `usage_tracker.alert_job_failure(job, exc)` (deduped per
day per job) now fires when the picks job crashes or cannot fetch fixtures, and
when `live_results_check` fails; a picks-job crash before delivery also sends the
scrubbed picks-failed alert to `picks-cards`. Since 5 Nov 2026 the same alert
also covers the Opus shadow picks step (`opus-shadow-picks`), the Opus results
check (`opus-shadow-results` — the job that hit the missing field FIRST, at 13:45
UTC on 3 Nov, and said so only in a WARNING) and the tennis results check
(`tennis-results`); all three stay non-fatal. Pinned by `tests/test_feed_names.py`
(18 cases on the verbatim new shape; five of them fail on the pre-fix code, three
with the production `KeyError`).

**What was lost.** Nothing was mis-settled and no logged pick is lost — the
stuck rows (742, 744, 745, 746 Core; all 3 Nov Champions League) are inside the
lookback window and settle on the first poll after the deploy. **The 4 Nov slate
itself was never generated** and is not recoverable as a 12:00 slate.

### Feed status became a string and league ids moved (30 Nov 2026)

**What changed.** By 01:06 UTC on 30 Nov 2026, `football-get-matches-by-date`
replaced the `status` object on every match, past and future dates alike, with a
bare string plus `statusId`:

```
before: "status": {"utcTime": "...Z", "finished": true, "started": true, "cancelled": false,
                   "scoreStr": "2 - 1", "reason": {"short": "FT"}, "halfs": {...}, "aggregatedStr": ...}
after:  "status": "Ended", "statusId": 4, "time": "2026-11-30T00:00:00+05:00", "timeTS": 1795978800000
```

Vocabulary over 8 dates (418 matches): statusId 2 `Scheduled` (score -1); 3 `1st Half`
/ `Halftime` / `2nd Half`; 4 `Ended` / `After ET` / `After Penalties` **and
`Postponed`** (with a 0-0). The aggregate, period data and finish reason are gone
from every endpoint: `match-score` answers "failed", and `match-detail` reports
finished=true for matches that have not kicked off. H2H rows changed too:
`scoreStr` is a list `[2, 0]` and the top-level `finished` is false on every row.

**The same night the leagueId namespace changed.** Verified by `match-detail`
`leagueName`: Premier League 7, LaLiga 11, Serie A 17, Bundesliga 25, Ligue 1 35,
UEFA Champions League 572, UEFA Europa League 573. The old UCL parent 42 is now
'Israel, Premier League' and the old UEL parent 73 is 'Portugal, Liga Portugal'.
The by-date response is also capped at ~52 matches a date (paging params ignored).

**What it broke.** Every football settlement poll failed on `AttributeError: 'str'
object has no attribute 'get'` (`auto_results.py`, `api_match["status"].get`). The
12:00 CET picks run died in `main._is_upcoming` (`main.py:403`) after the fetch and
before any analysis: no Core, no Extended, no Opus shadow. The job-failure alerts
fired in `usage` (01:06 and 11:00 UTC) and the scrubbed picks-failed alert in
`picks-cards` (11:00:07 UTC). Tennis uses another feed and ran normally (Opus, 5
picks). The Opus results check had no pending rows, so it never hit the crash.

**The fix (3608c8c, then the league remap).** `feed_status.match_status()` returns
the legacy dict for either shape (`utcTime` from `timeTS`, reason/halfs from the
string), and every reader goes through it: `_is_upcoming`, `build_fixture_summary`,
the form index, settlement, `opus_stats`, `opus_referees`. An unreadable status skips
that one match and logs it. Only explicit finished strings are finished, so a
`Postponed` 0-0 never settles. `aggregate_known=False` stops the single-match "ET
means a 90' margin of 0" rule, because without an aggregate a second leg looks like a
single match. ET/penalty margin markets therefore stay PENDING with a reason that
says so. `LEAGUES` and the UCL/UEL entries moved to the new ids. Discovery now
refuses a parent-id match unless `match-detail`'s `leagueName` names the
competition (`COMPETITION_NAME_MARKERS`). The Conference League, Jupiler and
Nations League ids in the new namespace are still unknown, so those competitions
are dark until verified. Pinned by `tests/test_feed_status.py`.

**Recovery.** Nothing from 12:00 had been logged or posted (checked in the Sheet and
in every football Discord channel). The first dry run of the recovery, on the
status fix alone, bucketed Israeli and Portuguese league matches as Champions/Europa
League, and that is what exposed the namespace change. Nothing was published from
it. After the remap, `_recovery_picks_nov30.py` ran the unmodified `daily_picks_job`
at 17:54 UTC on fixtures kicking off after 18:24 UTC. Only two tracked fixtures
remained that night, matching the Odds API's own event list exactly: Cagliari vs AC
Milan (19:45 UTC) and Espanyol vs Getafe (20:00 UTC). Production delivered 2 Core at
17:56 UTC. A third pick (BTTS, same Cagliari fixture) was withheld by the
one-open-bet guard. Skipped as already started: Lecce vs Atalanta (17:30 UTC). The
29 Nov evening games were finished. Only one row was pending through the outage,
row 921 (Lecce vs Atalanta, AH Atalanta -1.5), and its match was not over until the
evening anyway.

**Follow-up, 1 Dec 2026: the dark competitions, the cap, the Opus endpoints.**
- *New ids, each verified by `leagueName` and against ESPN's per-league schedules:*
  UEFA Conference League **7685** (26 Nov 18 of 18, 10 Dec 18 of 18), UEFA Nations
  League **7016**, one id for every tier and group (12-17 Nov: 52 of 52). Both
  resolve to themselves, so parent-only discovery could never find them. Both
  competitions were dark from 30 Nov, but neither had a fixture in that window.
  Every old-namespace number was removed, and discovery now also accepts by
  `leagueName`.
- *The cap.* The by-date list is a fixed ~50-match subset per date. Every
  league-scoped endpoint answers empty, so a per-league fetch is impossible on
  this provider. Over 24-30 Nov the feed held 102 of 102 big-five/UEFA matches
  but **0 of 9 Belgian Pro League matches**, and no Belgian league match on any
  date 12 Nov-11 Dec. Jupiler has no id to find. Its fixtures now come from the
  Odds API `/events` list (`odds_fixtures.py`, `main.fixture_pool`), and its
  rows settle from Odds API `/scores`. They carry no form or H2H. Jupiler's next
  matchday is Fri 11 Dec (no Pro League games 30 Nov-10 Dec), and on 1 Dec the
  Odds API listed no Belgian events yet.
- *Opus shadow.* `match-event-all-stats` is a flat list keyed by `competitorId`.
  Parsed by team id, it matched ESPN's box scores on 48 of 48 figures (12 matches),
  so corners and shots on target work again. The half-stats endpoints and
  `match-referee` answer "failed", and lineups are a list, which crashed the
  second-yellow read and the nightly referee batch. Cards are OFF and the referee
  input and nightly batch are paused (`OPUS_REFEREE_CARDS = False`). Corners/SOT
  picks are kept only with a real average on both sides.

### PENDING alerting (added 12 Aug 2026)

A `PENDING` verdict means a human must settle the row via `update_result.py`. It
used to increment `stats['errors']` and nothing more, so a row could sit unsettled
until it aged out of the `LOOKBACK_DAYS` window and was stranded permanently — which
is what happened to the 10 Aug Bodø/Glimt BTTS pick (caught by hand at ~28h, one day
from being lost). Now `run_auto_results()` collects `stats['pending_alerts']` and
`run_all.py` posts each to **`results-cards`** (Discord-only):

- **first sighting** → `⏳ NEEDS MANUAL SETTLEMENT`, with the score, the match status
  (ET / pens / two-legged + aggregate), the fixture the row was matched to as the API
  names it (since 8 Sep 2026), the reason it could not be settled, the sheet row, and
  the exact `update_result.py` command
- **still unsettled 24h after kickoff** (`PENDING_FOLLOWUP_HOURS`) → `🔁 STILL
  UNSETTLED after Nh`, plus a warning that it is about to leave the lookback window

De-duplicated per `(match, bet_type, pick)` so the 30-minute poll does not repeat
itself. If a pick is first seen when already past 24h — a Railway restart clears the
in-process state, or the API resolved the fixture late — it emits the follow-up
variant once rather than both alerts 30 minutes apart. State is in-process only, so a
restart can re-send one alert; that is the safe direction to fail.

### Real odds & value flagging (added)
- `fetch_real_odds()` pulls live h2h/totals/spreads (Asian handicap) odds from The Odds API per fixture
- Each Claude pick is matched to its real market outcome; a pick is flagged as "value" only when Claude's implied probability exceeds the market's by ≥5 percentage points
- Both Claude's estimated odds and the real market odds are shown side by side on the picks card and the pick embed
- If `ODDS_API_KEY` is missing, the fixture/market can't be matched, or the API call fails, the pick silently falls back to Claude-only odds (no crash, no message)

### Cross-day duplicate logging (fixed 13 Aug 2026)

**A fixture inside the 48-hour window was picked and logged on two consecutive days, and one match
then settled both rows — booking its P&L twice and counting it twice in calibration.**

Cause, confirmed in code:

| Layer | Dedupe key | Why it missed this |
|---|---|---|
| `main.analyse_with_claude` | `(match, bet_type)` | **within a single run only** — it never sees yesterday's picks. (Since 15 Aug 2026 it is applied per competition response *and* once across the merged list, so the key's reach within a run is unchanged.) |
| `excel_tracker.log_to_excel` | `(date, match, bet_type, pick)` | **date-scoped** — a repeat on the next day is a different key |
| `tracker.log_pick` (picks.db) | `(date, match, bet_type, pick, session)` | same, date-scoped |

`fetch_upcoming_matches` pulls today **and** tomorrow, so a fixture kicking off tomorrow is offered to
Claude on both days. Nothing compared the new pick against already-logged, still-unsettled rows.

**Fix:** `log_to_excel` and `opus_tracker.log_opus_pick` now skip when **any unsettled row exists for
that fixture**, regardless of bet type. **One fixture carries at most one open bet.**

The key was widened twice, because each narrower version leaked:

| Key | What it still let through |
|---|---|
| `(date, match, bet_type, pick)` — original | everything below; date-scoped, so any next-day repeat |
| `(match, bet_type, pick)` | Canada vs Morocco BTTS logged `Yes` on 3 Jul and `No` on 4 Jul — opposite sides of one market |
| `(match, bet_type)` | two different bet types on one fixture — two stakes riding on a single result |
| **`(match)` — current** | — |

The last case matters beyond bookkeeping: nothing downstream treats two bets on one fixture as
correlated, so the sheet's P&L and calibration both read them as independent samples when they are
not. Only unsettled rows block; once a row has a Result the fixture is over, so a later row on it is a
data problem worth seeing rather than hiding.

**This is a logging-level fix only.** Picks cards and the Discord embeds all render
the unfiltered `picks` list, so a repeated fixture still appears on the card exactly as before — only
the sheet write is suppressed.

**Measured impact at the time of the fix** (223 rows, 30 Jun - 13 Aug 2026):

| Key | Duplicated groups | Redundant rows | Double-counted P&L |
|---|---|---|---|
| `(match, bet_type, pick)` — exact | 15 | 15 | +3.35u |
| **`(match, bet_type)` — the fix's key** | **16** | **16** | **+4.20u** |
| `(match)` — any bet on the same fixture | 25 | 32 | +5.42u |

At the fix's key: **+4.20u double-counted against a reported Core settled P&L of +31.57u — a 13.3%
overstatement**, from 16 of 223 rows (7.2%). Corrected figure would be **+27.37u**.

**Not covered by this fix, by design:** two *different* bet types on one fixture (e.g. Midtjylland vs
Bohemian logged `Match Winner` on 12 Aug and `Asian Handicap` on 13 Aug). Those are genuinely distinct
bets rather than a duplicate, but they do concentrate two stakes on one result — the `(match)` row
above quantifies that at a further 9 groups / 16 rows / +1.22u beyond the fix's key.

#### Retroactive correction (13 Aug 2026) — `Pick Tier = Duplicate`

History was then corrected to match the go-forward rule: for every fixture logged on more than one
date, the **first** pick keeps its tier and every later one is tagged `Pick Tier = Duplicate`.

**Nothing was deleted.** A `Duplicate` row is neither Core nor Extended, so `_core_rows` and
`_extended_rows` both drop it and it falls out of every metric — running total, bankroll, Summary,
calibration, edge, CLV, weekly card — with no new filter anywhere. The bet, its odds and its settled
result stay on the sheet, and reversing an exclusion is editing one cell back to `Core`.

| | Before | After |
|---|---|---|
| Rows on the Picks tab | 223 | **223** (none deleted) |
| Core picks / settled | 217 / 207 | **185 / 178** |
| Core win rate | 67.0% | **65.7%** |
| **Core settled P&L** | **+31.57u** | **+26.15u** |
| calibration sample | 98 | **81** |
| edge sample | 34 | **26** |
| CLV sample | 27 | **20** |

The 32 excluded rows went **21W / 7L, 75.0%, +5.42u** — a materially better record than the Core book
they were inflating (65.7%). That is the shape you would expect from double-counting: a fixture the
model liked enough to pick twice is one it was more often right about, so the duplicates skewed the
headline upward rather than averaging out. The Summary tab now carries a `Duplicate` row in its Pick
Tier Breakdown so the exclusion stays visible rather than silently missing.

Three of the 32 were still PENDING when tagged (Shelbourne vs Ajax, Dinamo Minsk vs Braga, Midtjylland
vs Bohemian, all 13 Aug). `get_pending_picks_rows` has no tier filter, so they will still **settle**
normally tonight and carry a real Result and P&L — they simply will not enter Core. That is deliberate:
settle for the record, exclude from the metrics.

> Separately noted on 13 Aug 2026: the Picks tab's `A1` header cell had been blanked to `' '` instead
> of `Date`. Harmless — no code indexes that column by name (every reader uses positional index 0) and
> the row data was intact — but restored to `Date` so the header matches `PICKS_HEADERS` again. Cause
> not established; `init_excel()` only appends missing *trailing* headers, so it would not have
> repaired this on its own.

### Canada vs Morocco: the bot bet both sides of one market (3-4 Jul 2026)

Surfaced by the duplicate audit and worth its own entry, because the duplication is the *symptom* and
the calibration signal underneath it is the finding.

**What was logged — three rows on one fixture, not two:**

| Date | Bet type | Pick | Odds | Claude Prob | Result | P&L |
|---|---|---|---|---|---|---|
| 03 Jul | Both Teams to Score | **Yes** | 2.10 | **55%** | LOSS | −1.00u |
| 04 Jul | Match Winner | Morocco Win | 2.30 | 52% | WIN | +1.30u |
| 04 Jul | Both Teams to Score | **No** | 1.85 | **55%** | WIN | +0.85u |

**The mechanism.** Every daily run is independent. `analyse_with_claude` receives only the fixture
payload — never the picks already logged — and nothing in `SYSTEM_PROMPT` or the enriched context
mentions existing positions. The 48-hour window put this fixture in front of the model on both days,
and the sheet guard was date-scoped, so the second day's contradictory pick was written as if it were
a fresh, independent bet. No component was in a position to notice.

**The part that isn't just a plumbing bug.** The model assigned **55% to `Yes` on one day and 55% to
`No` on the next**, at the same `Medium` confidence. Those are mutually exclusive outcomes of one
binary market: the two stated probabilities sum to 110%. This was not a considered update on new
information — the form and H2H context were unchanged between runs, and the stated probability did not
move at all. It is the same fixture being judged twice with no memory of the first judgement, and the
number attached to whichever side came out.

**What it cost.** Holding both sides at 2.10 and 1.85 is a 101.7% book: the position could only return
+0.10u (if BTTS hit) or −0.15u (if it didn't). It didn't, so the pair returned **−0.15u** — a
directional bet accidentally converted into a flat position that pays the vig either way. Small in
isolation; the point is that no part of the system could distinguish it from two genuine edges.

**Is it prevented now?** At the logging layer, yes — the match-level guard means the 4 Jul run would
find an unsettled Canada vs Morocco row and skip *both* of that day's picks before they reached the
sheet. Two residual gaps, stated plainly:

1. **The guard is at logging level by design, so the model still makes the contradictory pick**, and it
   still reaches the picks card, Telegram and Discord. A reader of the card on 4 Jul would have seen
   `BTTS No` on a fixture the previous day's card called `BTTS Yes`, with nothing marking the reversal.
2. **Nothing feeds prior picks back into the prompt**, so the model has no way to be consistent across
   runs even in principle. Fixing *that* means putting open positions into the payload — a real change
   to the analysis contract, not a logging guard, and it is not done.

A sweep for the same pattern across all 223 rows found only **two** fixtures with multiple picks on one
market: this one, and Argentina vs Algeria (`Argentina -1.5` and `Argentina -2.5` — the same side at
two lines, correlated rather than contradictory). So the contradiction is rare, not systemic — but it
was undetectable before this audit, which is the reason to keep the `Duplicate` tag visible.

### Ranked picks and the Core/Extended split (13 Aug 2026 — cap superseded 15 Aug, see below)

**Pick volume doubles from this date: 5 per run → up to 10.** Claude now returns picks *ranked*
best-to-worst — rank 1 the highest-conviction bet, rank 10 the weakest it would still genuinely
place — and `MAX_PICKS_PER_RUN` rose 5 → 10 (`CORE_PICKS_PER_RUN = 5` marks the tier boundary).

> The rank ranges in the table below describe **13-15 Aug 2026 only**. From 15 Aug the cap is per
> competition and tier is decided by an explicit global selection step, not by a rank number — see
> "Per-league picks and global Core selection". Every other column in the table still holds exactly.

| Tier | Ranks (13-15 Aug 2026) | Sheet / settlement | Card | Discord | Calibration / edge / CLV | Running total, Bankroll, Summary totals |
|---|---|---|---|---|---|---|
| **Core** | 1-5 | logged + settled | **yes** | league channel | **yes** | **yes** |
| **Extended** | 6-10 | logged + settled | no | league channel, labelled `· EXTENDED #n`; result → `extended-results`, no P&L (20 Sep 2026) | **no** | **no** |

**The Core baseline is unaffected.** This is the whole point of the design, and it holds in the
strongest sense available: not one historical row was rewritten. Core keeps its own card, Telegram
post, running total, bankroll, Summary figures and every calibration/edge/CLV report, so the series
running unbroken since **30 Jun 2026** stays directly comparable through the October read and beyond.
Verified on the day: with 217 rows on the sheet, the three reports returned identical sample sizes
(calibration 98, edge 34, CLV 27) with the tier filter active and bypassed — it is provably a no-op
on history.

**Why a column, not a separate tab.** The alternative was an "Extended Picks" tab. That would have
meant rebuilding the settlement path the way the Tennis tab did — `tennis_excel_tracker.py` duplicates
~15 functions of `excel_tracker.py` (reader, writer, finalizer, running total, its own Summary tab).
`get_pending_picks_rows()` selects purely on "Result empty + inside the lookback window" with no
league, tier or source filter, so Extended rows in the Picks tab settle through the **existing,
already-hardened path with zero new settlement code**, and inherit the PENDING alerting added on
12 Aug for free. A separate tab strands picks silently if any one of the new reader, finalizer or
scheduler wiring is wrong; a missed report filter is merely visible and reversible. The column trades
an invisible failure for a visible one.

**Blank means Core, permanently.** `_row_tier()` reads a missing column, a short row or an empty cell
as Core, which is why the 217 pre-existing rows needed no backfill. **Never "migrate" old rows by
filling this column in** — leaving them blank is what guarantees the baseline cannot drift.

**One filter, seven sites.** `excel_tracker._core_rows()` is the single Core filter; every Core
aggregation routes through it rather than repeating an inline tier check:

| Site | Why it must be Core-only |
|---|---|
| `_recalculate_running_total` | cols I/J — the headline P&L and bankroll series |
| `_summary_data` (via `_refresh_summary`) | Summary tab headline figures and the Core bet-type / league tables, which also feed the picks-card footer win rate. The two EXTENDED tables beneath them are the deliberate exception (20 Sep 2026): same helpers on `_extended_rows`, labelled and headed 'unstaked units' |
| `calibration._settled_prob_rows` | feeds `calibration_report()` **and** `edge_report()` |
| `calibration.clv_report` | closing odds ARE collected for Extended, but never scored here |
| `get_weekly_data` | weekly card + `update_result.py` recap |
| `get_bet_type_breakdown` | weekly card breakdown (and `get_overall_win_rate` via it) |
| `get_picks_for_date` | results card + the manual `--results` per-pick notifications |
| `result_notification` (auto_results) | the 30-min poller's per-pick notifications — not a Core *filter* but a Core/Extended *router*: Core → `results-cards` with P&L, Extended → `extended-results` without (20 Sep 2026) |

Deliberately **not** filtered: `get_pending_picks_rows` (both tiers must settle) and
`get_unsettled_picks_with_kickoff` (both tiers collect closing odds). `_bet_type_breakdown_rows` and
`_league_breakdown_rows` are tier-AGNOSTIC by design — they aggregate whatever rows they are handed, so
the Core and Extended tables in the Summary tab are computed by one piece of code and the caller picks
the tier. Never add a tier check inside them.

**Tier comparison.** `get_tier_breakdown()` returns picks/settled/W/L/win rate/P&L per tier, and a
`PICK TIER BREAKDOWN` block is appended to the Summary tab. This is the one reporting path allowed to
see both tiers — comparing them is its purpose.

**Never pad.** The prompt states that returning fewer than the cap is correct when fewer genuine value
bets exist, that there is no penalty for a short list, and that a padded pick is worse than a missing
one because every returned pick is staked for real. A short list logs at INFO, never as a warning —
treating it as a fault is what would pressure the list back toward filler. *(From 15 Aug 2026 this is
per competition, and most competitions returning 0-3 picks against an allowance of 10 is the expected
shape, not a fault. The rule binds the Core selection step too: Core is capped at 5, never padded up
to 5.)*

**Rank is assigned from array position, not from Claude's `rank` field.** Dedup and the cap already
operate on position, so a returned number could tier a pick differently from where it actually sits
(or collide after a duplicate is dropped). Claude's *ordering* is respected; its *numbering* is not
load-bearing. Verified with a duplicate injected at rank 1: it was removed and ranks stayed dense 1-10.
*(From 15 Aug 2026 that position is `league_rank` — dense 1-10 **within one competition's response**,
with no global sequence at all. Tier no longer follows from it: it is set by the global selection
step, and Core carries a separate `rank` 1-5 while Extended carries none.)*

#### ⚠️ Prompt regime change — forward series only (13 Aug 2026)

Ranks 1-5 are now selected by a **different prompt** than before this date. `SYSTEM_PROMPT` asks for
a ranked list of up to 10 rather than "the top 5", and Claude reasoning about a 10-deep ranking may
order its best five differently than when asked for five outright.

- **Historical data is untouched**, so the 30 Jun → 13 Aug 2026 baseline is unaffected as *stored data*.
- **Going forward, "Core" is not produced by a byte-identical process.** When reading the October
  calibration report, treat 13 Aug 2026 as a soft regime boundary: a shift in Core's measured
  behaviour after this date could be the prompt change rather than model drift. Note it before
  concluding anything about calibration.
- The alternative — two separate Claude calls to keep the Core prompt byte-identical — was rejected:
  it doubles token cost and can return the same fixture in both tiers. *(Superseded 15 Aug 2026: the
  run now makes one call per competition plus a selection call. The duplicate-fixture objection does
  not apply to that shape — a fixture belongs to exactly one competition — and the cost was measured
  rather than assumed. See below.)*

### Per-league picks and global Core selection (15 Aug 2026)

**The cap moved from 10 per run to 10 per competition per run.** `MAX_PICKS_PER_LEAGUE = 10`
replaces `MAX_PICKS_PER_RUN`; `CORE_PICKS_PER_RUN = 5` is unchanged and still **global**. A busy slate
therefore produces 30+ picks where it produced at most 10 — measured on the real fixture feed, the
next 21 run windows average 4.3 competitions and 21 fixtures, peaking at 8 competitions / 47 fixtures
on 27 Aug.

**Why the shape changed.** One call over the whole slate makes competitions compete for ten slots, so
a 24-fixture Conference League qualifying round and a 4-fixture La Liga matchday were ranked against
each other for space. Each competition now gets its own call and is judged on its own merits.

**How a run works now** (`main.analyse_with_claude`):

1. **One call per competition** — `_analyse_one_league()` sends `LEAGUE_SYSTEM_PROMPT` plus that
   competition's fixtures only, and returns up to 10 conviction-ranked picks. `league_rank` is
   assigned from array position *within that competition*, and the pick's `league` is **overwritten**
   with the competition actually sent (the call was handed one league, so the name is known for
   certain — and it drives Discord routing, the Odds API sport key and the sheet's League column).
2. **Merge + dedupe** on `(match, bet_type)`, restoring the cross-competition dedupe the single call
   used to give for free. It should never fire — a fixture belongs to one competition — but the
   leagueId sets `partition_fixtures` matches on are discovered at runtime.
3. **Global Core selection** — `_select_core_picks()` marks the day's best 5 across every
   competition. Above 5 candidates it asks Claude once more (`CORE_SELECTION_PROMPT`), passing the
   candidate picks only — no fixtures, no form, no H2H — and taking back **ids**, so that step can
   re-rank but can never reword a pick, move a price or invent a bet. At 5 or fewer candidates it
   skips the call entirely and orders deterministically.
4. **Tier assignment** — the 5 selected are Core with `rank` 1-5; everything else is Extended with
   `rank = None`. **Tier is never inferred from a rank number any more:** a league's rank-1 pick is
   Extended whenever it loses the global cut.

| Tier | How it is chosen | Volume | Sheet / settlement | Card | Discord | Calibration / edge / CLV | Running total, Bankroll, Summary totals |
|---|---|---|---|---|---|---|---|
| **Core** | best 5 on the whole slate, selected globally each run | exactly 5/day (fewer if the slate offers fewer) | logged + settled | **yes** | league channel; result → `results-cards` with P&L | **yes** | **yes** |
| **Extended** | every other returned pick | up to 10 per competition per day | logged + settled | no | league channel, labelled `· EXTENDED · league rank n`; result → `extended-results`, no P&L (20 Sep 2026) | **no** | **no** |

**Core is unchanged in every respect that matters.** Still 5, still global, still the only tier
reaching the card, the running total, the bankroll, the Summary figures and every
calibration/edge/CLV report — `excel_tracker._core_rows()` remains the single filter. Core picks are
also logged **first**, so where a fixture somehow carries two picks the sheet's one-open-bet-per-
fixture guard resolves it in Core's favour.

**Never pad — more important here, not less.** Ten leagues each allowed 10 picks is an allowance, not
a target. `LEAGUE_SYSTEM_PROMPT` states that an empty list for a competition is a normal and expected
answer, that a short list costs nothing, and that the model is judged on the strike rate of what it
returns rather than on how much of the allowance it used; it also tells the model explicitly that it
is seeing one competition in isolation and must not measure it against how many picks a competition
"ought" to produce. Confirmed on the first live run: a 12-fixture, 2-competition slate returned 8
picks against an allowance of 20 (La Liga 3, Jupiler Pro League 5).

**Cost — measured, not estimated.** The system prompt is 1,765 tokens and the enriched payload runs
~655 tokens per fixture (`count_tokens`, 15 Aug 2026). Per-league fan-out repeats the system prompt
per call, so it is **cached**: identical across every call in a run and only seconds apart, the first
call writes it at 1.25× and the rest read it at 0.1×, and `usage_tracker` already prices both. On
single-competition days the cache is skipped, since the write premium would be pure loss.

| Slate | Before (1 call) | After (N+1 calls) | Picks |
|---|---|---|---|
| 15 Aug live run — 2 competitions, 12 fixtures | $0.047 | **$0.060** (measured: 3 calls, 1,877 tokens cached and re-read) | 6-8 |
| Typical — 4-5 competitions, ~21 fixtures | ~$0.08 | ~$0.11 | 10-12 |
| Peak — 8 competitions, 47 fixtures | ~$0.12 | ~$0.20 | 20-25 |
| Cap-bound worst case — 8 competitions × 10 picks | — | $0.36 in one run | 80 |

**≈$1.90 → ≈$2.90 a month** at the measured slate mix (+~50%, ~+$1). Output tokens, not input, are
what scale: each pick costs ~175 output tokens, so the bill tracks how many bets the model actually
finds. `max_tokens` per league call rose 2,048 → 4,096 — a 10-pick response measured 1,999 tokens on
13 Aug 2026, i.e. one verbose run away from truncating into an unparseable response.

**Odds API cost went DOWN, despite 3× the picks.** `enrich_picks_with_real_odds` now caches by
**competition** instead of by fixture: `/odds` returns every event in a competition in one billed
3-unit request, so one fetch serves all of that competition's picks and the rest is matched
client-side (exactly what `closing_odds.py` already did). Keyed per fixture it bought the same
league-wide response once per pick — harmless at 5 picks/day, but 10 picks in one competition would
have meant 10 identical requests and 30 units for data already in hand. Picks-run enrichment is now
**3 units per competition** (≤30/day at 10 competitions) rather than 3 units per pick (up to 240/day).

**Failure isolation.** A competition whose call fails costs that competition only: it is logged at
ERROR, skipped, and the rest of the slate is still analysed and delivered. Only a run where *every*
competition failed raises and fires the picks-failed Discord alert — one alert, never one per
league. If the Core selection call fails the run continues on a deterministic fallback order (each
competition's rank-1 pick first, best edge first), because that step decides ordering only, never
which bets exist.

**Two volume fixes that the pick count forced:**

- **Sheet writes are batched** (`excel_tracker.log_picks_batch`, `tracker.log_picks_batch`). Writing
  picks one at a time costs ~4 Sheets API calls each *and* repaints every row of the sheet per pick,
  so a 30-pick run would have made ~120 calls and 30 full repaints inside a couple of minutes — into
  Sheets' per-minute quota, where the failure mode is a pick delivered to Discord but missing from
  the sheet. The batch reads once, appends once and repaints once, with the identical duplicate
  guards (staged rows are checked against each other exactly as if already written). `log_to_excel`
  is unchanged for single-pick callers and now shares the guard and row builder with the batch path.
- **Discord sends are paced** at `DISCORD_PICK_SEND_DELAY = 1.0s`. A single competition can now post
  10 embeds back to back, and `send_to_discord` retries a 429 exactly once — an unpaced burst would
  spend that retry immediately and start dropping picks.

**The Opus 5 shadow deliberately did NOT follow.** It keeps one global call capped at 10, on its own
frozen constants (`OPUS_MAX_PICKS_PER_RUN` / `OPUS_CORE_PICKS_PER_RUN`) and the unchanged
`main.SYSTEM_PROMPT`, which is byte-identical to the pre-change prompt (verified by hash). Fanning it
out would take a side experiment from ~$4.29/month to roughly $17-25 at Opus pricing. The consequence
is recorded honestly below: the model is **no longer the only variable**.

#### ⚠️ Second prompt regime boundary — forward series only (15 Aug 2026)

Core is now produced by a **different mechanism** again: per-competition prompts plus a selection
call, instead of one cross-competition ranking. Historical rows are untouched, so the stored baseline
is unaffected — but when the October calibration report is read, treat **both 13 Aug and 15 Aug 2026**
as soft regime boundaries before concluding anything about model drift. The 14 Aug form/H2H repair is
a third. Extended also stops being comparable to Core as a sample: it accrues roughly 5× faster from
this date and spans every competition, so the Summary's tier breakdown compares "the globally
selected 5" against "everything else", not two adjacent rank bands.

### Sheets quota loss: six slates written to Discord, never to the sheet (fixed 1 Sep 2026)

**128 picks across 20, 22, 26, 27, 28 and 29 Aug 2026 were delivered to Discord and never
reached the Picks tab.** They will never settle, never book P&L, and never enter the
Summary, calibration, edge or CLV series. Found by a manual Discord-vs-sheet audit on
1 Sep 2026, not by any alert — nothing anywhere reported it.

**Cause.** `calculate_kelly_stake()` called `get_bet_type_breakdown()`, which reads the
ENTIRE Picks tab — one full-sheet read. `daily_picks_job` sized every pick in a loop, so
the run made **one full-sheet read per pick**. Google Sheets allows **60 reads per minute
per service account across the whole spreadsheet**, shared with the tennis tabs, the Opus
tab and the usage ledger. While a slate was ~10 picks this fit. The per-league cap
(15 Aug 2026) took slates to 20-30, the loop exhausted the minute's budget, and the
`log_picks_batch` read that ran immediately afterwards took the 429.

The failure was silent because every read in `excel_tracker` is wrapped in
`except Exception: log.error(...); return <neutral>`, and the caller logged
`log.info("Logged %d of %d pick(s)")`. A day that lost all 29 picks printed one INFO line
in the Railway logs and nothing else. The verbatim error, from the logs:

```
ERROR Sheets read failed: APIError: [429]: Quota exceeded for quota metric 'Read requests'
and limit 'Read requests per minute per user' of service 'sheets.googleapis.com'
INFO  Logged 0 of 29 pick(s) to the sheet
```

The read counts confirm it exactly: on 29 Aug (29 picks) nine reads 429'd — the last eight
Kelly reads plus the batch read — meaning the first 21 succeeded. Every day with ≥21 picks
failed; every day with ≤19 succeeded. No exceptions in 14 days.

**Fixes, in order of what actually matters:**

1. **The per-pick read is gone.** `calculate_kelly_stake(..., breakdown=None)` now takes a
   precomputed breakdown; `daily_picks_job` and `_run_now.py` read it **once per run** and
   pass it in. A 29-pick slate went from **29 full-sheet reads to 1**. This is the fix —
   the rest is defence in depth. Never move that read back inside the loop.
2. **Silence is no longer possible.** `log_picks_batch` returns `BatchLogResult(written,
   skipped, failed)` instead of a bare int. `skipped` is the duplicate guard doing its job;
   `failed` is a lost pick. Any non-zero `failed` — **partial or total** — fires
   `usage_tracker.alert_sheet_write_failure()` into the ops `usage` channel with the
   counts. A run where 25 of 29 landed used to look identical to a clean one.
3. **Retry with backoff.** `with_sheets_retry()` retries 429/5xx with exponential backoff
   and jitter (4 attempts, 20s base — the quota window is per minute). It **re-raises**
   when exhausted rather than converting failure to a silent success.
4. **Interval jobs phase-shifted** in `run_all.py` (`start_date` offsets of 1/4/7/10 min).
   The three 30-minute jobs used to fire in the same scheduler pass and pile their reads
   into one minute. This reduces collisions but cannot prevent them — interval phase drifts
   on every Railway restart — so it is never the thing to rely on.

**Not fixed here (deliberate):** the 128 lost picks are NOT backfilled. Their odds were
live at pick time and their results are now known, so writing them in retrospectively
would inject 128 rows of hindsight into the calibration and P&L baseline. They stay lost
and documented.

**Related hazard found the same day:** `_run_now.py` ran `asyncio.run(run())` at module
level with no `__main__` guard, so merely importing it executed a full live picks run and
posted to subscriber channels. It now has the guard, as does `_opus_restake_aug13.py`,
whose module-level body rewrites the Opus stake column.

### Weekly summary reports Extended beside Core (1 Sep 2026)

The weekly summary text posted to `weekly-cards` every Monday 09:05 now carries a
second block: Extended picks, wins, losses, win rate and P&L for the same week,
under its own heading.

Why it was worth adding: since the per-league cap (15 Aug 2026) Extended is
several times Core's volume — 90 Extended picks against 30 Core in the last seven
days — and none of it appeared anywhere in the weekly report. The tier was being
tracked and settled but never read.

- **Core figures are unchanged.** `get_weekly_data()` returns the same top-level
  keys computed the same way; Extended lives under a new `"extended"` key.
  Verified by running the pre-change implementation and the new one against the
  same sheet snapshot and comparing every Core key.
- **The weekly CARD stays Core-only.** `generate_weekly_card` reads named Core
  keys through `.get()`, so the extra key is inert for it. Same for
  `update_result.py`'s recap.
- **One sheet read serves both tiers.** `_core_rows` and `_extended_rows` filter
  the same `get_all_values()` result. Adding a second read for Extended would
  reintroduce exactly the pressure that caused the 20-29 Aug quota loss.
- **Same arithmetic for both.** `_weekly_tier_stats()` was extracted from
  `get_weekly_data` and is used for Core and Extended alike, so the two win rates
  are comparable. It is deliberately not `_tier_stats()`, which uses a
  wins+losses denominator; the Core weekly figure has always divided by every
  settled row and honoured `_WIN_RATE_EXCLUDE`, and that had to stay.
- **The section states the caveat every send:** Extended has no stake, no
  bankroll, no running total, and is excluded from calibration/edge/CLV — so the
  two P/L figures must not be added together.
- A week with no Core picks still renders the Extended block; the tiers are
  independent, so an empty Core week is not necessarily an empty week.
- The all-time bet-type table underneath is Core-only (`get_bet_type_breakdown`)
  and is now labelled as such, which it needed once a second tier appeared above it.

### Extended results get their own channel, without units (20 Sep 2026)

**What was actually happening.** The 30-minute settlement poller (`run_all.live_results_check`)
announced every row `run_auto_results` settled — and `get_pending_picks_rows` is deliberately
tier-blind, so that was both tiers. Every Extended result therefore landed in `results-cards`,
in the Core format, **with a `P&L: ±x.xx units` line** on a pick that was never staked. Measured
on 18 Sep 2026: 3 Core and 16 Extended rows settled, and `results-cards` carried 19 result messages.
The results feed was running at roughly four times Core volume and putting units on paper picks.
(The docs' "one filter, seven sites" table listed `get_picks_for_date` as the results-notification
filter, but that only covers the manual `--results` path; the poller never went through it.)

**The fix is a router, not a filter.** `auto_results.result_notification(r)` returns
`(channel_key, message)` for a settled row and is the single place that decides:

| Tier on the row | Channel | Message |
|---|---|---|
| Core, blank (pre-13 Aug 2026), Duplicate | `results-cards` | unchanged — body + `P&L: ±x.xx units` |
| Extended | `extended-results` | body only: verdict, match, bet, odds, pick, score line |

Both pollers (`run_all.live_results_check` and `auto_results.py --live`) call it; the trigger and
the `_notified` dedup set are the same for both tiers — a fixture carries at most one open bet, so
the `(match, bet_type, pick)` key is unique across tiers. The tier travels from the sheet as a new
`pick_tier` field on `get_pending_picks_rows()` rows and on each `resolved` entry; a
`pending_source` that predates the field (the Opus shadow's — whose `resolved` is dropped anyway)
reads as Core, i.e. the previous behaviour.

**Why no P&L, bankroll or unit figure at all.** An Extended pick carries no stake — no Kelly
figure on its embed, no running total, no bankroll column — so a unit figure beside its result
would read as money that was bet, the exact claim the tier's design exists to avoid. The sheet
still books a flat-unit P&L on Extended rows for the tier comparison; that number is deliberately
not published. `_format_extended_result_notification` is `_format_result_notification` minus its
last line, built from one shared `_result_notification_body`, so the two channels cannot drift
apart in anything but the money line. Pinned by `tests/test_settlement.py` (`ResultRouting`,
`PendingRowsCarryTheTier`, and the tier passthrough in `SettlementLoop`).

**Operational note.** `send_to_discord` is fail-silent, so until `extended-results` is mapped in
`DISCORD_CHANNELS_JSON` on Railway an Extended result is logged as "not mapped — skipping" and
announced nowhere; rows settled in that window are not re-sent later. Map the key on Railway in
the same deploy. PENDING alerts (`⏳ NEEDS MANUAL SETTLEMENT`) are unchanged and still go to
`results-cards` for both tiers — they are an operator prompt, not a result.

### Odds matched to the wrong team: the Club Brugge mispricing (fixed 1 Sep 2026)

**Row 273 (23 Aug 2026, Club Brugge vs Cercle Brugge, "Club Brugge Win") settled at
8.98 — the UNDERDOG's price — and booked +7.98 units on a pick that should have paid
+0.26.** One row, and it was a fifth of all reported Core P&L.

**Mechanism.** `_TEAM_NOISE_RE` strips `club` as a noise word, so
`_normalize_team("Club Brugge")` returns bare `"brugge"` — a substring of
`"cercle brugge ksv"`. `_match_market_odds` then iterated `h2h.items()` and returned
the *first* substring hit, and Cercle is listed first by every bookmaker. The matcher
deleted the only word distinguishing the two clubs and then took whichever outcome
came first. Note this is **not** a generic shared-token problem: the collision was
manufactured by the noise list, so a shared-token guard would not have caught it.

**Evidence.** The Odds API historical snapshot at `2026-08-23T09:55:37Z`, minutes
before the 10:02 pick run, averaged across 8 EU books:

```
Cercle Brugge KSV 8.98   |   Club Brugge 1.26   |   Draw 5.96
```

8.98 is exactly what the sheet recorded. Feeding that h2h dict to the old
`_match_market_odds` reproduced it precisely.

**Blast radius — one fixture, ever.** Across all 307 pick rows / 218 distinct
fixtures, exactly ONE hits the danger condition (the two sides of a fixture matching
each other under `_team_match`): row 273. The only other shared-token fixture in the
history, Real Betis vs Real Sociedad (row 262), was verified correct against its own
historical snapshot — 2.08 real vs 2.07 recorded — because neither name is a
substring of the other and the fuzzy ratio is 0.522, well under the 0.72 threshold.

**Damage, and the correction.** Row 273 was corrected in place on 1 Sep 2026 and the
running total and Summary cascaded:

| | Was | Corrected |
|---|---|---|
| Market Odds | 8.98 | 1.26 |
| Closing Odds | 9.87 | 1.25 |
| Market Prob % | 11.1 | 79.4 |
| P&L | +7.98 | +0.26 |
| Core running total | 38.75 | **31.03** |
| edge: ROI when our prob > market | +35.6% | **+16.5%** |
| CLV: ROI on negative-CLV picks | 46.8% | **21.8%** |

The pick also moved from the positive-edge group to the negative-edge group (Claude
68% against a real market 79.4%, not the recorded 11.1%). Calibration was untouched
throughout — it reads Claude Prob and result only, never odds.

#### The matcher: joint best-match with a margin

`_team_match` is unchanged and still deliberately permissive — it decides which
CANDIDATES are worth scoring, never which one wins. Everything that picks between
candidates now goes through `_best_team_match`, which ranks and requires the winner
to beat the runner-up by `TEAM_MATCH_MARGIN` (0.15). Applied to the h2h branch, the
Asian Handicap branch and `_find_odds_event` — all three had the same
first-wins pattern.

`_team_similarity` is **token-dominant**, which is what makes the margin usable:

- Noise words are DOWN-WEIGHTED (0.3), not deleted, so `club` vs `cercle` stays a
  real difference while an `FC`/`AC` prefix mismatch is still forgiven.
- Weighted token overlap, damped by how much of the longer name is left unexplained,
  so a single shared token inside a long name is weak evidence.
- Character similarity is discounted to 0.8 and acts only as a fallback for genuine
  spelling divergence between the two APIs. "Club Brugge" and "Cercle Brugge" are
  ~76% identical as strings, so spelling must never outvote tokens.

Measured on the offending fixture: querying "Club Brugge" scores 1.00 against itself
and 0.51 against "Cercle Brugge KSV" (gap 0.49); querying "Cercle Brugge" scores 0.82
against "Cercle Brugge KSV" and 0.60 against "Club Brugge" (gap 0.22). Both clear the
margin. An earlier containment-bonus design was discarded because it scored the wrong
candidate at 0.76 and left only a 0.11 gap.

**When two candidates fall inside the margin the matcher returns None** and the pick
falls back to Claude's estimate. Refusing is the safe direction: no market price costs
a little accuracy, the WRONG market price pays a favourite at the underdog's odds.

#### Three guards, because the obvious one is not enough

1. **Payout invariant** (`excel_tracker.settlement_pnl_mismatch`, checked on every row
   `run_auto_results` settles). A WIN must pay `odds − 1`, a LOSS `−1`, a HALF WIN
   half, a HALF LOSS `−0.50`, a VOID `0`. Breaches are collected per run and raised
   once via `usage_tracker.alert_data_integrity` to the ops channel. It also catches
   the degenerate case of a WIN paying 0.00 because the price fell back to 1.0.
   **It would NOT have caught this bug** — row 273 was perfectly self-consistent at
   the wrong price (8.98 in, +7.98 out). It proves a row is self-consistent, not that
   the price was right.
2. **Divergence guard** (`main._flag_suspicious_market_odds`) — the one that actually
   catches this class. A matched market price more than `SUSPICIOUS_ODDS_RATIO` (3.0x)
   from the model's own estimate for the same selection is DISCARDED, not attached,
   and alerts the ops channel. Calibrated on the full 307-row history: median ratio
   1.15x, p90 1.37x, largest legitimate divergence ever 2.05x (Man United vs Ipswich,
   a genuine long-shot call), the mispricing 5.79x. A 3.0x floor fires on that row and
   nothing else in the bot's history — no false positives to train the reader to
   ignore it.
3. **The weekly summary prints the price it SETTLED at**, not the estimate. The bug's
   only outward sign for over a week was a subscriber-facing line reading
   *"Club Brugge Win @ 1.55 (+7.98 units)"* — arithmetic that cannot happen. Rows now
   carry `settle_odds` and the best-pick line renders it.

#### 14 pre-9-Aug rows breach the invariant, and are deliberately left alone

Sweeping the whole sheet with the new invariant flags 14 rows dated 4-11 Jul 2026.
All have an empty `Market Odds` cell, so `market_odds_from_row` reconstructs a price
from `Market Prob %` — but those rows were settled before 9 Aug 2026, when settlement
still paid Claude's ESTIMATE, and their P&L matches the estimate exactly in all 14
cases. They were correct under the rule in force at the time; the invariant simply
judges them by today's rule. Re-settling them would move Core P&L by **+0.30 units**,
which is not worth rewriting July. **Zero rows settled under the current rule breach
the invariant** — the live settlement path is clean. The wired check only examines
rows it settles in that run, so these never alert.

### Probability calibration engine (added — `calibration.py`)
- Claude must now output a `probability` field per pick (0-100, its estimated true win probability), logged to the 'Claude Prob %' column; the market implied probability (100 / market odds) is logged to 'Market Prob %' when real odds were found
- `calibration_report()` — buckets settled WIN/LOSS picks by stated probability (<50%, 50-60% … 90-100%) and compares Claude's average stated probability to the actual win rate per bucket, plus a Brier score (well-calibrated = actual ≈ stated)
- `edge_report()` — average Claude-vs-market edge for winners vs losers, and ROI of picks where Claude's probability exceeded the market's vs where it didn't
- Monthly calibration summary posted to Discord's `weekly-cards` on the first Monday of each month (piggybacks the weekly summary job), with sample size and a warning below 300 settled picks
- No backfill: picks logged before the columns existed have no probability data and are skipped
- Run manually: `python calibration.py`

#### Early calibration observation — favourite *under*confidence (6 Aug 2026)

**Logged before the formal report has a usable sample. This is an observation, not a finding:
n=3, one competition, one day. Do not act on it or change the prompt because of it.**

The 6 Aug card ran entirely on Conference League qualifying, which has no Odds API key (see the
odds caveat above), so all five picks displayed Claude's estimated odds. Three of those estimates,
compared against the real market prices available at the time:

| Pick | Claude odds (implied) | Market odds (implied) | Gap | 'Claude Prob %' logged |
|---|---|---|---|---|
| FC Midtjylland Win | 1.60 (62.5%) | 1.36 (73.5%) | **11.0pp** | 67 (6.5pp low) |
| Braga −1.5 AH | 1.80 (55.6%) | 1.43 (69.9%) | **14.4pp** | 65 (4.9pp low) |
| FC Twente Win | 1.55 (64.5%) | 1.20 (83.3%) | **18.8pp** | 68 (15.3pp low) |

The direction is consistent across all three: Claude's estimated odds are **longer** than the
market's, i.e. it is **under**confident on short-priced favourites. That is the *opposite* of the
overconfidence the "LLM overconfidence risk" limitation below anticipates. Note also that the
`probability` field sits closer to the market than the quoted `odds` do — the two outputs of the
same pick disagree with each other, by 4-9pp here.

**Caveat that keeps this honest:** the market figures are raw single-price implied probabilities
and still carry the bookmaker margin, so they overstate true probability by roughly 2-4pp on a
3-way market. De-vigged, the gap narrows but does not reverse.

**Two consequences worth watching — neither acted on:**
1. *Value flags would suppress on favourites.* `enrich_picks_with_real_odds()` flags value only
   when Claude's implied probability beats the market's by ≥5pp. Systematic underconfidence pushes
   Claude below the market, so favourites would rarely flag even where coverage exists.
2. *P&L is overstated on no-coverage picks.* `auto_results.py` computes `pnl = odds − 1` from the
   stored 'Odds' column, which is the **estimate** whenever no market odds matched. A winning
   Midtjylland pick logs +0.60u where the real price paid +0.36u. Every Conference League
   qualifying pick since 30 Jul 2026 carries this inflation in the tracked P&L.
   **Partly fixed 9 Aug 2026** — settlement now pays the market price wherever one was matched
   (see below). This entry still stands for genuinely uncovered fixtures like Conference League
   qualifying: with no market price at all, the estimate is the only number available, so those
   picks keep whatever inflation the estimate carries.

Re-check against `calibration_report()` once the sample reaches ~300 settled picks (~Oct 2026).
If the direction holds there, it is a prompt/scoring issue rather than noise.

### Settlement pays the market price (fixed 9 Aug 2026)

**The bug.** The picks card has shown the real market price since 4 Aug 2026 ("one odds figure,
never two"), but settlement kept computing `pnl = odds − 1` off the 'Odds' column — Claude's
*estimate*. Any pick whose card showed a market price different from the estimate booked a payout
nobody received. Live example: Westerlo vs Union St.Gilloise (8 Aug) settled +1.00u off a 2.00
estimate where the card showed 1.69 — the real payout was +0.69u.

**The fix.** `excel_tracker.settlement_odds_from_row()` is now the single source of truth for the
settlement price: matched market price when there is one, Claude's estimate when there isn't.
`pnl_for_result()` is likewise the single P&L definition, shared by the automatic checker
(`auto_results.py`) and the manual override (`update_result`) so the two cannot drift.
`get_picks_for_date()` resolves the same way, so result notifications quote the price actually paid.

**Storage.** A 'Market Odds' column (appended to `PICKS_HEADERS`, self-migrating via `init_excel`)
now stores the matched price verbatim, written by `main.py` → `tracker.log_pick` →
`log_to_excel(market_odds=…)`. Rows logged before 9 Aug 2026 have only 'Market Prob %', which is
`100 / market_odds` rounded to 1 dp — invertible, and exact after rounding to 2 dp at the short
prices this bot picks, but lossy past roughly 6.00 (an 8.50 price round-trips to 8.47). The
explicit column is preferred; the derivation is the fallback for historical rows only.

**Historical rows.** 15 settled picks had a market price but were booked at the estimate:
9 overstated (+1.74u), 6 understated (−1.75u), **net −0.01u** on a 3.49u gross absolute error.
The net is a rounding artefact, not a systematic bias — the estimate runs long on some picks and
short on others, so the headline P&L was very nearly right by cancellation while most individual
rows were wrong.

Row 191 (Westerlo vs Union St.Gilloise, 8 Aug) was corrected by hand on 9 Aug 2026: +1.00u → +0.69u,
dropping total P&L from 30.67u to 30.36u and the bankroll to €403.60. **The other 14 are still
booked at the estimate** — they are listed below, and the decision to leave them is deliberate, not
an oversight. Anything reading per-pick P&L (`edge_report`, `clv_report`) sees those 14 as they were
settled.

| Row | Date | Pick | Est | Market | Booked | Correct | Δ |
|---|---|---|---|---|---|---|---|
| 116 | 04 Jul | Morocco Win | 2.30 | 1.80 | +1.30 | +0.80 | +0.50 |
| 118 | 04 Jul | France Win | 1.40 | 1.18 | +0.40 | +0.18 | +0.22 |
| 122 | 05 Jul | Over 2.5 Goals | 1.85 | 1.70 | +0.85 | +0.70 | +0.15 |
| 123 | 05 Jul | England Win | 1.80 | 2.40 | +0.80 | +1.40 | −0.60 |
| 125 | 05 Jul | England −0.5 AH | 1.80 | 2.35 | +0.80 | +1.35 | −0.55 |
| 130 | 06 Jul | Over 2.5 Goals | 1.72 | 2.00 | +0.72 | +1.00 | −0.28 |
| 131 | 07 Jul | Argentina Win | 1.30 | 1.34 | +0.30 | +0.34 | −0.04 |
| 132 | 07 Jul | Over 2.5 Goals | 1.75 | 1.95 | +0.75 | +0.95 | −0.20 |
| 136 | 09 Jul | France Win | 1.65 | 1.58 | +0.65 | +0.58 | +0.07 |
| 139 | 09 Jul | Under 2.5 Goals | 1.90 | 1.84 | +0.90 | +0.84 | +0.06 |
| 141 | 10 Jul | Spain Win | 1.75 | 1.63 | +0.75 | +0.63 | +0.12 |
| 143 | 10 Jul | Over 2.5 Goals | 2.00 | 1.79 | +1.00 | +0.79 | +0.21 |
| 145 | 10 Jul | Spain −0.5 AH | 1.75 | 1.65 | +0.75 | +0.65 | +0.10 |
| 146 | 11 Jul | England Win | 1.85 | 1.93 | +0.85 | +0.93 | −0.08 |

Net across the remaining 14: **−0.32u, i.e. currently *under*stated** (8 overstated by +1.43u,
6 understated by −1.75u) — correcting them would raise total P&L from 30.36u to 30.68u. Row 191
happened to be the single largest overstatement, so removing it flipped the sign of the remainder;
the gross error is what matters per-row, not this near-zero net. To correct them, rewrite the 'Profit/Loss'
cell with `pnl_for_result(result, market_odds_from_row(row, header))` and call
`finalize_workbook()` once at the end.

### Closing Line Value (CLV) tracking (added — `closing_odds.py`)
- Each pick's kickoff time is captured from the RapidAPI fixture data at pick-log time and stored in the 'Kickoff UTC' column (plus 'League', for odds-batching)
- `closing_odds_job` polls every 15 minutes; for any unsettled pick whose kickoff is 5-65 minutes away, it fetches current market odds from The Odds API and overwrites the 'Closing Odds' column — the last write before kickoff becomes the closing price
- Odds API calls are batched per competition (one request covers every due match in that league that cycle), not one request per match
- Each due pick's event is chosen by the ranked `main._find_odds_event` (16 Nov 2026), never by first match. Until then the poller took the first event passing `_team_match` on both sides. That filter is permissive by design ("Club Brugge" normalises to bare "brugge"), so for a Club Brugge vs Cercle Brugge pick the RETURN fixture also passed, and won whenever the API listed it first. The closing price would then have come from the other leg: in the test, Club Brugge's away 1.70 instead of its home 1.30. A tie is now refused, so no closing price is written. Audit at the fix: of 451 rows with both a market and a closing price, the largest divergence is 1.36x (ordinary drift on long prices), and all five fixtures whose two names share a word (Club vs Cercle Brugge, Man United vs Man City, Man City vs Coventry City, Betis vs Real Sociedad, Betis vs Real Madrid) close within 5% of the market. No row was corrected. Pinned by `tests/test_closing_odds.py`; 3 of its 6 cases fail on the old code
- Self-imposed cap of **60** Odds API requests/day (raised from 12 on 6 Aug 2026 with the paid tier); polling is skipped with a warning if exceeded. Sizing: a pick's closing window is 5-65 min and the poller runs every 15 min, so covering one competition's kickoff wave costs 4 requests — 60/day buys ~15 competition-waves, i.e. real coverage across staggered kickoff blocks rather than a token single poll. **Re-check this against the per-league cap (15 Aug 2026):** the poller is tier-BLIND by design (both tiers collect closing odds) and now chases 30+ unsettled picks spread over up to 10 competitions, each with several kickoff waves, so 15 waves/day is no longer comfortable headroom. When the cap trips, polling stops for the rest of the day — and since the job takes rows in sheet order rather than Core-first, the skipped waves can be the ones carrying Core picks, which is the only tier CLV is scored on. Not yet changed: the two candidate fixes are raising the cap (the picks-run enrichment re-key freed ~210 units/day of worst-case budget, so there is room) or ordering `get_unsettled_picks_with_kickoff` Core-first
- `calibration.py`'s `clv_report()` computes CLV = (price paid / closing odds − 1) × 100 for every settled Core pick with both values — average CLV, % of picks with positive CLV, and ROI split between positive- and negative-CLV picks. It reports **all Core** at the top level and **club football only** (`is_club_football`: no World Cup, friendlies or other international labels) under `"club"`, plus `market_priced`, the number of picks measured from a matched market price
- Appended to the existing monthly calibration report as a two-column table (All Core | Club only, built by `clv_table_lines()` and shared with `python calibration.py`), with the same below-300-picks sample size warning (`clv_sample_warning()`); once all-Core passes 300 the warning names the club column on its own until that passes too

#### CLV measured from the price paid, not the estimate (22 Oct 2026)

Until 22 Oct 2026 `clv_report()` divided the `Odds` column — the model's own **estimate** — by the closing price on every row. Settlement has paid the matched market price since 9 Aug 2026, so the report was scoring the model's price against the market's close rather than the price a follower actually got. The price paid is now resolved exactly as `settlement_odds_from_row` does it — `Market Odds`, else the price derived from `Market Prob %` on pre-9-Aug rows, else the estimate — except that a pick with no market price and an unreadable estimate is skipped rather than measured at settlement's 1.0 fallback.

Measured on the live sheet on 22 Oct 2026 (130 Core picks with a closing price, 129 of them market-priced):

| | Estimate basis (old) | Price paid (new), All Core | Price paid, Club only |
|---|---|---|---|
| Picks | 130 | 130 | 117 |
| Avg CLV | **+1.35%** | **+0.27%** | **−0.15%** |
| Positive CLV | 53.1% | 48.5% | 47.0% |
| ROI on +CLV / −CLV | +17.9% / +2.5% | +25.2% / −3.0% | +26.7% / −6.8% |

The old basis was reading the estimate running longer than the market as edge. On the price paid, average CLV is about zero and slightly negative for club picks. The +CLV/−CLV split is still the signal worth watching, and it widened. The P&L columns were already booked at the price paid, so only the CLV figure and the split changed. **Every monthly CLV report before 22 Oct 2026 used the estimate basis and is not comparable with later ones.** This is a measurement fix, not a calibration-driven change: picks, settlement and staking are untouched. Pinned by `tests/test_calibration.py`, which also checks that the old code fails it.
- Purely additive measurement: never touches pick generation, Kelly staking, or the calibration engine's existing reports; every step fails silently on error
- Run manually: `python closing_odds.py`

### Kelly Criterion staking (rebuilt 8 Sep 2026 — first slate sized under it 9 Sep 2026)

**Effective date: the 9 Sep 2026 picks run is the first sized this way.** Stakes are
display-only advice (the sheet tracks flat 1-unit P&L, which is untouched), so the
tracked P&L and calibration series do not break — but the real-money stake advice
from 9 Sep onward is a different series from everything before it: different
bankroll, different sizing basis, and roughly 29% of Core picks now told to skip.
Compare real-money results across that date with care.

- **Bankroll `REAL_BANKROLL = 3500.0`** (was 1,500 until 8 Sep 2026). **MANUAL** —
  nothing reads the bookmaker balance; edit the constant in `excel_tracker.py` whenever
  the real bankroll changes, and re-read the two caps below when you do.
- **Sample: settled CLUB-football Core picks only.** World Cup (`FIFA World Cup 2026`)
  and international friendlies are excluded via `is_club_football()` /
  `KELLY_NON_CLUB_MARKERS`; a blank league is excluded too. 148 of the first 235 Core
  picks were World Cup, with a materially different profile (66.9% at 1.83 vs club's
  64.4% at 1.78), and sizing club bets on them overstated the edge. WIN/LOSS only —
  HALF results and VOID are left out, as `get_bet_type_breakdown` does.
- **Dimension: ODDS BUCKET, not bet type.** `<1.30`, `1.30–1.50`, `1.50–1.75`,
  `1.75–2.00`, `2.00+` (`KELLY_ODDS_BUCKETS`), bucketed on the SETTLEMENT price. Edge
  varies far more across price than across bet type. **Bet-type-within-bucket is
  deferred**: a hierarchical layer (cell shrunk to its bucket) was computed and gives
  identical stakes at today's sample sizes — only Match Winner has cells above six picks —
  so it was not added; revisit when several bet types have 20+ club picks per bucket.
- **Shrinkage, the important part.** Each bucket's win rate is shrunk toward the club
  overall: `p = w·bucket + (1−w)·overall`, `w = n/(n+50)` (`KELLY_SHRINK_K`). With 87 club
  picks the buckets carry 18–31% of their own rate, so every shrunk rate sits between
  59.7% and 69.2%. A bucket whose shrunk rate cannot clear break-even at the pick's price
  returns **exactly €0** ("No stake — skip" on the embed), never a token stake. At the
  8 Sep 2026 sample that zeroes everything under ~1.55: 25 of the 87 club Core picks
  (29%) — the `<1.30` bucket's 10-of-11 (90.9%) shrinks to 69.2% against an 83% break-even,
  and stays short at any K down to ~5. That is the intended outcome.
- **Price: the market odds when one was matched, else the estimate**
  (`kelly_odds_for_pick`), matching how settlement pays. Until 8 Sep 2026 the stake was
  sized on Claude's estimate.
- **Half-Kelly, 5% per-pick cap** (`KELLY_FRACTION`, `KELLY_MAX_FRACTION` → €175). Every
  bucket at 1.75+ hits the cap at its average price; `1.50–1.75` ramps from €0 at 1.50
  through €127 at 1.63 to the cap near 1.74.
- **Daily aggregate cap: 15% of bankroll** (`DAILY_STAKE_CAP_FRACTION` → €525 per run).
  `apply_daily_stake_cap()` scales the run's Core stakes down proportionally when their
  sum exceeds it — five capped picks (€875) become €105 each; three sit exactly on it.
  The pre-cap figure is kept as `stake_uncapped`. A run is a day in normal operation.
- **Core only.** Extended picks get no `kelly` dict and no stake — they sit outside the
  staked book.
- **Flat fallback only as a safety.** The old "fewer than 10 picks for this bet type →
  flat €10" rule is gone; shrinkage handles thin buckets (an empty bucket takes the club
  overall). `UNIT_STAKE` is used only when fewer than `KELLY_MIN_CLUB_SAMPLE = 50` club Core
  picks exist in total, or when the Sheets read fails (empty breakdown).
- **One Sheets read per run.** `get_kelly_breakdown()` reads the Picks tab once and
  `calculate_kelly_stake(odds, breakdown, bet_type=…)` is pure after that; the pure core is
  `kelly_breakdown_from_rows()`. Never call it per pick (see "Sheets quota loss").
- Stake table as computed 8 Sep 2026 (club Core n=87, overall 64.4%, €3,500):

  | Bucket | n | raw win % | shrunk % | avg odds | stake at avg odds |
  |---|---|---|---|---|---|
  | <1.30 | 11 | 90.9 | 69.2 | 1.20 | €0 |
  | 1.30–1.50 | 14 | 64.3 | 64.3 | 1.38 | €0 |
  | 1.50–1.75 | 22 | 63.6 | 64.1 | 1.63 | €127 |
  | 1.75–2.00 | 21 | 66.7 | 65.0 | 1.81 | €175 (cap) |
  | 2.00+ | 19 | 47.4 | 59.7 | 2.56 | €175 (cap) |

- Pinned by `tests/test_staking.py`: exact €0 below break-even, the 5% cap binding, the
  daily cap scaling five picks to €105, market-vs-estimate fallback, shrinkage arithmetic,
  the club-only exclusions, and the flat fallback surviving only below 50 club picks.
- Stake suggestion is shown as the `Stake` field on each **Core** pick embed as a bare
  euro amount, or "⛔ No stake — skip".

### PNG pick and result cards (added — `card_generator.py`)
- Dark neon aesthetic: black background, neon green accents, styled text
- **Picks card** (1080×1080): generated after daily picks are posted; posted to Discord's `picks-cards`
- **Results card** (1080×1080): generated after results are finalized; posted to Discord's `results-cards`
- **Weekly summary card** (1080×1080): generated and sent with the Monday weekly summary
- Cards saved to `cards/` folder; win rate in the footer is pulled live from the Summary sheet
- Font: DejaVu Sans Mono, bundled in `fonts/` (Consolas et al. remain later fallbacks on Windows)

### Discord delivery (added — `discord_bot.py`)
- Every daily picks card and weekly card is posted to its Discord card channel
- Live result notifications (the automatic 30-minute checker) post to Discord; the results PNG card additionally mirrors when the manual `--results` path generates it
- Each individual pick is routed as a Discord embed to a league-specific channel (`premier-league` / `jupiler-pro-league` / `world-cup` / `bundesliga` / `la-liga` / `serie-a` / `ligue-1` / `champions-league` / `europa-league` / `conference-league`) — see section 5b for the embed format
- Entirely fail-silent — see section 5b for the mapping structure and guarantees

### Tracking and reporting
- Auto result detection with score-based evaluation for all supported bet types
- Live result notifications sent to Discord as each match finishes
- Running P&L tracked per pick and cumulatively; bankroll column updates after every result
- Bet type breakdown in Summary sheet: wins, losses, win rate %, total P&L per bet type
- Bet type breakdown also included in weekly Monday summary
- Weekly summary date range shows the completed previous week (fixed from current week)
- Win rate in `get_summary_win_rate()` scans by label (not hardcoded cell address) — robust to row additions
- World Cup 2026 support: membership decided by `_is_wc_match()` — BOTH teams must be confirmed WC participants, checked on every fixture; the `leagueId` only disqualifies (domestic club competitions) and separates group stage from knockout
- Youth team filtering (U19, U21, U23 matches excluded)

**World Cup validation-ordering bug, fixed 4 Aug 2026.** The selection used to read
`leagueId in WC_2026_IDS or _is_wc_knockout(...)`, and `_is_wc_knockout()` returned
`False` as soon as it saw a known WC id — so any fixture on an id in `WC_2026_IDS`
was accepted with **no participant validation at all**. One wrong id in that set
therefore silently overrode a correct check. One was wrong: `914609`, seeded as the
"opening batch (Jun 11)", is the international **`Friendlies`** id (parent 114), and
it logged `Vietnam vs Myanmar` as a World Cup pick on 18 Jul 2026 even though Myanmar
is not a participant. `914609` is removed and the participant check is now
unconditional. Replayed over 40 cached days / ~3,100 fixtures the change flips
exactly one selection (that match), and **zero** fixtures on a known WC group id are
rejected by the stricter check — so it costs no genuine coverage. Residual risk worth
knowing: a friendly between two *participant* nations would still pass the participant
fallback; only an explicit non-WC id list would close that, and the WC block is
date-gated shut (`WC_2026_END`, 19 Jul 2026) so it cannot fire again as written.

---

### Claude Opus 5 shadow experiment (added 13 Aug 2026 — `opus_shadow.py`, `opus_tracker.py`)

**Extra markets, shadow only (4 Oct 2026).** `OPUS_EXTENDED_MARKETS = True` appends an
addendum to a COPY of `main.SYSTEM_PROMPT` (production's prompt is untouched) offering
Draw No Bet, Over/Under 1.5 and 3.5, team total goals and win to nil, in fixed formats.
Those picks are tagged `Extended market` (`Market Tag` column, embed author line), are
never Core, and skip market-odds enrichment (`_match_market_odds` would price a team
total off the match line). Settlement passes `extended_markets=True` to
`run_auto_results` — the only caller that does — so DNB / team totals / win to nil
settle on the Opus tab and stay PENDING on the football one. All are 90-minute markets:
a single match that went to extra time VOIDs a DNB and LOSES a win to nil (it was level
at 90'), two-legged ties use the derived margin, team totals settle only when the side's
whole possible 90-minute goal range clears the line. Prompt cost ~450 input tokens per
run (~$0.002). Pinned by `tests/test_markets.py`. See also "Market recognition" below.

**Corners, cards and shots on target, shadow only (4 Oct 2026).** Added to the same addendum
and the same flag; settled from `football-get-match-event-all-stats` (plus the half-stats
endpoints after extra time, and the two lineup endpoints for a cards pick whose match had a
red card), never from the score. Verified first on real finished matches: (1) first-half +
second-half stats exclude extra time — 7 of 7 extra-time matches with half splits came in
short of the full figures — so the halves are the 90-minute numbers, and a tie with no half
split stays PENDING; (2) the feed books a second-yellow dismissal as one red and zero yellows
(Marseille vs PSG and Antwerp vs Union, 20 Sep), so cards = yellow + red + each `secondYellow`
lineup event, i.e. one yellow plus one red, the rule the prompt states; (3) stats are live
and kept changing up to +20 min after full time in a 4-match poll (full time 116-121 min
after kickoff), so stats picks settle only 165 min after kickoff (+35 after extra time).
Partial stats (6 of 316 recent top-league matches on 19 Sep) are PENDING with a reason.
The addendum now measures 804 input tokens (~$0.004/run).

**Built 4 Oct 2026: pre-match stat averages fed to Opus (`opus_stats.py`).** Per side, last 10
finished matches (all competitions), corners / cards / shots on target for and against, 90-minute
figures only — extra-time matches use the half-stats, cards count a second yellow as 2, and every
figure goes through settlement's own `fetch_match_stats` / `extra_time_played`. A side with fewer
than 5 complete matches gets an `INSUFFICIENT DATA` sentence instead of an average. Merged into the
shadow's payload copies (`home_stats_last10` / `away_stats_last10`) with a shadow-only prompt
addendum; `main.py` and the production prompts are untouched. Cache keyed by match id, in memory and
mirrored to the gitignored `opus_stats_cache.json`. **Estimated odds:** stats picks are tagged
`Extended market · Estimated odds`, settle with a blank P&L, and are excluded from every Opus P&L
total; their hit rate per line is on the `Opus Stats Markets` tab.

**Referee cards table, shadow only (4 Oct 2026, `opus_referees.py`).** Every finished match this
season (from 1 Jul 2026) in the five domestic leagues, Jupiler, the three UEFA club competitions
and the Nations League: referee name + country from `football-get-match-referee`, joined to the
90-minute card total (settlement's second-yellow rule, via `opus_stats`). Persisted in two Sheet
tabs (`Opus Referee Cards`, `Opus Referee Meta`) so a deploy does not re-walk the season; each
shadow run appends the new days. Rotating UEFA / Belgian leagueIds are resolved to their parent
only when the block shares a team with a tracked competition. At pick time each fixture's referee
is fetched; Opus gets cards per match + match count only for an exact (name, country) key with 5+
complete matches and no same-name same-country referee in `football-players-search` — otherwise
`referee unknown`.

**Extended to the 2025-26 domestic season, under a 30% quota floor (14 Oct 2026).** A second,
history window — 1 Jul 2025 to 30 Jun 2026 (`HISTORY_START` → `SEASON_START`) — covers the Premier
League, Bundesliga, La Liga, Serie A, Ligue 1 and Jupiler Pro League only, with the same match-id
cache and second-yellow rule. Opus's prompt says the average spans both seasons. History is filled
only by a nightly batch (`run_all.referee_backfill_job`, 23:15 UTC, ≤ 600 calls) and never by a shadow
run. Every fetch passes `QuotaGuard`, which keeps 30% of the monthly football RapidAPI plan untouched
for picks and settlement, reading the plan's own `X-RateLimit-Requests-*` headers (recorded passively
by `auto_results._rapid_get`) and failing closed. A batch that reaches the floor stops, saves, and
leaves the rest for the following nights. Cost measured before starting: 20,000/month plan, 10,998
left (≈2 days to reset), floor 6,000; backfill estimated at ~5,800 calls (~2.35 per match: referee +
all-stats + both lineups after a red card, ~17% of matches; plus one by-date call per day). Steady
state once live: ~90 calls/day for the shadow's referee lookups.

*First run, 14 Oct 2026 (local, 177 min):* current season 24 Sep–13 Oct finished (20 days, 162
matches, 0 failed); 2025-26 scanned 1 Jul 2025 → 18 Apr 2026 (292 days, 1,762 matches, 0 failed),
then **stopped by the guard at 6,003 left against a 6,000 floor**, after 4,984 calls (measured
~2.4 per match). Left for the nightly batch: 73 days, 19 Apr → 30 Jun 2026 (the last rounds and the
Belgian play-offs, ~400 matches, ~1,000 calls), from the night the quota resets (16 Oct 2026). Until
then the guard keeps the shadow's referee lookups off and every fixture reads `referee unknown`.
Table after the run (2,701 matches):

| Competition | Season | Matches | With card stats | Referees | Referees 5+ (this comp.) |
|---|---|---|---|---|---|
| Premier League | 2025-26 / 2026-27 | 328 / 60 | 328 / 60 | 23 / 19 | 19 / 1 (20 combined) |
| Bundesliga | 2025-26 / 2026-27 | 270 / 45 | 270 / 45 | 26 / 22 | 24 / 0 (24 combined) |
| La Liga | 2025-26 / 2026-27 | 310 / 78 | 310 / 78 | 39 / 23 | 20 / 4 (20 combined) |
| Serie A | 2025-26 / 2026-27 | 327 / 60 | 327 / 60 | 37 / 31 | 28 / 0 (28 combined) |
| Ligue 1 | 2025-26 / 2026-27 | 267 / 54 | 267 / 54 | 23 / 19 | 20 / 1 (20 combined) |
| Jupiler Pro League | 2025-26 / 2026-27 | 260 / 72 | 260 / 72 | 16 / 21 | 16 / 5 (16 combined) |
| Champions League | 2026-27 | 110 | 52 | 91 | 0 |
| Europa League | 2026-27 | 98 | 61 | 81 | 0 |
| Conference League | 2026-27 | 258 | 82 | 207 | 0 |
| Nations League | 2026-27 | 104 | 103 | 98 | 0 |

Referees Opus can actually be given (5+ complete matches across all competitions, exact
name + country): **131 of 317**, up from 14 before the history window.

**Odds API reality check (4 Oct 2026, event-odds + event-markets endpoints, regions us/us2/uk/eu/au,
one fixture per league):** corners totals (`alternate_totals_corners`) on 4-6 books in PL / Bundesliga
/ La Liga / Serie A / Ligue 1, 2 in the Champions League and Nations League, none in Jupiler, Europa
or Conference League — almost all US/AU books; no cards market and no team shots-on-target market
anywhere (player SOT props only). `/events/{id}/markets` costs 1 unit; `/events/{id}/odds` costs
regions × markets returned (20-40 units for the probe). Not built on.

**Measured before building: feeding Opus each team's recent stats averages.** Replaying the real
19 Sep club slate (52 fixtures, 104 teams) through main's own pool and form code: 316 stats
calls cold (one per distinct recent match; 310 had full stats), +9,776 Opus input tokens per
run (32,040 → 41,816, ~$0.049). With a cache keyed by match id the next four days needed 1
new call in total, because the 48-hour window reuses the same teams — ~1,000-1,500 RapidAPI
calls/month mostly from cold restarts, ~$0.85-1.50/month of Opus input.

**Market recognition, both models (4 Oct 2026).** `auto_results.classify_market()` runs
before evaluate_pick's substring dispatch: corners/cards/shots/half-time markets are
PENDING with a named reason instead of settling on goals, team totals and win to nil no
longer settle as match totals or plain wins, and the Over/Under line is read from the
pick and the bet type (no line or two different lines → PENDING; the old 2.5 default is
gone). An audit of all 734 settled rows that day (Picks 490 incl. Extended, Opus 244)
replayed old vs new over every score 0-6 × 0-6: no row could differ, so none was
corrected.

Runs `claude-opus-5` over the **exact same enriched fixture pool** `daily_picks_job` just used for
its production Sonnet picks — same fixtures, same form/H2H context, same `SYSTEM_PROMPT`, same
10-pick ranked format, same Core/Extended tiers, same never-pad rule, and **no fixture data
re-fetched** (zero extra RapidAPI cost).

> **The model stopped being the only variable on 15 Aug 2026.** Production moved to one call per
> competition capped at 10 each; the shadow deliberately stayed a single whole-slate call capped at
> 10, on its own frozen `OPUS_MAX_PICKS_PER_RUN` / `OPUS_CORE_PICKS_PER_RUN` and the unchanged
> `main.SYSTEM_PROMPT` (byte-identical to the pre-change prompt, verified by hash). Fanning the
> shadow out per league would take it from ~$4.29/month to roughly $17-25 at Opus pricing — a
> decision worth taking deliberately rather than inheriting from a production constant. What stays
> comparable is the question both models answer from the same pool: **which are the best 5 bets
> here**. What is no longer comparable is the harness — Sonnet's Core is chosen by a per-league
> prompt plus a selection call, Opus's by one cross-competition ranking. Treat that as a known
> confound in any Core-vs-Core read, and re-cost before changing it. Same design as the Fable 5
shadow (12-18 Jul 2026, removed in `35846c9`) — which is why the generic hooks that experiment left
behind are reused rather than a second engine being written.

**Master gate.** The whole thing is inert unless `opus-shadow` is present in `DISCORD_CHANNELS_JSON`
— no model call (so no cost), no sheet writes, no Odds API usage. Turning it off is deleting one key
on Railway.

**Where it hooks in.** Last statement group in `daily_picks_job`, *after* every production surface has
already logged and delivered, wrapped so a shadow failure can only ever cost the shadow. Settlement is
a 30-minute `opus_shadow_results_check` job in `run_all.py` that drops its `resolved` list on the
floor — results go to the sheet and nowhere else.

**Settlement reuses the production engine**, via `run_auto_results`'s three hooks:

```python
run_auto_results(lookback_days,
                 pending_source=get_pending_opus_rows,
                 row_writer=update_opus_row_result,
                 finalizer=finalize_opus_sheet,
                 alert_scope="opus-shadow")     # NOT optional — see below
```

No second evaluation engine — deliberately. The 9-11 Jul 2026 tennis outage came from a bespoke
settlement path pointed at a results endpoint that could not return finished matches; a copy-pasted
engine here would be the same class of risk. `run_auto_results` reads exactly six keys off a pending
row (`sheet_row`, `date`, `match`, `bet_type`, `pick`, `odds`), verified against its source before
`opus_tracker` was written.

#### `alert_scope` — the sharp edge of reusing one settlement engine for two tabs

An adversarial review of this change caught a real isolation breach in the first draft, and the fix
is now a **standing rule: any caller settling a tab other than football MUST pass its own
`alert_scope`.**

`auto_results._pending_alerted` / `_pending_followed_up` are *module-level* sets, shared by every
caller of `run_auto_results`. They were originally keyed `(match, bet_type, pick)` only. Because both
pipelines analyse the identical fixture pool with the identical prompt — and PENDING is a property of
the *fixture* (a two-legged tie, an unhandled bet type), not of the model — an Opus PENDING row would
routinely produce the same key as a football one. The shadow's caller discards its alerts, so the
football row's alert would then never be raised **anywhere**, and that row could age past
`LOOKBACK_DAYS` and strand silently: the exact 10 Aug Bodø/Glimt failure the 12 Aug alerting change
exists to prevent, reintroduced through a shared global. The key is now
`(alert_scope, match, bet_type, pick)`.

Two related hardenings landed with it:

- **`row_writer` may return `False` to mean "the write failed"**, and `run_auto_results` now honours
  it — the row is left PENDING, counted under `errors`, and not reported as resolved. A writer
  returning `None` still means success, so football is unaffected. This is what
  `update_opus_row_result` returns a bool *for*; in the first draft it returned one and the caller
  ignored it, so the documented protection did not exist.
- **The shadow's PENDING rows are logged loudly** in `run_all.opus_shadow_results_check` rather than
  dropped with the rest of its alerts. They stay out of Discord (the experiment has no alert channel)
  but are visible in the Railway logs, so shadow data cannot rot unnoticed.

> The same bug existed in tennis and was **fixed on 13 Aug 2026** — see "Tennis settlement: a failed
> write no longer reports success" in the tennis section below.

**Isolation — verified, not asserted.** Opus rows live only in `Opus Shadow Picks`. `calibration.py`'s
three reports default to `excel_tracker._picks_ws`, and nothing points them here, so Opus cannot reach
calibration, edge or CLV *by construction* — there is no code path, not merely a filter. Measured on
13 Aug 2026 with 9 Opus rows live on the spreadsheet: calibration 98, edge 34, CLV 27, football Picks
223 rows / 217 Core / 6 Extended — every figure identical to before the shadow existed.

**The tab is painted like the Picks tab** (13 Aug 2026): frozen bold header on dark green `#1a5c38`,
alternating white / `#e8f5e9` data rows banded **by sheet row** so both tabs stripe in step when read
side by side, Result cell coloured by outcome (`#00c853` WIN, `#ffab00` HALF WIN, `#ff6d00` HALF LOSS,
`#d50000` LOSS, banding for VOID/blank), thick border, auto-sized columns. `apply_opus_formatting()`
runs once per run after the batch is appended (appended rows carry no formatting) and again inside
`finalize_opus_sheet` after settlement — recalculate first, repaint second, the same order
`excel_tracker` uses. It is a **separate function** from `excel_tracker._apply_formatting`, which is
hard-wired to `ss.worksheet("Picks")`; only the colour *constants* are imported, so the tabs cannot
drift apart visually while no football row is ever read or written from here.

**SIM staking is flat: €1000 start, €100 on every pick** (`OPUS_STARTING_BANKROLL` / `OPUS_FLAT_STAKE`
in `opus_tracker.py`, set 13 Aug 2026 — previously €100 start with half-Kelly sizing off a €2 unit).
`calculate_opus_stake()` therefore takes **no arguments**: a stake that varied with bet type, odds or
the settled record would not be flat, so there is nothing to pass. Flat sizing keeps the SIM bankroll a
direct readout of *pick quality* — with Kelly it also measures the staking model, which is not the
question the shadow exists to answer. Still SIM: no Opus pick is staked for real, and every stake and
bankroll figure on the tab and in the Discord embed carries the SIM tag.

`recalculate_opus_running_totals` rebuilds the bankroll from **each row's own Stake cell**, not from the
constant, so changing the sizing needs the existing rows backfilled too or the curve mixes two scales —
done for the 9 live rows by `_opus_restake_aug13.py` (kept as the audit trail; it touches no other tab).
After the backfill: WIN +0.40u → €1040.00, LOSS −1.00u → €940.00.

**Settlement verified live, not assumed** (13 Aug 2026). Five probe rows for already-finished 11 Aug
fixtures were inserted into the Opus tab and settled through the hooks above: `checked=14, updated=5,
not_finished=9, errors=0`; WIN/LOSS matched the football tab's outcomes, Running Total P&L accumulated
(+0.30 → −0.70 → −0.20 → +0.60 → −0.40) and the SIM bankroll tracked it (€100.60 → €98.60 → €99.60 →
€101.20 → €99.20 — the then-current €100/€2 sizing, since replaced by €1000/€100 flat). The nine same-day picks correctly stayed PENDING. Probes were then deleted and the
totals recalculated. *(Probe P&L differs slightly from the football tab's on the same fixtures — the
probes carried no Market Odds, so they settled at the estimate. Correct behaviour, different input.)*

**Cost — measured on the live 38-fixture slate, not estimated.** Opus 5 is **$5 / input MTok and $25 /
output MTok** (confirmed against the live models reference on the day, not recalled). It runs
**adaptive thinking by default and thinking bills as output**, which is ~79% of the cost:

| Effort | Input | Output | Cost/run | Monthly | Latency |
|---|---|---|---|---|---|
| `low` | 6,010 | 1,413 | $0.065 | $1.99 | 18s |
| `medium` | 6,010 | 2,440 | $0.091 | $2.77 | 31s |
| **`high`** (API default, what it runs at) | 6,010 | 4,441 | **$0.141** | **$4.29** | 56s |

`high` deliberately: throttling the shadow would understate Opus and make the comparison misleading.
For reference the production Sonnet football run is ~$0.06 on a light slate and ~$0.20 at peak since
it went per-league (it was ~$0.026/run when this table was written). `OPUS_MAX_TOKENS = 16000`
because `max_tokens` caps thinking **plus** response text on Opus 5 — the 2,048 production used then
would truncate (production itself now sends 4,096 per league call).

**Two Opus 5 API specifics this code depends on.** Thinking blocks precede the text block, so the
parser takes the first `type == "text"` block rather than `content[0]` (the exact bug that broke the
Fable shadow on its first live run, `03b3ff0`). And `usage_tracker.ANTHROPIC_PRICING` gained a
`claude-opus-5` row — without it `anthropic_cost()` logs the tokens at **$0.00 with a warning** (it
does not fall back to another model's rate), so Opus spend would have read as free.

**Odds:** Opus picks different fixtures, so it runs its own `enrich_picks_with_real_odds` pass — up to
30 units/day, ~912/month, 4.6% of the 20,000 tier. No closing-odds polling for the shadow.

### Fable 5 shadow pipeline — DISCONTINUED 19 Jul 2026 (ran 12-18 Jul 2026)

**The experiment is over and the code is fully removed.** It was a side-by-side model comparison: each day after the production Sonnet 4.6 picks, the same enriched fixture pool was sent to claude-fable-5, with picks logged to the 'Fable Picks' sheet tab and posted to a dedicated `fable-picks` Discord channel, plus separate settlement, closing-odds polling (own 6/day budget) and calibration.

**Why discontinued:** user decision on 18 Jul 2026 (preference — one model's picks, no parallel experiment feed), reinforced by the perception that Fable picks were getting mixed into the regular football Discord feed. **Shutdown investigation (19 Jul 2026):** a full scan of the delivered Discord messages found *no* Fable content in any production channel — all Fable messages ever delivered sit in `#fable-picks`, correctly tagged 'Fable 5 experiment'. `send_to_discord()` has no fallback routing, so the 18 Jul 403 permission outage could not have redirected sends. The mixed-feed impression most likely came from (a) the 12 Jul test batch, where Fable posted picks for the untracked Swedish Allsvenskan because its fixture pool wasn't yet filtered to tracked leagues, and (b) 15 Jul, when Fable's World Cup picks landed in `#fable-picks` one minute after the production World Cup picks — near-identical embeds side by side in the server.

**What was removed (19 Jul 2026):** `fable_shadow.py`, `fable_tracker.py`, `fable_calibration.py`; the generation call in `main.py`'s `daily_picks_job`; the settlement and closing-odds jobs in `run_all.py`; the `fable-picks` key from the local `DISCORD_CHANNELS_JSON` (remove it from Railway's copy too — harmless but dead). The generic source/writer/budget hooks on `run_auto_results` and `run_closing_odds_check` remain (unused). **Kept for reference:** the 'Fable Picks' sheet tab with its 12-18 Jul data, and the `#fable-picks` Discord channel history. Nothing generates, settles, or posts Fable picks anymore; do not rebuild this without an explicit user request.

## Known Limitations & Future Issues (not yet addressed)


- **Odds timing bias** — *In progress, CLV tracking live from 4 Jul 2026.* Market probabilities in column L are still captured at 9AM pick time, and `edge_report` is still flattering by an unknown amount for picks logged before the fix. `closing_odds_job` now polls The Odds API 5-65 minutes before each kickoff and logs the true closing price to a separate 'Closing Odds' column; `calibration.py`'s `clv_report()` measures closing line value on top of it. This resolves the bias for every pick logged from 4 Jul 2026 onward — historical picks before that date have no closing odds and are excluded from `clv_report()`. Sample size is still tiny; see the calibration sample size limitation below.
- **Calibration sample size** — `calibration_report` and `edge_report` are statistically meaningless below ~300 settled picks with probability data. Data collection started 30 Jun 2026. Do not draw conclusions from early monthly reports.
- **Win rate is the wrong success metric** — a high win rate at low average odds can still be break-even or negative ROI. The metric that matters is ROI vs market implied probability, which the `edge_report` now tracks.
- **LLM overconfidence risk** — Claude's stated probabilities are uncalibrated and likely systematically overconfident on favorites. The calibration engine exists specifically to measure this gap. *Note: the first spot check (6 Aug 2026, n=3 — see "Early calibration observation" above) pointed the **other** way, showing 11-19pp **under**confidence on short-priced favourites. Far too small a sample to overturn this expectation; recorded so the formal report is read against both hypotheses, not just this one.*
- **No market data at all for Europa/Conference League qualifying** — *provider gap, not a budget or mapping problem; the 20,000-unit paid tier does not fix it.* Measured 6 Aug 2026 across all 67 soccer keys (see "Odds caveat" above): those fixtures exist under no sport key. Consequences while the bot picks these competitions: no value flags, no `Market Prob %` (so the picks contribute to `calibration_report` but never to `edge_report`/`clv_report`), and **P&L computed off Claude's estimated odds**, which the 6 Aug spot check showed run 11-19pp short of real market prices — i.e. tracked returns on these picks are inflated. Champions League qualifying is unaffected (covered, 10 events listed for 11 Aug).
- ⚠️ **Three pre-12-Jul-2026 rows are mis-settled under the current 90-minute policy — not yet corrected.** Found by the 12 Aug 2026 two-legged audit (below). Before 12 Jul 2026 settlement used the raw final score with no extra-time awareness; the 90-minute default arrived that day and nothing backfilled the rows settled under the old rule. Three are provably wrong because their match went to ET/pens as a **single** match, which guarantees regulation ended level: **r103** (1 Jul, Belgium vs Senegal, AH Belgium −0.5 @1.85, stored WIN, regulation goal difference was 0 → LOSS), **r111** (3 Jul, Argentina vs Cape Verde, MW Argentina Win @1.12, stored WIN → LOSS) and **r146** (11 Jul, Norway vs England, MW England Win @1.93, stored WIN → LOSS). Net effect: running P&L is overstated by **4.82 units** (31.57 → 26.75 if corrected). A further four BTTS rows (**r87, r90, r105, r147**) are genuinely underivable — the 90' score cannot be recovered from an AET/pens final score — so their stored values are unverifiable rather than known-wrong. Correcting any of these rewrites historical P&L and the calibration sample, so it is left as a deliberate decision.
- **Two-legged Over/Under and BTTS remain manual when ambiguous** — the 90-minute margin is derivable but the TOTAL is not, so a pick like r282 (Sabah FK vs Hapoel Beer Sheva, Over 2.5, AET 5-2 agg 6-4) stays `PENDING`: the 90-minute total could be 1, 3 or 5. A *minimum*-total bound (`|reg_gd|`) would settle `Over` in some of these — LASK vs Celtic had a margin of 3, so its 90-minute total was at least 3 — but that was deliberately not added on 1 Sep 2026, keeping the change to markets that pay on the margin. Available as a follow-up.
- **No injury/lineup data** — the bot has form and H2H context but no player availability, injury status, or individual player form. Napoleon Games odds are also not in The Odds API, so market comparison uses consensus European bookmaker odds instead.
- ⚠️ **128 picks from 20-29 Aug 2026 are permanently absent from the Picks tab** — delivered to Discord, lost to a silent Sheets 429 (see "Sheets quota loss" above). Affected dates: 20, 22, 26, 27, 28, 29 Aug. They are deliberately **not** backfilled: their results are now known, so adding them retrospectively would inject hindsight into the P&L and calibration baseline. Consequences — the Aug sample is ~128 picks short of what was actually published, the weekly summary for 24-30 Aug reported 11 Core picks against 35 posted, and any Discord-vs-sheet reconciliation over that window will not balance. The cause is fixed; the hole is not fillable.
- ⚠️ **Feed after 30 Nov 2026: open gaps** (see "Feed status became a string and league ids moved", incl. the 1 Dec follow-up). (1) **Jupiler Pro League is not in the feed at all**. Its picks run on Odds API fixtures with NO form and NO H2H, and its rows settle from the Odds API final score. Corners/cards on Jupiler fixtures cannot settle. Whether thin-data Jupiler picks may enter Core is an open decision (EXTENDED_ONLY_COMPETITIONS is unchanged). (2) The by-date feed is a fixed ~50-match subset per date with no per-league route. The big five and UEFA were complete on 24-30 Nov, but a competition can vanish the way Belgium did. The Odds API fallback covers only LEAGUE competitions (Jupiler + big five). A UEFA or cup fixture missing from the feed is simply missing. Form windows include only what the subset carries. (3) The aggregate is gone, so Match Winner / Double Chance / Asian Handicap on any extra-time or shootout finish go to manual settlement (PENDING alert). (4) Opus shadow: cards and referee data are off (no referee endpoint, no second-yellow count), and an extra-time match has no 90-minute stats (half splits fail).
- **Kelly stakes are sized on a thin club sample** — 87 settled club Core picks on 8 Sep 2026, 11–22 per odds bucket. Shrinkage (K=50) keeps every bucket within a few points of the club overall, so the stakes are conservative rather than wrong, but they barely differentiate between buckets yet: the measured +13.9% ROI at 2.00+ and the 1.75–2.00 bucket get the same capped €175. The bet-type-within-bucket layer is deferred for the same reason. Re-read the table in "Kelly Criterion staking" as club data accumulates.

---

## Roadmap

Completion estimates per area — update these percentages whenever a related change ships.

| Area | Done | Status |
|---|---|---|
| Bot core | 97% | Summary tab gained Extended bet-type and league breakdowns on 20 Sep 2026 — own labelled sections under the Core tables, P&L headed 'unstaked units', Core output byte-identical (verified against the live sheet). Picks analysed **one competition per Claude call** since 15 Aug 2026, with a global selection step naming the day's Core 5 — the sheet write path batched and Discord sends paced to carry the resulting 30+ picks a day. Extra-time settlement made two-legged-aware and every `PENDING` now alerts to `results-cards` on sight and again 24h after kickoff (12 Aug 2026), so a pick can no longer strand unsettled until it ages out of the lookback window. Live — picks, results, sheets, cards, Telegram all automated on Railway; Summary tab gained a per-league breakdown and all user-facing output is model-name-free (4 Aug 2026). Settlement now pays the market price shown on the card rather than Claude's estimate, via a new 'Market Odds' column (9 Aug 2026). Total-failure alerting closed its last blind spot on 18 Aug 2026: the football picks-failed alert now fires on Telegram AND Discord independently and states the upstream reason, the tennis job alerts on API failure at all, and `_run_now.py` delivers to Discord like the job it stands in for — an exhausted API credit balance had silently killed three consecutive slates. Telegram removed entirely 18 Aug 2026 — Discord is the sole delivery surface, the weekly summary text / monthly calibration report / Kelly stake were ported rather than dropped, and the bot-token-in-URL log leak went with it. API health is now visible in `usage`: a credit-balance 400 alerts immediately (deduped per day) and the daily summary opens with the last call's outcome plus the age of the last success, so a zero-cost day can no longer be mistaken for a quiet one. Credit BALANCE stays absent by design — no Anthropic endpoint exposes it (Console only), and a guessed figure would be worse than none. Two-legged extra-time settlement stopped needing a human on 1 Sep 2026: the 90-minute goal DIFFERENCE is derived from the aggregate (`h90-a90 = (agg_away-final_away) - (agg_home-final_home)`), which settles Match Winner, Double Chance and Asian Handicap automatically — validated against all 15 real two-legged AET/shootout ties — while Over/Under and BTTS correctly stay PENDING because the margin does not pin the total; a shootout with no extra time now settles exactly on the final score, and fixture matching folds diacritics and tries reversed sides, clearing four rows stranded since 10-19 Aug. 1 Sep 2026 also closed the matching blind spot on the SHEET side: a pick batch that does not fully land now alerts to `usage` with written/skipped/failed counts, so a partial write is as visible as a total one — previously both printed one INFO line and nothing else. 4 Nov 2026: the feed dropped `longName` and cost the whole 4 Nov slate plus ~21 h of settlement without a single alert; names are now read defensively in one place (`feed_names.py`) and a crashed picks job or results poller alerts `usage`. 16 Nov 2026: a deactivated Odds API key cost ~5 days of market prices and closing odds without a word, and leaked the key into the logs on the way. An account-level Odds API error now alerts `usage` once a day, the summary names the error code, and no Odds API failure logs its URL. 30 Nov 2026: the feed's `status` became a string (settlement and the 12:00 slate died; recovered the same evening) and its leagueIds moved to a new namespace. Status is read only via `feed_status.py`, the five leagues and UCL/UEL are remapped and name-gated, and Conference League / Jupiler / Nations League were dark until their new ids were verified (hence 99% to 97%). 1 Dec 2026: Conference (7685) and Nations League (7016) restored and discovery made name-aware; Jupiler, absent from the feed entirely, now runs on Odds API fixtures and results without form/H2H (stays 97% until that data gap closes) |
| Data quality | 97% | Picks-per-run hard-capped in `analyse_with_claude()` (12 Aug 2026), closing a gap where the card rendered `picks[:5]` while the sheet logged every pick the model returned — so a 6th+ pick was settled into P&L without ever being shown (last bit 29-30 Jun 2026, 7 picks). That cap became **per competition** (`MAX_PICKS_PER_LEAGUE = 10`) on 15 Aug 2026, so card and sheet now diverge *by design*: the sheet carries 30+ picks and the card the 5 Core ones, and it is the tier split — not the cap — that keeps them consistent. The card's backstop was re-cut as a tier filter rather than a positional `[:5]` in the same change, and picks-run Odds API enrichment was re-keyed per competition instead of per fixture, which cut its worst case from ~300 to ~30 units/day. Jupiler Pro League fixed 8 Aug 2026 — a stale pinned leagueId (`900433`) had kept it at **zero picks for the bot's entire history**; moved onto the self-healing parent-id path (parent `40`) with roster-ranked discovery, and all five remaining pinned domestic ids audited as stable parents so this cannot recur at the next season rollover. The Odds API on the 20,000-unit paid tier since 6 Aug 2026 — polling caps raised 12→60 (football) and 12→40 (tennis), single-region `eu` calls at 3 units, tier-proportional hard stop; Europa/Conference qualifying confirmed to have **no market data at any tier** (provider gap). Odds API + closing odds (CLV) live since 4 Jul 2026. **Form/H2H enrichment was NOT live despite this line previously claiming it was** — both its endpoints 404'd from 29 Jun to 14 Aug 2026 and the failures were logged at DEBUG under an INFO root logger, so every football pick in that window was made on team names alone; repaired 14 Aug 2026 onto `football-get-matches-by-date` (form) + `football-get-head-to-head` (H2H) with failures now at WARNING/ERROR. Knockout picks time-scoped (90 min vs incl. ET/Pens) with ET/pens-aware settlement for ALL bet types — Match Winner, O/U, AH, BTTS, Double Chance — since 12 Jul 2026; UEFA Conference League added 30 Jul 2026 with self-healing leagueId resolution (its qualifying rounds have no Odds API key, so those picks are Claude-odds-only); UEFA Champions League added 4 Aug 2026 on that same resolution path, with a qualifying→main Odds API key fallback so its qualifying picks DO get market odds; no injuries/lineups. **The sheet write path stopped losing data silently on 1 Sep 2026**: sizing every pick in a loop made one full-sheet read PER PICK (`calculate_kelly_stake` → `get_bet_type_breakdown`), which exceeded Google's 60-reads-per-minute quota once the per-league cap took slates past ~20 picks and silently 429'd the batch write — 128 picks over six days reached Discord and never the sheet. The read is now once per run (29→1), `log_picks_batch` returns written/skipped/**failed** and any non-zero `failed` alerts to `usage` whether the loss is partial or total, the batch read/append retry 429s with backoff, and the interval jobs are phase-shifted so their reads no longer land in one minute. Settlement coverage improved the same day: the 90-minute goal difference on two-legged extra-time ties is now derived from the aggregate rather than sent to manual settlement, shootouts with no extra time settle exactly on the final score, and fixture matching folds diacritics and tries reversed home/away — four rows stranded since 10-19 Aug 2026 (r203, r243, r246, r251) settled automatically, leaving only genuinely ambiguous totals pending. **Odds are no longer matched to the wrong team** (1 Sep 2026): stripping `club` as a noise word had collapsed "Club Brugge" to bare "brugge", a substring of "Cercle Brugge KSV", and first-substring-wins then paid a 1.26 favourite at the underdog's 8.98 — 7.72 units of phantom P&L, a fifth of the reported Core total, plus a doubled positive-edge ROI. Every candidate is now ranked with a margin and ambiguity refuses rather than guesses; the row is corrected and cascaded; and three guards watch it — a payout invariant on settlement, a 3.0x estimate-vs-market divergence guard that discards the price and alerts, and a weekly summary that prints the price it settled at. **Fixture matching no longer takes another squad's game** (8 Sep 2026): the feed lists youth, reserve and women's fixtures with the club names intact, and substring containment matched FC Porto vs Manchester City to that afternoon's U19 game (row 357), which alerted with a score the senior sides never played and would have paid out silently on any total, BTTS or handicap pick. Sides are now scored (exact beats containment, other-squad markers reject), both date buckets are searched as one pool, ambiguity refuses, and a Match Winner pick that names neither side of its fixture says so in the alert. Pinned by `tests/test_settlement.py`, the repo's first regression suite. **Kelly staking rebuilt 8 Sep 2026** (first slate 9 Sep): bankroll €3,500 (manual constant), club-football Core picks only, sized by odds bucket with n/(n+50) shrinkage toward the club overall, on the market price when matched, half-Kelly with a 5% per-pick cap (€175) and a new 15% daily aggregate cap (€525) that scales a day's Core stakes proportionally; a bucket that cannot clear break-even after shrinkage returns exactly €0, which currently skips ~29% of Core picks by design. Pinned by `tests/test_staking.py`. **UEFA Nations League added 22 Sep 2026** — the first national-team competition since the World Cup, on the parent-id path with a new name-based discovery ranking (`NATION_ROSTERS`), because its two-match group blocks ranked #90-#112 of 114 by fixture count and `ROSTER_PARENTS` cannot serve a competition whose parents return no match list. Measured at the same time: form enrichment for national teams is **empty, not thin** (0 of 52 teams had a match inside the 35-day window), so its picks are **Extended-only and unstaked** until they have a settled sample of their own. **Market recognition 4 Oct 2026**: stat/half-time markets, team totals and win to nil can no longer settle on the wrong figure, and the Over/Under line is never defaulted (audit of 734 settled rows: none affected); pinned by `tests/test_markets.py` |
| Calibration engine | 17% | Infrastructure done, collecting since 30 Jun 2026 (+ CLV since 4 Jul); verdict ~Oct at 300 picks. **CLV measured from the price paid since 22 Oct 2026** (it used the model's estimate until then: +1.35% → +0.27% on the same sheet), reported All Core beside Club only; earlier monthly CLV figures are not comparable. Closing-odds event matching ranked since 16 Nov 2026, so first-match can no longer read a derby's closing price off the return leg. An audit found no affected row, so the series is unbroken. First spot check logged 6 Aug 2026 (n=3, favourite underconfidence) — an observation on the record, no engine change. **Regime break at 14 Aug 2026:** every pick logged before that date was made with no form and no H2H (see "Form & H2H enrichment"), so the pre-14-Aug rows measure the model reasoning from team names alone. Treat the series as two samples rather than one when the verdict is read, and do not attribute a change in calibration after this date to model drift. **Second break at 15 Aug 2026:** Core is selected by a different mechanism from that date — one call per competition plus a global selection call, instead of one cross-competition ranking (see "Per-league picks and global Core selection"), so it is the third boundary in the series alongside 13 and 14 Aug. **Staking changed 9 Sep 2026** (see "Kelly Criterion staking") — this does NOT touch the calibration inputs (Claude's probabilities, market probabilities, flat-unit P&L), so the series continues unbroken here; it only changes the real-money stake advice shown on the embeds. **No fourth break on 22 Sep 2026:** the Nations League was added as Extended-only precisely so it cannot enter this series — its picks are made on an empty form context, and folding them in would move the measured curve without the model having changed. When the probation is lifted, that WILL be a break and belongs in this list |
| Content pipeline | 97% | Cards automatic; auto-posted to Discord (Telegram removed 18 Aug 2026), only IG posting still manual. The weekly summary text gained an Extended-tier section on 1 Sep 2026 — picks/wins/losses/win rate/P&L reported beside Core and never merged into it, with the card and the Core figures deliberately untouched. Extended results moved out of `results-cards` into their own `extended-results` channel on 20 Sep 2026, announced with the verdict and score only — no P&L or bankroll figure, since the tier carries no stake |
| Socials | 40% | Accounts + branding + IG-formatted card (`generate_picks_card_ig`, 1080×1350, top 3 picks) done; auto-delivered to Discord's `picks-cards` channel every run (11 Jul 2026) and optionally to a Telegram chat via `TELEGRAM_IG_CHANNEL_ID` for manual download — actual Instagram posting is still manual, zero posts so far |
| Proven edge | 5% | Blocked on calibration data |
| Site/app/monetization | 0% | Deliberately parked until edge is proven |

The roadmap percentages above are **football only** — the tennis system below tracks its own roadmap and is never merged into these numbers.

---

## Tennis System — SEPARATE from football

A second, fully independent picks pipeline for ATP/WTA tennis, added 9 Jul 2026. It shares the Railway process, the Discord bot token, and the API keys — and **nothing else**. No shared calibration data, no shared Sheet columns/tabs, no shared SQLite, no shared functions in the data path. A bug or bad streak in one system cannot contaminate the other's data or reports.

**Delivery is Discord-ONLY (since 10 Jul 2026)** — unlike football, which posts to Telegram and mirrors to Discord, tennis never touches Telegram at all. Reason: user preference — Discord is easier to view. Picks go to the `tennis-picks` channel key and settled results to `tennis-results` (both in `DISCORD_CHANNELS_JSON`, never the football channels). The former `TELEGRAM_TENNIS_CHANNEL_ID` variable is removed and must not be reintroduced.

### Data collection start date: **9 Jul 2026**
### Independent verdict timeline: ~300 settled tennis picks with probability data — at ~3-5 picks/day, expect a first meaningful calibration read around **Oct-Nov 2026**. This clock is completely separate from the football calibration timeline; do not merge the two samples or compare their early reports.

### New tennis regime — start date **17 Nov 2026** (first picks run on the new code)

The first calibration read came in on 17 Nov 2026 (497 settled picks, 10 Jul – 16 Nov): stated probability averaged 64.4% against a 56.9% win rate (overconfident, beyond doubt at that n), and the stated probability scored a WORSE Brier (0.2332) than the model's own odds did (0.2243). ROI was −5.6% ±7.5 at the model's own estimated odds — every row had been paid at the estimate, so that figure was never a book's ROI. From the start date:

- **Bet types: Match Winner and Set Betting only.** Handicap (games) (39 settled, won 38.5% vs 58% stated) and Total Games (12 settled, 41.7% vs 56%) are no longer offered by the prompt and are dropped in code (`tennis_main.apply_tennis_pick_rules`).
- **No Match Winner pick at 2.00 or higher** (29-51, −18.25 units, won 36% vs 53% stated). Checked on the price that will be PAID — the market price when one matched, else the estimate — so a pick the model priced at 1.85 that the market prices at 2.15 is dropped.
- **Honest probability.** The prompt sentence "a value bet is precisely one where your probability is higher than the odds imply" is removed; the model is asked for what it actually believes, not derived from the odds.
- **Pick-time market prices are back** (Odds API, once per picks run; closing-odds polling stays off) and a pick **settles at the market price** whenever one matched.
- Picks are resolved to their fixture with the ranked matcher (`best_fixture_match`), so a reversed or re-spelt match name still gets ranks, tier, player ids and start time.
- Fewer than 5 picks — or none — is a correct day under these rules. Nothing pads.

Rows before the start date are the old regime and stay as they are; compare the two only from this date on.

### Architecture

| Piece | Tennis | Football equivalent (NOT shared) |
|---|---|---|
| Picks pipeline | `tennis_main.py` | `main.py` |
| Sheets layer | `tennis_excel_tracker.py` → the tennis tabs only ('Tennis Opus' the only live tab since 17 Nov 2026; 'Tennis Picks' read-only Sonnet history, settlement only) | `excel_tracker.py` → Picks/Summary tabs |
| CLV tracker | `tennis_closing_odds.py` — **DISABLED 6 Aug 2026**, no-op, not scheduled | `closing_odds.py` (unchanged, still polling) |
| Calibration | `tennis_calibration.py` (own Brier, edge, CLV reports, own 300-pick threshold; reads 'Tennis Opus', `--tab "Tennis Picks"` for the Sonnet history) | `calibration.py` |
| Auto results | `tennis_auto_results.py` + `run_all.py` `tennis_live_results_check` (every 30 min) | `auto_results.py` + `live_results_check` |
| Manual settle/override | `tennis_update_result.py` | `update_result.py` |
| Duplicate-run guard | reads the 'Tennis Opus' tab | SQLite `picks.db` (tennis never touches it) |

### Pipeline (mirrors the football flow)

- **Fixtures:** "Tennis API - ATP WTA ITF" (MatchStat) on RapidAPI — ATP + WTA singles for the next 48 hours, capped at 25 fixtures/tour on busy days. Doubles are filtered out. Uses the same `RAPIDAPI_KEY`; the RapidAPI account must be **subscribed to this API** (separate from the football one). Host overridable via `TENNIS_RAPIDAPI_HOST`.
- **Fixture pool — paginated + tier-first (11 Jul 2026):** the daily job now reads the FULL fixtures-by-date slate (paginated; ~200-300+ fixtures/tour/day incl. qualifying, juniors and worldwide ITF events) instead of the first 10 only. Because a plain soonest-first cap then filled all 25 slots with early-starting ITF Futures matches (observed: 20/25 went to M15/W15 Rancho Santa Fe and Wimbledon dropped out entirely), fixtures are sorted tournament-tier-first (`_tier_priority`: Grand Slam → 1000 → 500 → 250 → 125/Challenger → unknown → ITF/Future) before the `MAX_FIXTURES_PER_TOUR` = 25 cap. Observed effect on 11 Jul: ATP pool went from 12 arbitrary fixtures to 240 candidates capped to 20× Wimbledon + 5× ATP 250 Bastad.
- **Rankings & rank tier split (10 Jul 2026):** fixture data carries no rankings, so each player's `currentRank` is fetched from the `player/profile/{id}` endpoint (cached per run; ~2 extra API calls per fixture, ≤100/day worst case). No fixtures are excluded by rank. Instead, picks are split into two Discord channels by tier: both players inside the top `TENNIS_RANK_THRESHOLD` (default 150) → `tennis-picks`; either player outside or unranked → `tennis-picks-lower`. Every pick goes to exactly one channel; per-tier counts are logged each run. The tier ('Top 150' / 'Lower Ranked') is logged to the Sheet's 'Rank Tier' column so `tennis_calibration.py` can eventually report calibration/CLV per tier. Ranks are sent to Claude (`player1_rank`/`player2_rank`) and shown in the pick embed's author line as `#54 vs #88` (`NR` = unranked).
- **Enrichment:** per fixture — tournament name/surface/tier (`tournament/info`), last-5 form per player (`player/past-matches`), and head-to-head (`fixtures/h2h`); capped at 20 enriched fixtures per run. In this API's archive data the first-listed player is always the winner.
- **Model analysis:** separate `TENNIS_SYSTEM_PROMPT`, made by **Claude Opus 5.5 (`claude-opus-5-5`) since 17 Nov 2026, and by nothing else since 18 Dec 2026** (Sonnet 4.6 before 17 Nov; the Sonnet path and the `TENNIS_MODEL` switch were removed on 18 Dec 2026, and a response reporting any other model fails the run before a pick is logged). Verified 18 Dec 2026 from the API Usage ledger: one `claude-opus-5-5` call per day since 17 Nov 2026 (32 calls), the last Sonnet tennis call on 16 Nov. Opus call: `max_tokens=16000` (thinking + answer share it), `output_config={"effort": "high"}`, no temperature (a 400 on Opus 5.5), the first TEXT block parsed (thinking comes first; the JSON arrives in a code fence, which `_strip_code_fences` handles), `stop_reason=refusal` fails the run with the scrubbed picks-failed alert. No server-side refusal fallback on purpose — it would log another model's picks in the Opus book. Weights player form, H2H, surface type (Hard/Clay/Grass), and tournament tier. Bet types since 17 Nov 2026: **Match Winner (below 2.00 only) and Set Betting** — see "New tennis regime" above. Outputs the same JSON shape as football, incl. the calibration `probability` field. Cost: ~$0.14-0.27 per daily call (~$4-8/month) against ~$0.075 on Sonnet; `claude-opus-5-5` is in `usage_tracker.ANTHROPIC_PRICING` at $4/$20.
- **Real odds — BACK at pick time, 17 Nov 2026:** market prices are fetched once per picks run again (see section 7) and matched with the ranked matcher; a price more than 3x off the estimate is dropped as a mismatch; a matched price is what the pick settles at and what the SIM Kelly stake is sized on. Closing odds stay off. The bullet below is the 6 Aug - 17 Nov 2026 state.
- **Real odds — REMOVED 6 Aug 2026:** the tennis pipeline no longer calls The Odds API. Picks are posted and logged on Claude's own odds, with no `market_odds`, no 'Market Prob %', and no 🔥 VALUE flag. _(Previously: tournaments are dynamic per-event sport keys `tennis_atp_*` / `tennis_wta_*`, discovered at runtime via the quota-free `/v4/sports` call, max 12 odds requests per picks run, same ≥5pp value-flag rule as football; Set Betting never had an Odds API market anyway.)_
- **Posting:** Discord-ONLY — a dated header (text) plus each pick as an embed (section 5b format, `Tour | Tournament | Surface` as the author line) to the `tennis-picks` Discord channel at **12:30 Europe/Brussels**, its own schedule slot 30 min after the football picks. Since 19 Dec 2026 `tennis-picks` opens with ONE overview embed of every published pick (both tiers, one line each: start time in Brussels, match, pick, odds, confidence; sorted by start time; no stake, no model name) BEFORE the pick embeds, and that channel gets no text header — it replaced the branded PNG picks card (`generate_tennis_picks_card` in `card_generator.py`, posted after the embeds 11 Jul - 18 Dec 2026; kept in the code, no longer posted). An empty day posts "No picks today" (or "No new picks today" when every pick was already on the book) instead. Pinned by `tests/test_tennis.py` `DailyOverview`. No Telegram send exists in the tennis pipeline.
- **Tracking:** 'Tennis Opus' (every pick since 17 Nov 2026; 'Tennis Picks' before, now read-only history) — Date, Match, Bet Type, Pick, Odds, Confidence, Result, P&L, Claude Prob %, Market Prob %, Kickoff/Start Time, Closing Odds, Rank Tier, Stake € (SIM), Running P&L (u), Bankroll € (SIM). Results are WIN/LOSS/VOID (units P&L: WIN = odds−1, LOSS = −1). No half results — tennis game handicaps and totals use half lines. The 'Rank Tier' column enables future per-tier calibration/CLV reports in `tennis_calibration.py` once each tier has enough settled picks.
- **Settlement price (17 Nov 2026):** a row settles at 'Market Odds' when present, else the price rebuilt from 'Market Prob %', else the estimate (`tennis_excel_tracker.settlement_odds`). Before this every tennis row was paid at the model's estimate, including the 24 with a market price; the 14 such WIN rows were re-priced on 17 Nov 2026 by `_tennis_cleanup_nov17.py --reprice`, each with a 'Settlement Note'.
- **Tennis Summary tab (12 Jul 2026):** `_refresh_tennis_summary()` rebuilds a dedicated 'Tennis Summary' tab after every settle via `finalize_tennis_workbook()` (the tennis mirror of football's `finalize_workbook`) — record/win rate/units P&L, simulated bankroll + ROI, best bet type & confidence level, Bet Type Breakdown sorted by win rate, and a tennis-only Rank Tier Breakdown per tier.
- **Summary labels (17 Nov 2026):** the line once called "ROI" was the SIM bankroll's change against €100 (−55.3% when ROI per bet was −5.6%); it is "Bankroll change" now, beside a real "ROI per unit staked". "Best bet type" / "Best confidence level" are named only from groups with 20+ settled W/L picks (`TENNIS_BEST_GROUP_MIN`), else n/a. Each tab has its own summary: 'Tennis Summary' (Sonnet) and 'Tennis Opus Summary'.
- **Staking — STAGED, currently SIMULATED (11 Jul 2026):** tennis stakes use the same half-Kelly / 5%-cap logic as football (`calculate_tennis_kelly_stake` in `tennis_excel_tracker.py`, per-bet-type historical win rate, flat `TENNIS_UNIT_STAKE` €2 below 10 settled picks, €0 on negative edge), sized against `TENNIS_REAL_BANKROLL` = **€100 — a fresh bankroll fully independent of football's €1500**. **No real money is on tennis yet**: every stake is tagged `SIM` in the sheet's 'Stake € (SIM)' column and in the Discord embed's Stake field, and the running 'Bankroll € (SIM)' column (start €100, ±units × €2, recalculated on every settle like football's col J) is paper-only. The plan is to switch to real money once the user decides the pipeline is trustworthy (results flowing correctly + enough settled picks to judge calibration); at that point the SIM tags come off and the constants get re-based to the real deposit. **Since 6 Aug 2026 that decision has to be made on calibration alone** — with the Odds API off for tennis there is no forward CLV evidence, so the usual "positive CLV + good calibration" test is only half available (see the CLV bullet above).
- **CLV — DISABLED BY CHOICE, 6 Aug 2026:** the tennis pipeline makes **no Odds API calls of any kind**. `tennis_closing_odds.py` returns immediately (before any Sheets read or network call) and `run_all.py` no longer schedules it; the picks-run enrichment is off by the same switch, `tennis_main.TENNIS_ODDS_API_ENABLED = False`. The whole Odds API allowance now goes to football, which keeps full usage. **What this costs:** the tennis 'Closing Odds' column stops accruing, so `tennis_calibration.py`'s `tennis_clv_report()` is frozen at the sample collected 9 Jul – 6 Aug 2026 and no new pick can ever have CLV. **Consequence for the real-money decision — the tennis criterion (positive CLV + good calibration) can now only be PARTIALLY evaluated: calibration yes, CLV no.** Calibration is unaffected because it reads Claude's `probability` and the settled Result, neither of which involves the Odds API — Brier score, per-confidence buckets and the 300-pick threshold all keep working normally. The edge report loses its market input in the same way CLV does. **No picks are excluded from any metric or report** — every pick still counts in calibration, results, P&L, the Tennis Summary tab and the bet-type/rank-tier breakdowns; only the market-derived columns are absent. To restore CLV, flip the flag, re-add the scheduler job, and the caps below apply again. _(Previous sizing, kept for re-enabling: own cap of 40 tennis odds requests/day budgeted separately from football's 60 — set lower despite tennis batching worse, since each tournament is its own sport key, because tennis produces fewer picks (~3-5/day); picks-run enrichment `MAX_TENNIS_ODDS_KEYS_PER_RUN` = 12.)_
- **Stranded rows (18 Dec 2026):** the 30-minute pass only revisits rows from the last `LOOKBACK_DAYS = 4` days, so a row that missed that window stayed PENDING forever — on 18 Dec 2026 that was 4 legacy 'Tennis Picks' rows (13-16 Nov) and 3 'Tennis Opus' rows (22 Nov, Billie Jean King Cup reverse singles never played after the ties were decided). A **daily stranded pass** (and one on the first poll after every restart) now covers both tabs: ids stored, else `/tennis/v2/search` on an exact name with exactly one hit; the meeting in a player's past-matches feed settles the row; when both feeds reach back past the expected day and neither lists the meeting, it is VOID as not played; a meeting of the pair within 7 days of the expected day blocks that VOID (postponed, settle by hand); anything less stays PENDING for the next day. Every late settlement writes a 'Settlement Note'. 'Tennis Opus' results from it post to `tennis-results` with "(pick of dd-Mon-yyyy)"; legacy-tab results are Sheet-only (`tennis_auto_results.tennis_result_message`). It replaces `_tennis_cleanup_nov17.py --stuck` for future strands. Verified read-only on the live Sheet before shipping: 547 WIN, 548 LOSS, 559 VOID (retired), 563 and the three 22 Nov Opus rows VOID (not played).
- **Auto results:** `tennis_auto_results.py` (scheduled every 30 min via `run_all.py`'s `tennis_live_results_check`) scans unsettled 'Tennis Opus' rows inside the window, settles each through the player ids logged at pick time (one past-matches call), falling back to the Tennis API's fixtures-by-date (both tours, start date + next day, 30-min cache), and settles all four bet types from the set-score string: Match Winner by sets won, Total Games by summed games vs the line, Set Betting by exact set score from the picked player's perspective, Handicap by game margin + line. Retirements/walkovers settle **VOID** for every bet type (conservative — bookmaker rules differ; override with `tennis_update_result.py` if your book settled differently). Each newly settled 'Tennis Opus' pick posts its result text to the `tennis-results` Discord channel — Discord-only, never Telegram and never the football `results-cards` channel.

### Tennis settlement: a failed write no longer reports success (fixed 13 Aug 2026)

`update_tennis_row_result` used to swallow every Sheets exception into a `log.error` and return
`None` on both the success and failure paths. Its callers ignored that return, so a **failed write
was indistinguishable from a successful one**:

- `tennis_auto_results.py` counted the row in `stats["updated"]` and appended it to `resolved`, which
  `run_all.tennis_live_results_check` posts to the `tennis-results` Discord channel. So a Sheets
  outage produced a "✅ WIN … settled" message for a row that was **still PENDING on the sheet** —
  and would stay PENDING until it aged past the lookback window and stranded, exactly like the
  9-11 Jul 2026 rows, except now with a Discord message actively asserting the opposite.
- `update_tennis_result` (the manual `tennis_update_result.py` override) printed `Updated : <match>`
  and returned `True` regardless — so an operator hand-settling a stranded pick could be told it
  worked when nothing had been written.
- `tennis_closing_odds.py` logged `wrote <price>` unconditionally (less damaging: a missing closing
  price costs CLV coverage, not a false settlement claim).

Both writers now return `bool` and all three callers gate on it. A failed result write leaves the row
PENDING — so the next 30-minute cycle simply retries it — counts an `errors` entry, and announces
nothing. Found by an adversarial review of the Opus 5 shadow work, which had deliberately not
reproduced the pattern; the same gate now exists in football (`run_auto_results` honours a `False`
from `row_writer`), the Opus shadow, and tennis.

### Tennis limitations (own list, separate from football's)

- **Retirements/walkovers settle VOID for all bet types** — bookmaker rules differ (many settle Match Winner if a set was completed). Override a specific pick with `python tennis_update_result.py "Sinner vs Alcaraz" "Match Winner" WIN` when your book settled differently.
- **Auto-results FIXED 11 Jul 2026** (was broken since launch — the fixtures-by-date endpoint is paginated, schedule-only AND ephemeral: started/finished fixtures are *removed* from the slate, and it never carries a `result` field). Settling now works in two tiers: **primary** — the daily job logs `tour:p1Id|p2Id` to the Sheet's 'Player IDs' column at pick time, and the checker settles each pick with a single `/player/past-matches/{playerId}` call (`result` "6-1 6-0", `match_winner`, `result_type`; non-'completed' types settle VOID), matched by both player ids + UTC day; **fallback** — rows without stored ids scan the day's paginated slate (up to 30 pages) to recover ids, which only works while the fixture is still listed. Verified 11 Jul with 5 real settles (incl. Maria def. Stefanini 6-1 6-0 → LOSS, Mejia WIN +0.65u). Three pre-fix rows (Bernet/Bondioli, Johnson/Hohmann, Brancaccio/Gomez) left the slate before ids could be captured and must be settled manually via `tennis_update_result.py`.
- **No market data 6 Aug - 17 Nov 2026** — The Odds API was switched off for tennis by choice in that window, so no pick made then carries market odds or 'Market Prob %'. Pick-time prices are back from 17 Nov 2026 (tour-level events only — no Challenger or ITF event is listed by The Odds API, so those picks still settle at the estimate). Closing prices remain off, so CLV stays frozen at the 9 Jul – 6 Aug sample.
- **Set Betting picks have no market/closing odds**, so they contribute to the calibration report but never to the edge/CLV reports. (Moot while the switch above is off — that now applies to every bet type.)
- **Calibration sample size** — all tennis reports are statistically meaningless below ~300 settled picks. Same rule as football, independent counter.

### Tennis roadmap (independent — do NOT merge into the football percentages)

| Area | Done | Status |
|---|---|---|
| Tennis bot core | 95% | Picks, Sheets tab, Discord-only delivery (`tennis-picks`/`tennis-results`, 10 Jul 2026 — no Telegram), daily picks PNG card (replaced by a daily overview embed 19 Dec 2026) + simulated Kelly staking/bankroll + working auto-results via Player IDs → past-matches (11 Jul 2026) + Tennis Summary tab with bet-type & rank-tier breakdowns (12 Jul 2026) all live. CLV polling ran 9 Jul – 6 Aug 2026, then switched off by choice (Odds API is football-only) |
| Tennis data quality | 55% | Form/H2H/surface enrichment + live rankings & two-tier channel split with Rank Tier tracking (10 Jul 2026); no injury/retirement data. **Down from 65% on 6 Aug 2026** — market odds removed with the Odds API switch-off, so picks carry no market comparison |
| Tennis calibration engine | 30% | First read 17 Nov 2026 at 497 settled: overconfident by 7.5pp, stated probability scored worse than the model's own odds. New regime + Opus 5.5 from 17 Nov 2026 restart the clock in 'Tennis Opus' (reports default to the active tab) |
| Tennis auto-results | 95% | Live from 10 Jul 2026, all 4 bet types; retirements settle VOID (manual override available). Up from 90% on 18 Dec 2026: a daily stranded pass settles rows that aged out of the 4-day window (feed result, or VOID when provably not played), in both tabs. A postponed or id-less row still stays PENDING, with only a daily log line, and needs a hand |
| Tennis proven edge | 0% | Blocked on tennis calibration data — and now **only partially provable**: no forward CLV since 6 Aug 2026, so the verdict rests on calibration alone |

---

## 8. Still To Do

All previously listed items are complete. The bot is fully operational on Railway.

---

## 9. Running the Bot Locally

Double-click `START_BOT.bat` in the `football-bot` folder. It opens 4 separate command windows:

| Window | Command | Purpose |
|---|---|---|
| Picks Bot | `python main.py` | Scheduled daily picks at 12:00 |
| Weekly Summary | `python weekly_summary.py` | Scheduled Monday summary at 09:05 |
| Results Schedule | `python auto_results.py --schedule` | Nightly result check at 00:15 |
| Results Live | `python auto_results.py --live` | Live check every 30 minutes |

**For a one-shot manual run** (fetch + post picks immediately):
```
python _run_now.py
```

**To check and settle results now:**
```
python auto_results.py --results
```

**To run the settlement regression tests** (pure, no network — required green before any push that touches `auto_results.py`; the workspace Edit/Write hook runs them automatically):
```
python -m unittest discover -s tests -t . -v
```

**To run a closing-odds poll now** (writes 'Closing Odds' for any pick 5-65 min from kickoff):
```
python closing_odds.py
```

**To test Discord delivery** (posts a test text + image to every channel in `DISCORD_CHANNELS_JSON`):
```
python discord_bot.py --test
```

**To manually update a pick result:**
```
python update_result.py "Brazil vs Morocco" "BTTS" WIN
```
Supports: `WIN`, `LOSS`, `VOID`, `HALF WIN`, `HALF LOSS`

**Tennis system (all commands hit only the tennis tabs — picks go to 'Tennis Opus'):**
```
python tennis_main.py --now                                            # one-shot: fetch + analyse + post tennis picks now
python tennis_main.py                                                  # start the tennis scheduler (12:30 Brussels)
python tennis_auto_results.py                                          # one-shot: check + settle tennis results now
python tennis_closing_odds.py                                          # NO-OP since 6 Aug 2026 (Odds API off for tennis) — logs and exits
python tennis_update_result.py "Sinner vs Alcaraz" "Match Winner" WIN  # manually settle/override a tennis pick (WIN/LOSS/VOID)
python tennis_calibration.py                                           # print tennis calibration / edge / CLV reports (CLV + edge frozen at the 9 Jul – 6 Aug sample)
```

**To apply a manual fix with custom P&L:**
```
python auto_results.py --fix-brazil-japan
```

Requires a `.env` file in the `football-bot` folder with all 6 environment variables set.

---

## 10. GitHub Repository

**URL:** https://github.com/niseron/football-bot

**Branch:** `main`

**Key commits:**
1. `Initial commit` — full bot with Railway deployment files
2. `fix: read RAPIDAPI_KEY from os.environ at call time` — fixed 401 API error
3. `feat: migrate data storage from Excel to Google Sheets` — replaced openpyxl with gspread
4. `Add Asian Handicap half results, form/H2H enrichment, and Brazil vs Japan fix` — quarter-line AH detection, form/H2H context injected into Claude prompt, HALF WIN/HALF LOSS throughout the stack
