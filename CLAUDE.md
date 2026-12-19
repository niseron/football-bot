# Football Picks Bot

Read `PROJECT_SUMMARY.md` for the full project overview: architecture, file
structure, environment variables, deployment (Railway), Google Sheets layout,
current features, and known limitations.

## Delivery — Discord ONLY (18 Aug 2026)

**Telegram was removed from the entire repo on 18 Aug 2026.** There is no
`python-telegram-bot` dependency, no `TELEGRAM_*` env var, and no `telegram`
import anywhere — do not reintroduce one. Discord is the only delivery surface
for football and tennis alike, which changes how a failed send must be read: it
is no longer "the mirror missed one", it is the delivery failing. Two pieces of
content were TELEGRAM-ONLY and were ported rather than dropped — the weekly
summary text and the monthly calibration report (both now `weekly-cards`) — and
one, the Kelly stake, moved from the picks digest into the Core pick embed. The
Telegram picks digest itself is gone with no replacement: the per-pick embeds
already carry the same picks in richer form.

## Discord Delivery

`discord_bot.py` handles all Discord delivery (send-only, REST via
`requests` — no discord.py). Env vars: `DISCORD_BOT_TOKEN` plus
`DISCORD_CHANNELS_JSON`, a single-line JSON dict mapping the keys
`picks-cards`, `results-cards`, `extended-results`, `weekly-cards`, `premier-league`,
`jupiler-pro-league`, `world-cup`, `bundesliga`, `la-liga`, `serie-a`,
`ligue-1`, `champions-league`, `europa-league`, `conference-league`, `nations-league`,
`tennis-picks`, `tennis-picks-lower`,
`tennis-results`, `usage` to Discord channel IDs. Fail-silent: `send_to_discord()` never raises, and any
missing token/key skips that piece without touching the rest of the flow.

**Settled football results are routed by tier** (20 Sep 2026):
`auto_results.result_notification(r)` is the ONE place that decides, and both
30-minute pollers (`run_all.live_results_check`, `auto_results.py --live`) go
through it. Core → `results-cards` with the `P&L: ±x.xx units` line, exactly
as before. Extended → `extended-results` with the verdict and score ONLY — no
P&L, no bankroll, no units — because an Extended pick carries no stake and a
unit figure would read as money that was bet. Same trigger, same `_notified`
dedup set for both. Before this every tier went to `results-cards` with units,
so the results feed was announcing ~4x the Core volume on unstaked picks. The
tier reaches the poller via `get_pending_picks_rows()`' `pick_tier` field;
that reader stays tier-BLIND (both tiers must settle) — never filter there.
Individual pick messages (league channels + `tennis-picks`) are Discord EMBEDS
built by `discord_bot.py`'s `build_pick_embed()` — never plain text; card and
result sends stay plain text/images. A **Core** football embed also carries a
`Stake` field (the Kelly figure, which lived only in the removed Telegram
digest); Extended embeds deliberately do not, because a stake on a pick outside
the tracked book would read as a claim on a bankroll it is excluded from.

Long text — the weekly summary, the monthly calibration report — must go through
`send_long_to_discord()`, which splits on line boundaries. Plain
`send_to_discord()` **truncates** at 2000 characters, which would silently eat
the tail of a report. Test all configured channels with
`python discord_bot.py --test`. Details in PROJECT_SUMMARY.md section 5b.

## Tennis Delivery — Discord-ONLY

Tennis has always been Discord-only; since 18 Aug 2026 so is football, so this
is no longer a difference between the two pipelines — what remains specific to
tennis is WHICH channels it uses. Tennis picks are split by rank tier: both players inside `TENNIS_RANK_THRESHOLD`
(default 150) → `tennis-picks`; either player outside or unranked →
`tennis-picks-lower` (the tier is also logged to the Sheet's 'Rank Tier'
column). The picks-failed alert goes to `tennis-picks`.

**Daily overview in `tennis-picks` (19 Dec 2026).** Each day `tennis-picks`
opens with ONE overview embed (`build_tennis_overview_embed`, posted by
`post_tennis_picks_to_discord` before any pick embed) listing every published
pick of BOTH tiers, one line each — confidence dot (same colours as the pick
embeds), start time in Brussels (`Sun 14:00` when not today, `TBC` when
unknown), match, pick, odds (same single figure as the embed), confidence —
sorted by start time. It is that channel's dated heading (the text header
stays only in `tennis-picks-lower`) and carries no stake and no model or vendor
name. It REPLACED the PNG card there: `generate_tennis_picks_card` stays in
`card_generator.py` but is no longer posted — do not re-add it to the job. An
empty day posts `TENNIS_NO_PICKS_NOTE` instead (nothing from the model, or
nothing left after the pick rules), or `TENNIS_NO_NEW_PICKS_NOTE` when every
pick was already on the book from an earlier run. A failed analysis keeps its
picks-failed alert and posts no note; no fixtures at all posts nothing (an
API outage returns an empty slate too, so "nothing failed" would be a guess).

Settled 'Tennis Opus' results go
to `tennis-results` (`run_all.py` `tennis_live_results_check`) — never the
football `results-cards` channel.
`TELEGRAM_TENNIS_CHANNEL_ID` was removed on 10 Jul 2026 and every remaining
`TELEGRAM_*` variable on 18 Aug 2026; do not reintroduce any of them.

**Tennis model and tabs — Opus 5.5 ONLY (18 Dec 2026).** `tennis_main.TENNIS_MODEL
= "claude-opus-5-5"` makes every tennis pick, into 'Tennis Opus' (it has since
17 Nov 2026). The Sonnet 4.6 path and the `TENNIS_MODEL` env switch were removed
on 18 Dec 2026 — do not reintroduce either; a response that reports any other
model fails the run before anything is logged or posted. 'Tennis Picks' is the
Sonnet history (10 Jul - 16 Nov 2026): **read-only**, never delete it.
`log_tennis_pick` refuses it, and only settlement writes it (Result, P&L,
Settlement Note, then its own totals and 'Tennis Summary').
- **Two settlement passes.** Every 30 min: 'Tennis Opus' rows inside
  `LOOKBACK_DAYS = 4`. Once a day (and on the first poll after a restart): the
  STRANDED rows of BOTH tabs — pending and older than the window, which nothing
  revisited before, so 4 legacy rows and 3 Opus rows sat PENDING for weeks. A
  stranded row settles only on a certain answer: the meeting in a player's
  past-matches feed (ids stored, else `/tennis/v2/search` on an EXACT name with
  one hit), or VOID as not played when both feeds reach back past the day
  without it. A meeting of the pair within 7 days of the expected day blocks
  that VOID. Anything less stays PENDING for the next day. Each late settlement
  writes a 'Settlement Note'.
- **`tennis_result_message(r)` is the ONE routing decision**: a 'Tennis Opus'
  result posts to `tennis-results`; a legacy-tab settlement is Sheet-only.
Subscriber-facing text never names a model or vendor (embeds,
overview, results, scrubbed picks-failed alert). Opus 5.5 rejects any temperature, needs the
first TEXT block parsed, and gets `max_tokens=16000`. Tennis rows settle at the
market price whenever one was captured ('Market Odds', else 'Market Prob %').
Pick-time Odds API prices are ON (`TENNIS_ODDS_API_ENABLED`); closing-odds
polling stays OFF (`TENNIS_CLOSING_ODDS_ENABLED`). Pick rules since 17 Nov 2026:
Match Winner (below 2.00 on the paid price) and Set Betting only — enforced in
code by `apply_tennis_pick_rules`, not just the prompt. Pinned by
`tests/test_tennis.py`.

Sheet writers in this pipeline return `bool` and their callers gate on it
(fixed 13 Aug 2026): `update_tennis_row_result` and `update_tennis_closing_odds`
used to swallow exceptions and return `None`, so a failed write still counted as
settled and still posted "✅ settled" to `tennis-results` while the row stayed
PENDING. A failed result write must leave the row PENDING for the next cycle to
retry and announce nothing — never report a settlement you did not write.

## Pick Tiers — Football Only (13 Aug 2026, cap made per-league 15 Aug 2026)

Football makes **one Claude call per competition**, each returning up to
`MAX_PICKS_PER_LEAGUE = 10` conviction-ranked picks for that competition alone — so a
busy day yields 30+ picks across up to 10 competitions. A global selection step
(`_select_core_picks`) then marks the best `CORE_PICKS_PER_RUN = 5` of the whole slate
**Core**; every other pick is **Extended** (so at most 10 per competition per day).
Both tiers are logged to the Picks tab, settled by the same `auto_results.py` path, and
posted to their league's Discord channel (Extended embeds are labelled
`· EXTENDED · league rank n`). Only Core reaches the picks card, the weekly summary
CARD, the `Stake` embed field, the running total/bankroll columns, the Summary totals,
and the calibration/edge/CLV reports.

**A competition can be barred from Core outright** — `EXTENDED_ONLY_COMPETITIONS`
(22 Sep 2026, currently Nations League). Its picks are tagged Extended whatever
their conviction, which is how a competition earns a settled sample of its own
before it is allowed to move the bankroll or the calibration curve. That can leave
a day with ZERO Core picks; the card is then skipped rather than posted empty, and
`_notify_no_core_picks()` posts a short note so `picks-cards` is never silent on a
healthy run.

The weekly summary TEXT is the one exception (1 Sep 2026): it reports Extended in its
own labelled section **beside** Core, never merged in. `get_weekly_data()` keeps the
Core figures at the top level untouched and puts Extended under an `"extended"` key,
so `generate_weekly_card` and `update_result.py` — which read named Core keys through
`.get()` — are unaffected and the card stays Core-only. Both tiers go through
`_weekly_tier_stats()` so their win rates are computed identically and are actually
comparable; do NOT reach for `_tier_stats()` there, it divides by wins+losses only
while the Core figure has always divided by every settled row. The section carries a
standing caveat that Extended sits outside the staked book, because a reader adding
the two P/L lines together would be adding a real book to a paper one.

**Tier does not follow from a rank number.** It did until 15 Aug 2026 (ranks 1-5 Core,
6-10 Extended of one global list); now `league_rank` is the pick's position *inside its
own competition* and a league's rank-1 pick is Extended whenever it loses the global cut.
Core picks carry `rank` 1-5; Extended picks carry `rank = None`. Never re-derive the tier
from a position, and never present a bare `#n` to a reader — the number is league-scoped.

**Never pad, per league.** Ten per competition is an allowance, not a target: an empty
list for a competition is a correct answer, and most competitions return 0-3. The same
holds for the selection step — Core is capped at 5, never padded up to 5.

**Failure is per competition.** One league's call failing is logged and skipped; the rest
of the slate still delivers. Only a run where every competition failed raises and sends
the picks-failed alert — never one alert per league. A failed Core selection call
falls back to a deterministic order; it decides ordering only, never which bets exist.

**The picks-failed alert goes to Discord `picks-cards` and must never fail quietly**
(18 Aug 2026). It was Telegram-only behind a missing-token guard that returned early, so
an exhausted API credit balance killed three consecutive whole slates (16-18 Aug 2026)
in silence and went unnoticed for three days. `_notify_picks_failed` therefore CHECKS the
return value of `send_to_discord` and logs an error when delivery did not land — keep that
check. The alert carries the first upstream error as a `Reason:` line: every competition
failing almost always has ONE shared cause, and naming it is what turns a three-day outage
into a same-morning fix. The channel is subscriber-facing, so that text is scrubbed of
model AND vendor names (`_scrub_model_names`) and truncated to `ALERT_DETAIL_MAX_CHARS`.
`tennis_main._notify_tennis_picks_failed` takes the same `detail` argument and is wired to
the API-failure path, which had been silent on every surface since it was written.

**Volume plumbing that must stay batched/paced.** Sheet writes go through
`log_picks_batch` (one read, one append, one repaint — `log_to_excel` costs ~4 API calls
and a full-sheet repaint *per pick*), and Discord pick embeds are paced by
`DISCORD_PICK_SEND_DELAY`. Picks-run Odds API enrichment caches per COMPETITION, not per
fixture — one 3-unit `/odds` call serves all of that competition's picks.

`excel_tracker._core_rows()` is the SINGLE filter enforcing the Core/Extended reporting
split — route any new Core aggregation through it rather than writing an inline tier
check. A **blank** `Pick Tier` cell means Core, which is what keeps every row logged
before 13 Aug 2026 valid without a backfill: never fill that column in on historical rows.

The Summary tab shows Extended in exactly three labelled blocks (20 Sep 2026): an
**EXTENDED BET TYPE BREAKDOWN** and an **EXTENDED LEAGUE BREAKDOWN** directly under their
Core twins, plus the tier comparison at the bottom. Both tables come from the same
tier-agnostic helpers as the Core ones (`_bet_type_breakdown_rows`, `_league_breakdown_rows`)
fed `_extended_rows`, so the numbers are computed identically; each carries a 'Core tier
only' / 'Extended tier only' label line and the Extended money column is headed
`Total P&L (unstaked units)` — never plain `Total P&L`, because the tier carries no stake.
The headline figures and every other section stay Core-only. `_summary_data()` is pure
and `tests/test_summary.py` pins the layout; keep it green when touching the tab.

Tennis is untouched by all of this — no tiers, no ranking, `tennis_*` modules
unchanged. Details in PROJECT_SUMMARY.md, "Ranked picks and the Core/Extended split".

## Opus 5 Shadow Experiment — Football Only (13 Aug 2026)

`opus_shadow.py` + `opus_tracker.py` run `claude-opus-5` over the same enriched
fixture pool `daily_picks_job` just used (no second RapidAPI fetch). **The model
stopped being the only variable on 15 Aug 2026:** production went per-competition
while the shadow deliberately stayed ONE whole-slate call capped at 10, on its own
frozen `OPUS_MAX_PICKS_PER_RUN` / `OPUS_CORE_PICKS_PER_RUN` and `main.SYSTEM_PROMPT`.
**That prompt stopped being byte-identical to the pre-15-Aug one on 22 Sep 2026**,
when the Nations League was named in both heads and a national-team paragraph was
added to the shared body. That was deliberate and is not a drift to undo: the shadow
reads the same enriched fixture pool production does, so it now sees Nations League
fixtures whose form context is empty, and a prompt that did not name the competition
or explain the empty enrichment would have made the shadow worse on them, not more
comparable. Core-vs-Core still means something because BOTH prompts changed in the
same way, in `_PROMPT_BODY` and in matching heads — keep it that way. Both models still
answer "the best 5 bets in this pool", so Core-vs-Core still means something — but
the harness differs, and fanning the shadow out would take it from ~$4.29 to
~$17-25/month. Do not change that by inheriting a production constant; re-cost first. Picks go to the `Opus Shadow Picks` tab and the
`opus-shadow` Discord channel as text embeds (both tiers, SIM stakes, no cards);
**results go to the sheet only, never to Discord**.

- **Master gate:** the whole experiment is inert unless `opus-shadow` is in
  `DISCORD_CHANNELS_JSON`. Removing that key on Railway turns it off — no model
  call, no cost, no sheet or Odds API usage.
- **SIM staking is flat: €1000 start, €100 per bet** (`OPUS_STARTING_BANKROLL` /
  `OPUS_FLAT_STAKE`, 13 Aug 2026 — no Kelly, so the bankroll column reads as pick
  quality rather than staking-model performance). `recalculate_opus_running_totals`
  rebuilds the bankroll from each row's own Stake cell, so changing the sizing means
  backfilling the existing rows too.
- **The tab is styled like Picks** via `apply_opus_formatting()` (own function —
  `excel_tracker._apply_formatting` is hard-wired to the Picks worksheet; only the
  colour constants are shared). Runs after the batch is logged and again in
  `finalize_opus_sheet`, always *after* the recalculation.
- **Never point calibration/CLV/edge or the football Summary at the Opus tab.**
  Isolation is structural (separate tab, no shared code path), and that is the
  experiment's whole value — an Opus row in the football baseline invalidates it.
- **Settlement reuses `run_auto_results`' hooks** (`pending_source` / `row_writer`
  / `finalizer`). Do not write a second evaluation engine — that is what broke
  tennis settlement 9-11 Jul 2026.
- **Any caller settling a non-football tab MUST pass its own `alert_scope`.**
  `auto_results._pending_alerted` / `_pending_followed_up` are module-level sets
  shared by every caller; without a distinct scope a shadow PENDING consumes
  football's alert slot and a real football row can strand silently. A
  `row_writer` may return `False` to mean the write failed — the row is then
  left PENDING rather than reported settled.
- Opus 5 returns thinking blocks **before** the text block: parse the first
  `type == "text"` block, never `content[0]`. `max_tokens` caps thinking plus
  response together, hence `OPUS_MAX_TOKENS = 16000`.
- Adding a model to `usage_tracker.ANTHROPIC_PRICING` is required for cost
  tracking — an unlisted model logs tokens at **$0.00 with a warning** rather
  than guessing a rate.

Details in PROJECT_SUMMARY.md, "Claude Opus 5 shadow experiment".

## Nations League — the first national-team competition (22 Sep 2026)

On the parent-resolution path, never `LEAGUES`: every group id resolves to its
**tier's** parent (`9806` A / `9807` B / `9808` C / `9809` D) rather than to itself,
and there is no single competition id above the four. Its feed id is also not *one*
id — all fourteen groups carry their own, seeded as `920741`-`920754`.

Two things about it break assumptions that hold for every club competition:

- **`ROSTER_PARENTS` does not work for national teams.** `_roster_team_ids()` reads
  `football-get-all-matches-by-league`, which answers 0 matches for all four parents.
  Discovery therefore ranks these blocks by team NAME, via `NATION_ROSTERS` /
  `UEFA_NATIONS`, and the ranking scores each block against both kinds of roster and
  keeps the better one. This is not optional polish: a group plays two matches a
  matchday, so measured on the live 3-4 Oct 2026 window its blocks ranked **#90-#112
  of 114** by fixture count against a 12-lookup cap — the Jupiler failure mode, worse.
  With the name roster they rank **#1-#9**. `tests/test_leagues.py` pins the ordering
  *and* the negative control; do not delete either half.
- **Form enrichment is empty, not thin.** Measured 22 Sep 2026 over the real 24-26 Sep
  pool: **0 of 52 teams** had a single match inside `FORM_LOOKBACK_DAYS = 35`. National
  sides play ~10 matches a year and the previous window was the World Cup, 65 days
  back. Both prompt heads' shared body now states this outright — that the absence is
  the calendar and not a signal about the teams, that `h2h` may be seasons old, and
  that it means *lower* conviction and fewer picks. Never present a Nations League
  pick as form-backed, and do not widen `FORM_LOOKBACK_DAYS` to chase it: reaching the
  World Cup would take ~120 days and drag in a tournament played under other
  conditions.

**Extended-only, and unstaked.** `EXTENDED_ONLY_COMPETITIONS` holds this
competition, so its picks can never be promoted to Core: no Kelly stake, no `Stake`
embed field, out of the picks card, the running total, the bankroll, the Summary
headline and the calibration/edge/CLV reports. They are still logged, still settled,
and still posted to `nations-league` — being Extended is what keeps them visible in
the Summary tab's EXTENDED LEAGUE BREAKDOWN, which is the evidence the probation gets
reviewed on. Removing the entry is a decision, not a cleanup.

- **Enforced in ONE place**: `_select_core_picks()`, filtering candidates *before* the
  Core selection call. Filtering before is what keeps the book five deep — a pick
  demoted afterwards would already have consumed a Core slot. Everything downstream
  keys off the tier (calibration/edge/CLV all read through
  `excel_tracker._core_rows`), so do not add a second league check anywhere.
- **Zero Core picks is a normal day now.** An international break stops club football,
  so this competition can be the whole slate. `generate_picks_card([])` does not fail —
  it renders the header over empty space, which reads as "found nothing today" on a day
  the bot found plenty — so the picks card AND the Instagram card are skipped when
  `core_picks` is empty. Do not "restore" the card there.
- **But the channel must not go silent**: `_notify_no_core_picks()` posts a short note
  in the card's place, because an empty channel is indistinguishable from a failed run
  — the same ambiguity that hid three dead slates in Aug 2026. It must never look like
  `_notify_picks_failed` (no warning sign, no "Check logs"): its job is to say the run
  WORKED. It checks its own delivery for the same reason that alert does, and it has
  three true forms — unstaked picks exist (links the channels they are in), no picks at
  all ("none met the bar. Nothing failed."), and picks made but all withheld as already
  tracked ("already on the book from an earlier run"). Keep all three; collapsing them
  means the message is wrong on two days out of three.
- **The Opus shadow inherits this one constant**, deliberately: its value is
  Core-vs-Core, and otherwise production would post 0 Core on an international break
  while the shadow posted 5. It costs nothing (same single call, same caps) — unlike
  the per-competition fan-out, which stays frozen for cost reasons.

The Odds API **does** cover it — `soccer_uefa_nations_league`, active, one key for all
four tiers, no qualifying gap. 25 of 26 live fixtures matched; the one name failure
(Czechia vs the API's "Czech Republic") is fixed by `_TEAM_ALIASES`, a whole-name exact
substitution. Keep it whole-name: keyed on the entire name it cannot widen a partial
match, which is what keeps the 23 Aug 2026 Club Brugge mispricing shut. One fixture,
Albania vs Belarus, is simply not offered by the books and falls back to estimated
odds, as designed.

## Duplicate Logging Guard (13 Aug 2026)

`fetch_upcoming_matches` covers a 48-hour window, so a fixture kicking off
tomorrow is offered to Claude today **and** tomorrow. `analyse_with_claude`
dedupes `(match, bet_type)` only *within one run* (since 15 Aug 2026: inside each
competition's response, then once more across the merged list), and the sheet
writers' original guard was date-scoped — so the same bet was logged twice and one match
settled both rows, booking P&L twice.

`excel_tracker.log_to_excel` (and its batch sibling `log_picks_batch`, which shares
the same `_duplicate_skip_reason` guard and also checks rows staged earlier in the
same batch) and `opus_tracker.log_opus_pick` skip when **any unsettled row exists for
that fixture**, regardless of bet type — one fixture carries at most one open bet.
Picks are logged Core-first, so a collision resolves in Core's favour. Do not narrow this key: `(match, bet_type, pick)`
let opposite sides of one market through (Canada vs Morocco BTTS Yes then No,
3-4 Jul 2026) and `(match, bet_type)` still allowed two bet types on one
fixture, which nothing downstream treats as correlated.

A third tier value, `PICK_TIER_DUPLICATE = "Duplicate"`, marks rows excluded by
the retroactive correction. Duplicate rows are neither Core nor Extended, so
they drop out of every metric automatically — do not add them to `_core_rows`
or `_extended_rows`, and do not "clean up" the tag: it is the audit trail.

This is a **logging-level** guard on purpose: the card and the Discord embeds
both render the unfiltered `picks` list, so a repeated fixture still shows on the
card. Do not push this filter up into `analyse_with_claude` or the delivery
path.

## Google Sheets Quota — the read budget is shared and finite (1 Sep 2026)

Google allows **60 read requests per minute per service account, across the whole
spreadsheet** — football tabs, tennis tabs, the Opus tab and the usage ledger all draw on
one budget. Every read in `excel_tracker` is wrapped in `except: log.error(); return
<neutral>`, so exceeding it does not raise: it returns empty and the run continues.

That cost 128 picks over six days (20/22/26/27/28/29 Aug 2026). `calculate_kelly_stake`
read the entire Picks tab, `daily_picks_job` called it once per pick, and once the
per-league cap took slates past ~20 picks the loop drained the minute's budget — so the
`log_picks_batch` read immediately afterwards took the 429 and the whole slate went to
Discord and nowhere else. Full postmortem in PROJECT_SUMMARY.md, "Sheets quota loss".

- **Never put a full-sheet read inside a per-pick loop.** `calculate_kelly_stake` takes
  `breakdown=` for exactly this reason; read it once per run and pass it down. Any new
  per-pick enrichment that touches the sheet must be hoisted the same way. The rule is
  one read per RUN, not per pick.
- **`log_picks_batch` returns `BatchLogResult(written, skipped, failed)`, not an int.**
  `skipped` is the duplicate guard working as designed; `failed` is a **lost pick** — it
  was eligible, nothing wrote it, and nothing downstream will ever see it. Callers must
  route any non-zero `failed` through `main._notify_sheet_write_gap()`, which alerts the
  ops `usage` channel. A PARTIAL write alerts exactly as loudly as a total one: 25 of 29
  landing is not a good day, it is four picks lost. Do not collapse these three counts
  back into one number.
- **`with_sheets_retry()` re-raises when its attempts are exhausted.** It must never
  convert a permanent failure into a silent success — the caller decides what a failure
  means. Retries cover 429/5xx only; a malformed request fails fast.
- **Interval jobs in `run_all.py` are phase-shifted via `start_date` offsets.** Keep them
  apart, but never rely on it: interval phase drifts on every Railway restart, so it
  reduces collisions and cannot prevent them. Correctness has to hold without it.
- **One-off scripts must not run on import.** `_run_now.py` had no `__main__` guard, so
  `import _run_now` fired a full live picks run and posted to subscriber channels
  (1 Sep 2026). It and `_opus_restake_aug13.py` are guarded now — keep any new `_*.py`
  script the same way; importing a file must never deliver or write anything.

## Extra-Time Settlement — derive the margin, never the score (1 Sep 2026)

**The feed publishes no period scores. Do not go looking again.** Verified
exhaustively 1 Sep 2026: `football-get-match-detail` is 792 bytes of metadata
with no score at all, `football-get-match-score` gives only the final score, and
`-match-events / -statistics / -stats / -timeline / -lineups / -shotmap /
-momentum / -goals / -period / -halftime / -summary / -info / -h2h /
-player-stats / -odds / -live-matches / -list-events` **all 404**.
`status.halfs` holds period START TIMESTAMPS, never period scores.
**Correction 3 Oct 2026:** those exact names 404, but the host DOES serve match
stats and lineups under other names — `football-get-match-event-all-stats`,
`-firstHalf-stats`, `-secondhalf-stats` (corners, cards, shots, shots on target,
xG per team, per half — still no goals per half), `football-get-hometeam-lineup` /
`-awayteam-lineup` (XI, subs, `unavailable`; a non-null `lastMatch` means the XI is
the previous match's placeholder, not the confirmed one) and
`football-get-list-player` (squad with injury flags). Only the Opus shadow
uses them (stats-market settlement and `opus_stats`), never production.
`football-get-match-referee?eventid=` gives the referee NAME (no id) for
upcoming and finished matches; there is no referee-history endpoint (4 Oct 2026).

- **The 90-minute MARGIN is derivable; the 90-minute SCORE is not.** Extra time
  in a two-legged tie means the aggregate was level at 90' of the second leg, so
  `h90 - a90 = (agg_away - final_away) - (agg_home - final_home)`. That settles
  **Match Winner, Double Chance and Asian Handicap** — all pay on the margin.
  **Over/Under and BTTS stay PENDING** unless a bound closes them: the margin
  does not pin the total. Do not "finish the job" by inventing a total.
- **A bare `Draw` BET TYPE is the Match Winner draw and settles as one** (6 Sep
  2026). The prompt only offers Draw as a Match Winner *pick*, so the label is
  Claude's own — row 340 (Fiorentina vs Torino, 5 Sep 2026) carried it and
  stranded because no branch dispatched on it. `evaluate_pick` now normalises
  the label into the Match Winner branch (`_is_draw_bet_type`), so there is one
  draw rule, not two copies. It matches the whole label, never a substring:
  `Draw No Bet` is a different market — PENDING for production, settled only
  under the Opus shadow's `extended_markets` flag (see below).
- **`_regulation_goal_difference()` returning None means PENDING, always.** It
  returns None when the aggregate is missing, unparseable, below this leg's
  score for either side, or implies a margin unreachable inside the final score.
  Never settle a margin that failed those gates — a wrong margin books a real
  bet off arithmetic that did not hold.
- **`extra_time` means EXTRA TIME WAS ACTUALLY PLAYED**, read from
  `status.halfs.firstExtraHalfStarted` — not "the tie needed separating". A
  shootout straight after 90 minutes (CONMEBOL, many domestic cups) leaves the
  published score EQUAL to the 90-minute score and settles exactly for every
  market. When `halfs` is missing on a shootout, assume extra time: that costs a
  manual settlement, the other direction settles off the wrong score.
- **Reversed home/away is a LAST RESORT.** Exhaust the correct orientation
  across every candidate date first. Both orientations are real fixtures in a
  two-legged tie, so a greedy reversed match settles against the wrong leg.
- **Fixture matching scores candidates and rejects other squads of the same
  club** (8 Sep 2026). The feed lists youth, reserve, B and women's games with
  the club name intact — `FC Porto U19 vs Manchester City U19` sat in the 8 Sep
  bucket while the senior fixture sat in the 9 Sep bucket — and plain
  containment took the youth game, so row 357 alerted as "no settlement rule
  matched bet type 'Match Winner'" off a 3-1 the senior sides never played.
  `_side_score` now scores each side (exact beats containment) and returns 0
  when the words left over after removing the shorter name mark another squad
  (`_SQUAD_QUALIFIER`: U19, II, B, W, Women, Castilla, Jong …); both date
  buckets are searched as one pool so the best fixture wins wherever it sits;
  two different fixtures tied at the top are refused with a warning. A Match
  Winner pick that names neither side of the matched fixture is PENDING with a
  reason that names that fixture — never the generic "no settlement rule"
  line, which sent this fix hunting in the wrong branch.
- **`_normalise_team()` folds case, diacritics and whitespace — nothing else.**
  `ø æ å ð þ đ ł ß œ ı` need explicit transliteration because NFKD does not
  decompose them. Do not extend it to punctuation: looser matching starts
  hitting genuinely different clubs, and a wrong fixture settles a real bet off
  someone else's result.
- **One normaliser, everywhere a team name is compared** (17 Nov 2026): it lives
  in `feed_names.normalise_team` (`auto_results._normalise_team` is an alias).
  The fixture search, `_match_winner_sides` and both duplicate guards
  (`feed_names.same_fixture`) all go through it. A new comparison of team or
  match names must too — raw-string comparison left row 579 unsettled and let
  rows 559/578 (Lech Poznań / Lech Poznan) book one bet twice.

Details, the validation set and the audit history in PROJECT_SUMMARY.md,
"Extra-time settlement" and "Fixture name matching".

## Market recognition — never settle a market on the wrong figure (4 Oct 2026)

`evaluate_pick` dispatches on substrings of the bet type, so until 4 Oct 2026 a
market it had no rule for fell into one sharing a word: `Corners Over 9.5`,
`Over 4.5 Cards` and `Shots on Target Over 8.5` settled on GOALS, `Team Total
Goals / Arsenal Over 1.5` on the MATCH total, `Match Winner / Arsenal Win to Nil`
as a plain win, and `Over/Under / Over 1.5 Goals` against a defaulted 2.5 line.
An audit of all 734 settled rows (Picks both tiers + Opus tab) that day found
none actually settled that way, so no row was corrected.

- **`classify_market()` runs before any substring dispatch** and is shared by
  `evaluate_pick`, `_pending_reason` and the shadow's Core filter. Stat and
  half-time markets (`stat`, `half`) and totals naming something other than the
  match or one side (`unknown_total`) are PENDING for every caller, with a
  reason that names the market. Whole words only — `Cardiff` is not a cards bet.
- **A goals line is never assumed.** `_total_line()` reads the pick AND the bet
  type with team names cut out (so `Schalke 04` is not a line); no line, or two
  different lines, is PENDING. Well-formed `Over 2.5 Goals` rows settle exactly
  as before.
- **`extended_markets=True` is passed ONLY by `opus_shadow.run_opus_auto_results`.**
  It lets Draw No Bet, team totals and win to nil settle (90-minute markets; a
  full-time scope is refused; after extra time they settle only on what the
  derived margin and `_goal_range_90` make certain). Production's default is
  False, so for Sonnet those stay PENDING — do not set it on the football path
  without first offering the markets in the production prompt.
- **Opus shadow extras** (`OPUS_EXTENDED_MARKETS`): an addendum appended to a COPY
  of `main.SYSTEM_PROMPT` offers DNB, Over/Under 1.5 and 3.5, team totals and win
  to nil. `is_extended_market()` tags those picks `Extended market` in the Opus
  tab's last column (`Market Tag`) and the embed, bars them from Core (Core is the
  Sonnet comparison, and Sonnet is not offered them) and skips their market-odds
  enrichment, because `_match_market_odds` would price `Arsenal Over 1.5` off the
  MATCH 1.5 line. Any Opus total on a line other than 2.5 counts as extended.
- **Corners, cards and shots on target (Opus only, 4 Oct 2026)** settle from the
  match-stats endpoints via `fetch_match_stats` / `_stat_market_verdict` — never
  from the score — and only under `extended_markets`. Production still returns
  PENDING without fetching anything. Only full-match over/unders (match or one
  side) on those three stats; total shots, booking points, yellow-only, half,
  handicap and "most" markets are PENDING. Rules verified on real matches:
  * **Settle only `STATS_SETTLE_AFTER_KICKOFF_MIN` = 165 min after kickoff**
    (+35 if extra time). Stats are live and kept changing up to +20 min after
    full time in a 4-match poll; before the delay the row counts as not finished,
    so no PENDING alert fires.
  * **Extra time:** first-half + second-half stats exclude it (7 of 7 matches),
    so the halves are the 90-minute figure. No half split → PENDING, never the
    full figure.
  * **Second yellow:** the feed books it as ONE red, ZERO yellows. Cards are
    therefore `yellow + red + secondYellow lineup events` — one yellow plus one
    red, the rule the Opus prompt states. A red card with unreadable lineups, or a
    second yellow when a dismissal came in extra time, is PENDING.
  * **Partial data is PENDING** with a reason naming the missing figure.
  No price is attached to them, so they run on Opus's estimated odds. Verified
  4 Oct 2026 on the event-odds endpoint (all regions): corners totals exist on
  2-6 books per big-league fixture, almost all US/AU (betrivers, ballybet,
  unibet, tabtouch, betparx; leovegas is the only EU one, on 2 of 10); NO cards
  market and NO team shots-on-target market at any book (player SOT props only).
  The bot's own call (`eu`, h2h/totals/spreads) sees none of it. Not built on.
- **"Estimated odds" rows carry no P&L** (Opus only, 4 Oct 2026). Every stats
  pick (`opus_tracker.is_estimated_odds_pick` = `classify_market == "stat"`) is
  tagged `Extended market · Estimated odds`, settles to a Result with a BLANK
  Profit/Loss, and is skipped by the running total, the SIM bankroll and both
  breakdowns; `recalculate_opus_running_totals` re-blanks/re-tags any that slip
  through. Hit rate per (stat, scope, side, line) lives on its own tab,
  `Opus Stats Markets`, rebuilt by `finalize_opus_sheet`. Lift this only when a
  real price is attached.
- **Pre-match stat averages, Opus only** (`opus_stats.py`, `OPUS_STAT_AVERAGES`,
  4 Oct 2026): per side, last 10 finished matches, corners / cards / shots on
  target for and against, 90-minute figures read through the SAME
  `fetch_match_stats` + `extra_time_played` rules settlement uses, merged into
  the shadow's payload copies as `home_stats_last10` / `away_stats_last10` with
  an addendum to the shadow's prompt copy. Fewer than 5 complete matches → a
  sentence saying so, never an average. Cached by match id in memory and in the
  gitignored `opus_stats_cache.json`; a cold run is ~600-800 paced RapidAPI
  calls (~20-30 min, after production has delivered). `main.py` is untouched.
- **Referee cards table, Opus only** (`opus_referees.py`, `OPUS_REFEREE_CARDS`,
  4 Oct 2026): every finished match since `SEASON_START` (1 Jul 2026) in the
  tracked competitions, with its referee (`football-get-match-referee`: name +
  country, no id) joined to the 90-minute card total from `opus_stats` (same
  second-yellow rule as settlement). **Stored in the Sheet, not on disk** —
  `Opus Referee Cards` (one row per match, incl. blank referee / incomplete
  stats so nothing is refetched) and `Opus Referee Meta` (scanned days, resolved
  rotating leagueIds) — because Railway's disk is wiped each deploy and a re-walk
  costs ~2,000 RapidAPI calls. Each shadow run adds the new days, then fetches
  each fixture's referee. Opus gets his cards/match + match count only when he
  is named, has a country, has 5+ complete matches under the EXACT
  (name, country) key, and `football-players-search` shows no second referee
  with that name + country code; anything else, including a failed search, is
  `referee unknown`. Pinned by `tests/test_opus_referees.py`.
  * **Two windows (14 Oct 2026).** Current season (`SEASON_START`, every tracked
    competition) is updated by each shadow run. History — `HISTORY_START`
    (1 Jul 2025) to `SEASON_START`, `HISTORY_COMPETITIONS` only (the five
    leagues + Jupiler, never UEFA or Nations League) — is filled ONLY by
    `run_all.referee_backfill_job` (23:15 UTC, `nightly_backfill`, at most
    `NIGHTLY_CALL_CAP` = 600 calls a night). A shadow run must never walk
    history: that would spend last season's quota on a picks day.
  * **30% quota floor, fail closed.** Every fetch in the module asks
    `QuotaGuard`, which reads remaining quota from the plan's own
    `X-RateLimit-Requests-*` headers (recorded passively by
    `auto_results._rapid_get` → `rapid_quota()`; a reading older than 120 s is
    re-read live, 1 call) and refuses any fetch that could take the football
    plan under 30% of its monthly limit. No reading = no fetching. A stop
    flushes what it has and leaves the day open for the next night; under the
    floor the shadow's fixtures read `referee unknown` without a lookup. The
    30% is the user's rule (14 Oct 2026) — do not lower it.
  * **In history only Jupiler needs a leagueId lookup** (the big five are in
    `LEAGUES`), so only blocks sharing a stored Jupiler club are resolved;
    keying on every stored club would resolve the home league of every UEFA
    qualifier entrant at ~1 call each.
  * `run_all` loads both tabs at startup (`_load_referee_table`, shadow-gated,
    non-fatal), so a broken tab shows in the deploy log, not at 12:00. It runs
    on a daemon thread AFTER `scheduler.start()` — never awaited before it:
    gspread sets no request timeout, so an awaited load that hung would stop
    every production job from starting. `tests/test_run_all_startup.py` pins
    both the raising and the hung case (the hung one fails on the awaited form).
  * `_note_quota` must never raise: it sits inside `_rapid_get`'s try, so a
    raise would not crash anything — it would turn a good stats response into
    `None` and leave the row unsettled. `test_markets.QuotaHeadersNeverBreakSettlement`
    runs settlement with missing / empty / garbage headers through the real helper.
- Pinned by `tests/test_markets.py`, including that production's prompts carry
  no extra markets and the flag's default is False.

## Feed team names — read through `feed_names.py`, never `["longName"]` (4 Nov 2026)

Between 13:06 and 13:45 UTC on 3 Nov 2026 `football-get-matches-by-date` dropped
`home.longName` / `away.longName` from EVERY match; the same string now sits in
`name` (118/118 sides verified against the referee tab's stored longNames), with
an optional shorter `shortName`. Direct `["longName"]` reads killed every
settlement poll for ~21 h and the whole 4 Nov slate, and nothing alerted.

- **Read names only via `feed_names.team_name` / `match_names`** (`longName` →
  `name` → `shortName`). Never subscript a name field, and never `.get("longName")`
  either — that degraded silently (empty form rows, Nations League discovery
  ranking scored 0.00) where the subscript at least crashed.
- **A nameless match costs that match, never the run.** `partition_fixtures` drops
  it via `named_matches` and `_find_api_match` skips it, each logged once per
  match id. A feed where ALL matches are nameless logs at ERROR — it must never
  read as a quiet "no fixtures today".
- **Do not put `shortName` ahead of `name`.** It is a different, shorter string;
  every exact-name table and every match string already in the Sheet was built
  from the full name.
- **A crashed job alerts `usage`** via `usage_tracker.alert_job_failure` (deduped
  per day per job): the picks job (`football-picks`: any escaping exception, or a
  fixtures-fetch failure), `live_results_check` (`football-results`), and since
  5 Nov 2026 the Opus shadow step of the picks run (`opus-shadow-picks`, in
  `main._run_opus_shadow`), `opus_shadow_results_check` (`opus-shadow-results`)
  and `tennis_live_results_check` (`tennis-results`). The Opus and tennis jobs
  stay non-fatal — the alert is added, nothing else changes. A new scheduled job
  gets the same alert in its `except`. A picks-job crash BEFORE delivery starts also
  sends the scrubbed picks-failed alert to `picks-cards`; after
  `progress["delivering"]` it must not, because some picks may already be out.
- Pinned by `tests/test_feed_names.py`, built on the verbatim new feed shape.

## Feed status and league ids: `feed_status.py` and the 30 Nov 2026 namespace

By 01:06 UTC on 30 Nov 2026 the by-date feed changed again, and in two ways.
Every football settlement poll and the 12:00 slate died on `AttributeError: 'str'
object has no attribute 'get'`. Postmortem: PROJECT_SUMMARY.md, "Feed status became a
string and league ids moved".

- **`status` is a STRING now** (`Ended`, `After ET`, `After Penalties`, `Scheduled`,
  `1st Half`, `Halftime`, `2nd Half`, `Postponed`, and `Just Ended` for ~30 min after
  the whistle, which is NOT finished because it does not say FT vs AET vs pens), next to a numeric `statusId` and
  `timeTS` (epoch ms). Read it ONLY through `feed_status.match_status(match)`, which
  returns the old dict for either shape (`utcTime` from `timeTS`, `reason`/`halfs`
  from the string). Never `match["status"].get(...)`. An unreadable status makes
  that ONE match not-upcoming / not-finished, logged once per match id.
- **`statusId` 4 is not "finished".** `Postponed` carries it with a 0-0 score. Only
  the explicit finished strings count. Do not "simplify" this to the id.
- **The aggregate is gone** (`aggregatedStr`, `halfs`, `reason`, and no other
  endpoint has it: `match-score` fails, and `match-detail` says finished=true for
  unplayed games). After extra time, a single match can no longer be told from a
  second leg, so `aggregate_known=False` turns off the "single match, so the
  margin is 0" rule. Margin markets on an ET/penalties finish stay PENDING with a
  reason that says so. Never restore the single-match assumption without a real
  tie-format source: it would settle a second leg as a 90-minute draw.
- **leagueIds are a new namespace.** Premier League 7, LaLiga 11, Serie A 17,
  Bundesliga 25, Ligue 1 35, UEFA Champions League 572, UEFA Europa League 573,
  UEFA Conference League 7685, UEFA Nations League 7016 (ONE id for every tier and
  group). Each was read off `match-detail`'s `leagueName`, resolves to itself, and
  was checked against ESPN's per-league schedules on 1 Dec 2026 (every match
  present). The old 42 is now Israel's Premier League and 73 is Liga Portugal. Kept,
  they bucketed Israeli and Portuguese league matches as UCL/UEL picks (caught in the
  recovery dry run, nothing published). Every old-namespace number was removed from
  `FEED_LEAGUE_IDS`/`PARENT_RESOLVED_IDS`. Discovery accepts an id by parent OR by
  `leagueName` (`COMPETITION_NAME_MARKERS`, full 'Country, League' names). From
  30 Nov to 1 Dec parent-only matching left the Conference and Nations Leagues dark.
  Verify a new id by its `leagueName` before adding it. A bare id is never proof.
- **The by-date feed is a fixed ~50-match subset of each date** (the same subset on
  every call; paging, timezone and league params are all ignored). EVERY
  league-scoped endpoint answers empty: `all-matches-by-league`, `league-detail`,
  `list-all-team`, and `matches-by-date-and-league` (it returns the date list). So
  there is no per-league route. Measured 1 Dec 2026 vs ESPN for 24-30 Nov: big five
  + UCL/UEL/UECL 102 of 102 present, **Belgian Pro League 0 of 9**, and no Belgian
  league match on any date 12 Nov-11 Dec. Jupiler therefore has no feed id at all.
- **Odds API fixture fallback (`odds_fixtures.py`, 1 Dec 2026).** `main.fixture_pool()`
  = `partition_fixtures()` plus, for a LEAGUE competition with ZERO feed fixtures in
  the window (Jupiler, or any of the big five should it vanish), fixtures from the
  Odds API `/events` list (free). It never adds to a competition the feed has, so one
  match can never be picked twice under two spellings. These fixtures have no ids,
  so no form, no H2H and no Opus stat averages, each logged at WARNING. A row the feed
  cannot find settles from Odds API `/scores?daysFrom=3` (2 credits, only from
  kickoff+115 min to 3 days, cached 25 min) via `auto_results._odds_api_result`.
  It is for leagues only, because `/scores` has no ET/penalty flag. Never add a cup
  or a UEFA competition to `FALLBACK_SPORT_KEYS`. Live callers use `fixture_pool()`.
  Tests call `partition_fixtures()`, which stays offline.
- **Stats/lineups/referee (Opus only).** `match-event-all-stats` is a flat list
  (`name`, `competitorId` = the feed's team id, `value`). `_parse_stats` needs the
  match's home/away ids (`fetch_match_stats(..., home_id=, away_id=)`). The half-stats
  endpoints and `match-referee` answer "failed", and `lineup` is a list. The Opus gate:
  cards OFF, `OPUS_REFEREE_CARDS = False` (the nightly referee batch is off with it),
  and corners/SOT need a real average on both sides (`opus_shadow._stat_pick_refusal`).
- Pinned by `tests/test_feed_status.py` (verbatim 30 Nov matches) and
  `tests/test_odds_fixtures.py` (1 Dec: new ids, the fallback, flat stats, the Opus gate).

## Settlement regression tests (8 Sep 2026)

`tests/test_settlement.py` pins `evaluate_pick` (a plain Match Winner pick in
every form, the Draw fold, extra time, two-legged margins), `_find_api_match`
(senior beats youth, exact beats containment, ambiguity refuses) and the
PENDING reason, plus `run_auto_results` end to end on row 357 with the feed
stubbed. `tests/test_staking.py` pins Kelly sizing (exact €0 below break-even,
the 5% and 15% caps, the market-odds basis, the club-only sample).
`tests/test_leagues.py` pins how a competition is registered and, above all, the
discovery RANKING that decides whether a small competition is ever found at all —
each ordering test carries the negative control that fails without the mechanism.
It also pins the Odds API name aliases. `tests/test_markets.py` pins market
recognition (line from the pick, stat markets PENDING) and the Opus-only extra
markets with their extra-time rules. `tests/test_opus_stats.py` pins the
shadow's stat averages (90-minute figures, the 5-match floor, the match-id
cache, production prompts untouched) and the estimated-odds P&L exclusion.
`tests/test_calibration.py` pins CLV: it is measured from the PRICE PAID
(`Market Odds`, else the `Market Prob %`-derived price, else the estimate —
never the estimate when a market price exists; until 22 Oct 2026 it used the
estimate on every row, +1.35% vs +0.27% on the same sheet), reported All Core
beside Club only, with the below-300 warning kept.
`tests/test_odds_api_alerts.py` pins the Odds API failure handling: account-level
codes alert once a day, self-healing failures never alert, and no log line or
alert carries the key. Its base class fails any HTTP call a test did not stub.
Pure — no network, no Sheets, no Discord. Run from `football-bot/`:

```
python -m unittest discover -s tests -t . -v
```

The workspace hook `.claude/hooks/run_settlement_tests.py` runs it after every
Edit/Write to a football-bot `.py` file and blocks with the failure output, so
a change to the Match Winner branch or the matcher cannot break the most common
bet type unnoticed. Since 18 Dec 2026 that includes `tennis_*.py` (they were
skipped while no tennis tests existed; `tests/test_tennis.py` covers them now),
and the hook runs by the full interpreter path, because bare `python` here is the
Microsoft Store stub, so before that date the hook never actually ran. There is no CI and Railway never runs tests: keep the suite
green before pushing, and extend it whenever a settlement rule changes.

## Kelly Staking — shrunk, bucketed, capped (8 Sep 2026)

Stakes are advice on the Core embed only; the sheet's flat-unit P&L is untouched.
The first slate sized this way is 9 Sep 2026 — the real-money stake series changes
there, the tracked series does not. Details and the stake table in
PROJECT_SUMMARY.md, "Kelly Criterion staking".

- **`REAL_BANKROLL` is a MANUAL constant** (€3,500 since 8 Sep 2026). Nothing reads
  the bookmaker balance. When it changes, change the constant; both caps derive
  from it.
- **Club football only.** `is_club_football()` drops World Cup, friendlies and any
  international label, plus blank leagues. Do not size club bets on tournament data.
- **Odds bucket is the ONLY sizing dimension.** No bet-type layer — it was computed,
  gives identical stakes today, and is deferred until club data supports it. Do not
  add it back without re-running the table in PROJECT_SUMMARY.md.
- **Shrink with `n/(n+KELLY_SHRINK_K)` toward the club overall, and a bucket that
  cannot clear break-even after shrinking returns EXACTLY 0.0.** Not a token
  stake, not the flat unit. About 29% of Core picks skip under today's sample;
  that is the intended outcome, not a regression.
- **Size on the price that will be paid**: `kelly_odds_for_pick()` — market odds
  when matched, else the estimate. Never size on the estimate when a market price
  exists.
- **Half-Kelly, 5% per pick, 15% per run, Core only.** `apply_daily_stake_cap()`
  runs once per slate AFTER every Core stake is computed, and scales them together.
  Do not raise either cap; do not give Extended picks a stake.
- **Flat `UNIT_STAKE` is a safety, not a rule**: only when fewer than
  `KELLY_MIN_CLUB_SAMPLE` club Core picks exist in total, or the Sheets read failed.
- **One Sheets read per run**: `get_kelly_breakdown()` once, then
  `calculate_kelly_stake(odds, breakdown, bet_type=…)` per pick. A per-pick read
  lost six slates in Aug 2026.
- `tests/test_staking.py` pins all of the above; keep it green.

## Odds Matching — rank candidates, never take the first (1 Sep 2026)

Stripping noise words can delete the ONLY word telling two clubs apart.
`_normalize_team("Club Brugge")` returns bare `"brugge"`, a substring of
`"cercle brugge ksv"` — and `_match_market_odds` used to return the first substring
hit, so a 1.26 favourite was priced and paid at the underdog's 8.98. That single row
carried 7.72 units of phantom P&L, a fifth of reported Core P&L, and doubled the
headline positive-edge ROI. Postmortem in PROJECT_SUMMARY.md, "Odds matched to the
wrong team".

- **Never pick a team by first match.** `_team_match` is a permissive RECALL filter —
  it says which candidates are worth scoring, never which one wins. Anything choosing
  between candidates must go through `_best_team_match`, which ranks by
  `_team_similarity` and requires the winner to beat the runner-up by
  `TEAM_MATCH_MARGIN`. That covers the h2h branch, the Asian Handicap branch and
  `_find_odds_event`; a new market branch must use it too. **Every event lookup
  goes through `_find_odds_event`**, including `closing_odds.py`. Until 16 Nov
  2026 it ran `next()` over `_team_match`, so for a Club Brugge vs Cercle Brugge
  pick the return fixture passed on both sides and won whenever it was listed
  first. That would have written the wrong closing price into CLV. An audit of
  451 rows with both prices found no sign it ever fired. Pinned by
  `tests/test_closing_odds.py`, whose negative control fails on the first-match
  code.
- **Ambiguity returns None, and None is correct.** The pick then falls back to the
  estimated price. No market price costs a little accuracy; the WRONG market price
  pays a favourite at the underdog's odds and books it into P&L, CLV and the edge
  report.
- **`_team_similarity` is token-dominant on purpose.** Noise words are down-weighted
  (0.3), not deleted; character similarity is discounted (0.8) and is only a fallback
  for spelling divergence. "Club Brugge" and "Cercle Brugge" are ~76% identical as
  strings — spelling must never outvote tokens. Do not reintroduce a containment
  bonus: it was tried and scored the WRONG candidate at 0.76, leaving a 0.11 gap.
- **The payout invariant proves self-consistency, not correctness.**
  `settlement_pnl_mismatch` catches a P&L that cannot follow from the row's result and
  price. It did NOT and could not catch this bug — 8.98 in, +7.98 out is consistent.
  The check that catches it is `_flag_suspicious_market_odds`, comparing the matched
  price against the model's own estimate. Keep both; they cover different failures.
- **`SUSPICIOUS_ODDS_RATIO = 3.0` is calibrated, not guessed.** Median divergence
  across the full history is 1.15x, p90 1.37x, largest legitimate 2.05x, the bug
  5.79x. Re-measure before moving it — a threshold that fires on real value picks
  trains the reader to ignore the channel.
- **Anything published beside a P&L must be the SETTLEMENT price.** The only outward
  sign of this bug for a week was a weekly summary line reading "@ 1.55 (+7.98
  units)". Rows carry `settle_odds`; use it, not the `Odds` estimate.
- **Pre-9-Aug-2026 rows breach the payout invariant by design** — settlement paid the
  estimate then, and `market_odds_from_row` reconstructs a price from `Market Prob %`
  for rows with no `Market Odds` cell. 14 such rows exist, all 4-11 Jul 2026, worth
  +0.30 units. They are correct as settled; do not "fix" them, and do not widen the
  invariant to sweep the whole sheet or it will alert on them every day.

## API Failure Visibility — the `usage` channel (18 Aug 2026)

`usage_tracker` owns the ops view of API health, separately from the
subscriber-facing picks-failed alert:

- **Immediate alert.** `alert_anthropic_failure(job, exc, model)` posts to the
  `usage` Discord channel when a call fails with an exhausted credit balance,
  carrying the verbatim error and the job that failed. Wired into every
  Anthropic failure path (`football-picks`, `football-core-select`,
  `tennis-picks`, `opus-shadow`). **Deduped per day**: a slate where all ten
  competitions fail posts ONE alert, not ten — do not remove that guard, an
  alert channel that cries wolf gets muted and then the next outage is silent
  again. Only credit-balance failures alert; a 429/529/network blip is recorded
  but not announced, because those self-heal and the picks-failed alert already
  covers a whole-slate loss.
- **`usage` is an OPS channel, so the alert is NOT scrubbed.** The raw error
  including vendor and model names goes out verbatim — that is the opposite of
  the picks-failed alert's rule (`main._scrub_model_names`), and deliberately so:
  the reader here is the operator, who needs the exact message.
- **Status line in the daily summary.** `build_daily_summary()` opens with the
  last Anthropic call's outcome and, when it failed, the age of the last
  *successful* call. A dead account otherwise produces no usage rows at all,
  which reads exactly like a quiet day with no fixtures — this line is what
  separates "nothing to do" from "nothing works", and is the backstop for the
  alert being missed.
- **Failures live in their own `API Failures` tab**, never the `API Usage` cost
  ledger. Every reader of that ledger counts rows as calls and sums the cost
  column; a zero-cost failure row would inflate the call count and dilute the
  per-job figures.
- **The Odds API alerts too (16 Nov 2026).** `usage_tracker.note_odds_api_failure(job,
  resp=|exc=)` is the ONE handler for a failed Odds API call. It is wired into
  `main._fetch_odds_events` (jobs `football-picks`, `closing-odds`, `opus-shadow`)
  and `fetch_odds_quota` (`odds-quota-check`: the daily summary and the hard stop).
  It alerts `usage` once a day on an account-level `error_code`: `MISSING_KEY`,
  `INVALID_KEY`, `DEACTIVATED_KEY`, `OUT_OF_USAGE_CREDITS`, or a 401 whose body
  cannot be read. It never alerts on a 429 `EXCEEDED_FREQ_LIMIT`, a 5xx or a
  timeout, because those self-heal. The daily summary names the code (`🛑 KEY
  REJECTED`) instead of `_quota unavailable_`, which now means a network failure
  only. Why: the key was DEACTIVATED from ~10 to 16 Nov 2026 and every pick fell
  back to its estimate, with no closing odds, for five days. The fallback is
  silent by design, so the alert is the only thing that can say it happened.
  **Odds API failures never go to the API Failures tab**: `anthropic_status()`
  reads every row there as an Anthropic failure. Pinned by
  `tests/test_odds_api_alerts.py`.

**Credit balance is not retrievable programmatically — do not add it.** Checked
against the live docs 18 Aug 2026: the Admin API has no balance endpoint, and
the Usage & Cost API (`/v1/organizations/cost_report`) reports *spend incurred*,
not *credit remaining*. It also needs a separate Admin API key
(`sk-ant-admin01-...`) and is unavailable to individual accounts entirely.
Remaining balance is Console-only (platform.claude.com/settings/billing). Never
put an estimated or inferred balance figure in the summary — a wrong number
there is worse than no number, because it would be trusted.

## Working Rules

- Load `.env` via `from env_loader import load_env; load_env()` — never call
  `dotenv.load_dotenv()` directly. `load_env()` guards against the UTF-8 BOM
  issue that silently broke the first .env variable on 10 Jul 2026, and since
  19 Jul 2026 it also silently rewrites `.env` without the BOM when one is
  found (VS Code kept re-adding it on save). Claude Code hooks in the
  workspace `.claude/settings.json` do the same fix at session start and
  after every Edit/Write, so a BOM in `.env` never needs manual attention.

- **Never let a credential reach the logs.** `httpx` logs the full request URL at
  INFO, so any SDK that puts a secret in the URL leaks it into Railway's log
  stream — `python-telegram-bot` did exactly that with its bot token (5 plaintext
  copies before 18 Aug 2026). `httpx`/`httpcore` are pinned to WARNING in both
  `main.py` and `tennis_main.py` (the standalone entry point that never imports
  `main`). The Anthropic SDK is httpx-backed but sends its key as a header.
  **`requests` is not URL-safe either** (corrected 16 Nov 2026). The Odds API
  key travels as `?apiKey=` in the URL. Every `requests` HTTPError and
  ConnectionError message embeds that URL, and urllib3 logs the request line at
  DEBUG. A failed quota check put 34 plaintext copies of the key into Railway's
  logs. Never log `str(exc)` or `resp.url` for an Odds API call: go through
  `usage_tracker.describe_odds_api_failure` / `note_odds_api_failure` (status +
  error_code, or the exception type). `urllib3` is pinned to WARNING beside
  httpx. Re-check this whenever an SDK, or an API that takes its key in the URL,
  is added.

- Always commit and push after completing any code change — never leave changes uncommitted at the end of a task.
- When a shipped change affects a Roadmap area in `PROJECT_SUMMARY.md`, update that area's completion percentage in the same commit.

- **Keep `tools/claude-workspace/` in step with the workspace setup.**
  `D:\AI simpabo\` is not under git, so that folder is the only versioned copy
  of the workspace `CLAUDE.md`, `.claude\settings.json` and `.claude\hooks\*.py`.
  Whenever you edit anything in `D:\AI simpabo\.claude\` or the workspace
  `CLAUDE.md`, copy the live files back into `tools/claude-workspace/` as part of
  the same change, then commit and push them (the copy commands are under
  "Keeping this current" in its `README.md`). A new hook script also gets a row
  in that README's table, and a deleted one is deleted from the snapshot. Not
  snapshotted, by design: `settings.local.json` (local permissions),
  `__pycache__/`, and `.claude\skills\` (archived in `Claude Skills Albert Olgaard/`).
