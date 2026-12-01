"""
opus_shadow.py — Claude Opus 5 shadow experiment for the football pipeline.

Runs the production Sonnet pipeline's OWN enriched fixture pool through
`claude-opus-5`. Same fixtures, same form and H2H context, same SYSTEM_PROMPT
(plus, since 4 Oct 2026, a shadow-only extra-markets addendum — see
OPUS_EXTENDED_MARKETS), same 10-pick ranked format and Core/Extended tiers, same never-pad rule —
nothing is re-fetched from RapidAPI, so the comparison is clean and the
fixture-side API cost is exactly zero.

Since 15 Aug 2026 the shadow is one call over the WHOLE slate while production
is one call per competition, so the harness is no longer identical — what stays
comparable is the question both models answer from the same pool: which are the
best 5 bets here. See OPUS_MAX_PICKS_PER_RUN for why the shadow was not fanned
out with it.

Design mirrors the Fable 5 shadow (12-18 Jul 2026, removed 19 Jul in 35846c9),
which is why the generic hooks it left behind — `run_auto_results`'s
pending_source/row_writer/finalizer and `calibration`'s `ws_getter` — are used
rather than a second evaluation engine.

ISOLATION (the experiment is worthless without it):
  * Picks land only in the 'Opus Shadow Picks' tab (`opus_tracker`).
  * calibration.py's three reports read `excel_tracker._picks_ws` by default and
    are never pointed here, so Opus rows cannot reach calibration, edge or CLV.
  * Nothing here writes the football Picks or Summary tabs, or any Core metric.
  * Every entry point is wrapped so a failure can only ever cost the shadow —
    the production Sonnet picks have already been logged and delivered by the
    time this runs.

COST (measured 13 Aug 2026 on the live 38-fixture slate, not estimated):
Opus 5 is $5 / input MTok and $25 / output MTok, and runs ADAPTIVE THINKING BY
DEFAULT with thinking billed as output — which is ~79% of the cost. Measured
per run: 6,010 in / 1,413 out = $0.065 at effort 'low', / 2,440 = $0.091 at
'medium', / 4,441 = $0.141 at 'high'. `high` is the API default and what this
runs at: throttling the shadow would understate Opus and make the comparison
misleading. That is ~$4.29/month.

Odds: Opus picks different fixtures than Sonnet, so it needs its own market
prices. `enrich_picks_with_real_odds` bills one /odds call (3 units) per unique
fixture, so the shadow adds up to 30 units/day — ~912/month against the
20,000/month tier (4.6%). No closing-odds polling is done for the shadow, so
its CLV column stays empty and football's CLV budget is untouched.

Run manually:  python opus_shadow.py --now   (analyse + deliver, live)
               python opus_shadow.py --dry-run
"""
from __future__ import annotations

import json
import logging
import os

log = logging.getLogger(__name__)

OPUS_MODEL = "claude-opus-5"

# Adaptive thinking is on by default on Opus 5, and max_tokens caps thinking
# PLUS response text together — production's 2048 would truncate mid-answer.
# Measured worst case at effort 'high' was 4,441 output tokens; 16000 leaves
# headroom without being an open cheque.
OPUS_MAX_TOKENS = 16000

# The API default. See the cost note above for why the shadow is not throttled.
OPUS_EFFORT = "high"

# The shadow's own caps, owned here since 15 Aug 2026. Production moved that day
# from ONE call over the whole slate capped at 10 picks to one call PER
# COMPETITION capped at 10 each, and the shadow deliberately did NOT follow:
#
#   * Cost. Opus 5 at $5/$25 with adaptive thinking is ~5x Sonnet per token.
#     Fanning the shadow out per league would have taken it from ~$4.29/month to
#     roughly $17-25/month for a side experiment — a decision to take
#     deliberately, not to inherit from a production constant.
#   * Comparability. What the shadow is for is Core: 5 bets from this slate,
#     Opus's versus Sonnet's. Both models still answer that same question from
#     the same enriched pool, and the shadow keeps the exact prompt production
#     used until 14 Aug (main.SYSTEM_PROMPT, unchanged and byte-identical).
#
# So these are frozen numbers, not a copy of main's — main.MAX_PICKS_PER_LEAGUE
# is per competition and means something different. To make the shadow mirror
# production, fan out here on purpose and re-cost it first.
OPUS_MAX_PICKS_PER_RUN = 10
OPUS_CORE_PICKS_PER_RUN = 5

# Discord channel key. Also the master gate: while this key is absent from
# DISCORD_CHANNELS_JSON the entire experiment is inert — no model call (so no
# cost), no sheet writes, no Odds API usage. Turning it on or off is a pure
# config change, on Railway and locally.
OPUS_CHANNEL = "opus-shadow"

# Extra markets, Opus shadow ONLY (4 Oct 2026): Draw No Bet, Over/Under 1.5 and
# 3.5, team total goals, win to nil, and corners / cards / shots on target
# over/unders. One switch drives all three halves —
# the prompt addendum below, the market tag + Core exclusion at generation, and
# `extended_markets=True` at settlement, which is the only path that lets
# auto_results.evaluate_pick settle DNB / team totals / win to nil. Production
# never passes that flag and its prompt is untouched, so Sonnet is unchanged.
#
# These picks are tagged 'Extended market' on the tab and are never Core: Core
# is the Opus-vs-Sonnet comparison, and Sonnet is not offered these markets.
# They also skip market-odds enrichment — main._match_market_odds would read
# 'Arsenal Over 1.5' as the MATCH 1.5 line and attach the wrong price.
#
# Corners, cards and shots on target joined the set the same day: settled from
# the feed's match-stats endpoints (auto_results.fetch_match_stats), never from
# the score, and only once STATS_SETTLE_AFTER_KICKOFF_MIN has passed. No
# bookmaker price exists for them on The Odds API, so they run on Opus's odds.
# Cost: the addendum measured 804 input tokens (count_tokens, 4 Oct 2026),
# ~$0.004 per run. Settlement adds 1-5 RapidAPI calls per settled stats pick.
OPUS_EXTENDED_MARKETS = True
OPUS_MARKET_TAG = "Extended market"

# Corners / cards / shots on target carry no bookmaker price on the bot's Odds
# API feed (4 Oct 2026), so the odds on those rows are Opus's own estimate. They
# are tagged so on the tab and the embed, and opus_tracker keeps them out of
# every Opus P&L total — they report hit rate and the line picked only. Lift
# this only once a real price is attached to them.
OPUS_ESTIMATED_ODDS_TAG = f"{OPUS_MARKET_TAG} · Estimated odds"

# Pre-match stat averages (opus_stats, 4 Oct 2026): each side's last 10 matches,
# corners / cards / shots on target for and against, 90-minute figures only, fed
# to Opus on every fixture. Shadow only — the production payload and prompt are
# untouched. Measured cost on the 19 Sep slate: ~+9,800 input tokens per run
# (~$0.05) at 5 matches per team; see opus_stats for the RapidAPI side.
OPUS_STAT_AVERAGES = True

_OPUS_STAT_AVERAGES_PROMPT = """

TEAM STAT AVERAGES: every fixture carries "home_stats_last10" and "away_stats_last10" — that team's
per-match averages over its last 10 finished matches (all competitions, home and away), 90 minutes only
(extra time excluded), counting only matches whose corners, cards and shots on target are all known.
"_for" is the team's own figure, "_against" its opponents'. Cards count each yellow 1 and each red 1, a
second-yellow dismissal 2 — the same rule as the cards market. "matches_averaged" says how many matches
the average rests on. When the value is a sentence starting INSUFFICIENT DATA or UNAVAILABLE there is no
reliable average for that team: do not invent one, and do NOT recommend a corners or shots-on-target pick
on that fixture — such a pick is discarded unread."""

# Which stats markets Opus may pick (1 Dec 2026). The user's rule: no stats
# market picked blind. After the 30 Nov 2026 provider change:
#   * corners, shots on target: the stats endpoint answers in a new flat shape,
#     read since 1 Dec by auto_results._parse_stats. It agreed with ESPN's box
#     scores on all 48 figures of 12 matches, so the averages and settlement
#     work again. Each pick is still dropped unless BOTH sides of its fixture
#     carry an average (_stat_pick_refusal).
#   * cards: OFF. match-referee answers "failed" for every match, so there is
#     no referee input. The lineup payload changed structure, so second-yellow
#     dismissals cannot be counted either. Every match with a red card is
#     unreadable, which also biases a team's card average low.
# Re-add "cards" only once a referee source and a second-yellow count both
# work again.
OPUS_STAT_MARKETS: tuple[str, ...] = ("corners", "shots_on_target")

# Referee cards (opus_referees, 4 Oct 2026): the fixture's referee and his
# 90-minute cards per match across the tracked competitions since July 2025
# (2025-26: the six domestic leagues only, added 14 Oct 2026), or 'referee
# unknown' (blank, under 5 matches, or a name collision). Shadow only.
#
# OFF since 1 Dec 2026. Since the 30 Nov provider change, football-get-match-
# referee answers {"status": "failed"} for every match, finished or upcoming,
# and match-detail carries no referee. Left on, it spent one call per fixture
# per run for nothing, and the nightly table batch (run_all.referee_backfill_job,
# also gated on this) died on the lineup change. Its stored league-id map also
# predates the namespace change, so the batch must not restart until that map
# has been checked against the new ids.
OPUS_REFEREE_CARDS = False

_OPUS_REFEREE_PROMPT = """

REFEREE: every fixture carries "referee" — either his average total cards per match (both teams,
90 minutes, the cards-market counting rule) over the matches he refereed since July 2025 — this season
in every tracked competition, the 2025-26 season in the six domestic leagues only — with the number of
matches it rests on, or the text "referee unknown". When it is unknown, make no assumption about the
referee in either direction."""

_STAT_MARKET_LINES = {
    "corners": """- Corners: bet_type "Total Corners", pick "Over 9.5 Corners"; or one team's: bet_type "Team Corners",
  pick "<Team> Over 4.5 Corners".""",
    "cards": """- Cards: bet_type "Total Cards", pick "Over 3.5 Cards"; or one team's: bet_type "Team Cards",
  pick "<Team> Under 1.5 Cards". Counting rule: every yellow card counts 1 and every red card counts 1;
  a player sent off for a second yellow counts 2 (one yellow plus one red). No booking points.""",
    "shots_on_target": """- Shots on target: bet_type "Total Shots on Target", pick "Over 8.5 Shots on Target"; or one team's:
  bet_type "Team Shots on Target", pick "<Team> Over 4.5 Shots on Target".""",
}
_STAT_MARKET_NAMES = {"corners": "corners", "cards": "cards", "shots_on_target": "shots on target"}
_stat_on = [k for k in _STAT_MARKET_LINES if k in OPUS_STAT_MARKETS]
_stat_off = [_STAT_MARKET_NAMES[k] for k in _STAT_MARKET_LINES if k not in OPUS_STAT_MARKETS]

_OPUS_EXTENDED_MARKETS_PROMPT = """

ADDITIONAL MARKETS — you may also recommend these, using EXACTLY these formats:
- Draw No Bet: bet_type "Draw No Bet", pick "<Team>" (e.g. "Arsenal"). Stake refunded on a draw.
- Goals Over/Under on the 1.5 or 3.5 line: bet_type "Over/Under 1.5 Goals" or "Over/Under 3.5 Goals",
  pick "Over 1.5 Goals" / "Under 3.5 Goals". The bet_type and the pick must state the SAME line.
- Team total goals: bet_type "Team Total Goals", pick "<Team> Over 1.5 Goals" or "<Team> Under 0.5 Goals"
  — the goals of that one team only, half-goal lines only.
- Win to nil: bet_type "Win to Nil", pick "<Team> to Win to Nil" — the team wins AND concedes nothing.
""" + "\n".join(_STAT_MARKET_LINES[k] for k in _stat_on) + ("""
For """ + " and ".join(_STAT_MARKET_NAMES[k] for k in _stat_on) + """ no live market prices are provided,
so estimate the odds the way you would for any market. Use half lines (x.5) only. Recommend them only on a
fixture where BOTH teams carry a stat average (see TEAM STAT AVERAGES)."""
     if _stat_on else "") + """
All of these settle on 90 minutes plus stoppage time only. On knockout fixtures you may append
"(90 min)" to the pick, but NEVER "(Full-Time incl. ET/Pens)", and never put any other text in brackets.
Never recommend """ + "".join(f"{n} markets, " for n in _stat_off) + """total shots, fouls, offsides,
booking points, half-time, handicap or "most corners/cards" markets, or any market not listed in this
prompt — they cannot be settled.

Return ONLY the JSON block, no other text."""


def _stat_pick_refusal(pick: dict, fixtures_by_match: dict[str, dict]) -> str | None:
    """
    Why a stats-market pick must be dropped, or None to keep it (non-stats
    picks are always kept). The prompt asks the same, but a prompt is not a
    gate: a stats pick survives only when its market is in OPUS_STAT_MARKETS
    and BOTH sides of its fixture carry a real stat average, a dict and not an
    INSUFFICIENT DATA / UNAVAILABLE sentence. That is the 'never blind' rule,
    and it also covers Odds API fixtures (no team ids, so never an average).
    """
    from auto_results import classify_market, stat_market_kind

    bt, pk = pick.get("bet_type") or "", pick.get("pick") or ""
    if classify_market(bt, pk) != "stat":
        return None
    f = fixtures_by_match.get(pick.get("match") or "")
    kind = stat_market_kind(bt, pk, *((f["home"], f["away"]) if f else ("", "")))
    if kind not in OPUS_STAT_MARKETS:
        return f"{_STAT_MARKET_NAMES.get(kind, 'this stats')} market is off (OPUS_STAT_MARKETS)"
    if f is None:
        return "fixture not found in the pool, so its stat averages cannot be checked"
    for side in ("home", "away"):
        if not isinstance(f.get(f"{side}_stats_last10"), dict):
            return f"no {side} stat average for this fixture"
    return None


def opus_enabled() -> bool:
    """True only when the opus-shadow channel key is configured."""
    from discord_bot import DISCORD_CHANNELS
    return bool(DISCORD_CHANNELS.get(OPUS_CHANNEL))


# ── Analysis ─────────────────────────────────────────────────────────────────

def analyse_with_opus(
    fixtures_by_league: dict[str, list[dict]],
    stat_context: dict | None = None,
    referee_context: dict | None = None,
) -> list[dict]:
    """
    The production payload and SYSTEM_PROMPT, model swapped to Opus 5.

    Rank and tier are assigned here from array position for the same reason
    main.analyse_with_claude does it: dedup and the cap operate on position, so
    a model-returned rank number could tier a pick differently from where it
    actually sits. Never pads — a short list is the correct outcome.

    `stat_context` (opus_stats.build_stat_averages' shape, keyed by match_id)
    is merged into the payload's COPIES of the fixtures; the production pool
    itself is never mutated.
    """
    # Imported inside the function: main.py imports this module lazily from
    # daily_picks_job, so a module-level back-import would be circular.
    from main import (
        SYSTEM_PROMPT,
        _strip_code_fences,
        claude,
    )
    from excel_tracker import PICK_TIER_CORE, PICK_TIER_EXTENDED
    from usage_tracker import record_anthropic_usage

    _STRIP = {"home_id", "away_id", "fixture_source"}
    clean = {
        league: [{k: v for k, v in f.items() if k not in _STRIP} for f in fixtures]
        for league, fixtures in fixtures_by_league.items()
    }
    for context in (stat_context, referee_context):
        if context:
            for fixtures in clean.values():
                for f in fixtures:
                    f.update(context.get(f.get("match_id")) or {})
    payload = json.dumps(clean, indent=2, default=str)

    # The shadow's own addendum is appended to a COPY here; main.SYSTEM_PROMPT —
    # what production sends — is never modified.
    system_prompt = (
        SYSTEM_PROMPT
        + (_OPUS_STAT_AVERAGES_PROMPT if stat_context else "")
        + (_OPUS_REFEREE_PROMPT if referee_context else "")
        + (_OPUS_EXTENDED_MARKETS_PROMPT if OPUS_EXTENDED_MARKETS else "")
    )

    message = claude.messages.create(
        model=OPUS_MODEL,
        max_tokens=OPUS_MAX_TOKENS,
        system=system_prompt,
        output_config={"effort": OPUS_EFFORT},
        messages=[{
            "role": "user",
            "content": f"Upcoming fixtures (next 48 hours):\n\n{payload}",
        }],
    )

    try:
        record_anthropic_usage("opus-shadow", OPUS_MODEL, message.usage)
    except Exception as exc:
        log.warning("opus_shadow: usage recording failed (non-fatal): %s", exc)

    u = message.usage
    log.info(
        "OPUS 5 SHADOW: %d in + %d out tokens (effort=%s) = $%.4f this call",
        u.input_tokens, u.output_tokens, OPUS_EFFORT,
        (u.input_tokens * 5.0 + u.output_tokens * 25.0) / 1_000_000,
    )

    # Opus 5 returns thinking block(s) before the text block, so take the first
    # TEXT block rather than content[0] — the exact bug that broke the Fable
    # shadow on its first live run (fixed in 03b3ff0, 12 Jul 2026).
    raw = next(
        (b.text for b in message.content if getattr(b, "type", "") == "text"), ""
    ).strip()
    if not raw:
        raise ValueError(
            f"Opus 5 returned no text block (stop_reason={message.stop_reason})"
        )

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = json.loads(_strip_code_fences(raw))

    picks = data.get("picks", [])
    seen: set[tuple] = set()
    deduped: list[dict] = []
    for pick in picks:
        key = (pick.get("match"), pick.get("bet_type"))
        if key not in seen:
            seen.add(key)
            deduped.append(pick)

    # No stats market picked blind (1 Dec 2026), enforced here and not only
    # asked for in the prompt. Before the cap, so a dropped pick frees its slot.
    by_match = {f"{f.get('home')} vs {f.get('away')}": f
                for fixtures in clean.values() for f in fixtures}
    kept: list[dict] = []
    for pick in deduped:
        why = _stat_pick_refusal(pick, by_match)
        if why:
            log.warning("opus_shadow: dropped '%s — %s': %s",
                        pick.get("match"), pick.get("pick"), why)
            continue
        kept.append(pick)
    deduped = kept

    if len(deduped) > OPUS_MAX_PICKS_PER_RUN:
        log.warning(
            "opus_shadow: %d picks returned, capping at %d",
            len(deduped), OPUS_MAX_PICKS_PER_RUN,
        )
        deduped = deduped[:OPUS_MAX_PICKS_PER_RUN]

    # Core eligibility follows production's probation list (22 Sep 2026). Rank
    # stays purely positional — it is what the embed and the sheet show — but a
    # pick from an EXTENDED_ONLY_COMPETITIONS competition is never tagged Core,
    # so Core here counts the first OPUS_CORE_PICKS_PER_RUN ELIGIBLE picks.
    #
    # This is the one production constant the shadow deliberately inherits, and
    # the reason is the experiment itself: the whole value of the shadow is
    # Core-vs-Core, and on an international break the Nations League can be the
    # entire slate. Left alone, production would post 0 Core that day while the
    # shadow posted 5, and the two Core series would stop measuring the same
    # thing. It costs nothing to inherit — same single call, same 10-pick cap,
    # same 5 Core; only WHICH picks carry the Core tag changes. (Contrast the
    # per-competition fan-out, which is frozen for cost reasons — see the header.)
    #
    # Rank and tier therefore decouple here exactly as they did in production on
    # 15 Aug 2026: a rank-3 pick can be Extended and a rank-7 pick Core. Never
    # re-derive the tier from the rank number.
    #
    # Extended-market picks (OPUS_EXTENDED_MARKETS) are barred from Core the same
    # way: Core is the comparison with Sonnet, which is not offered those markets.
    from auto_results import classify_market, is_extended_market
    from main import EXTENDED_ONLY_COMPETITIONS

    n_core = 0
    for i, pick in enumerate(deduped, 1):
        pick["rank"] = i
        bt, pk = pick.get("bet_type") or "", pick.get("pick") or ""
        if OPUS_EXTENDED_MARKETS and classify_market(bt, pk) == "stat":
            pick["market_tag"] = OPUS_ESTIMATED_ODDS_TAG
        elif OPUS_EXTENDED_MARKETS and is_extended_market(bt, pk):
            pick["market_tag"] = OPUS_MARKET_TAG
        else:
            pick["market_tag"] = ""
        eligible = (pick.get("league") not in EXTENDED_ONLY_COMPETITIONS
                    and not pick["market_tag"])
        if eligible and n_core < OPUS_CORE_PICKS_PER_RUN:
            pick["pick_tier"] = PICK_TIER_CORE
            n_core += 1
        else:
            pick["pick_tier"] = PICK_TIER_EXTENDED

    log.info("opus_shadow: %d pick(s) — %d Core, %d Extended",
             len(deduped), n_core, len(deduped) - n_core)
    return deduped


# ── Discord ──────────────────────────────────────────────────────────────────

def _opus_embed(pick: dict) -> dict:
    """
    One Opus pick as a Discord embed, labelled so it can never be mistaken for
    a production pick: the author line names the model and the tier, and the
    stake carries a SIM tag because no Opus pick is staked for real.
    """
    from discord_bot import build_pick_embed

    league = pick.get("league", "")
    tier = pick.get("pick_tier", "")
    rank = pick.get("rank")
    context = f"OPUS 5 SHADOW · {league} · {tier}"
    if rank:
        context += f" #{rank}"
    if pick.get("market_tag"):
        context += f" · {pick['market_tag'].upper()}"

    shown = dict(pick)
    stake_info = pick.get("stake_info") or {}
    if stake_info.get("stake") is not None:
        note = f" ({stake_info['note']})" if stake_info.get("note") else ""
        shown["stake_display"] = f"EUR {float(stake_info['stake']):.2f} SIM{note}"
    return build_pick_embed(shown, context=context)


# ── Entry point called from daily_picks_job ──────────────────────────────────

def run_opus_shadow(
    fixtures_by_league: dict[str, list[dict]],
    kickoff_lookup: dict[str, str],
    *,
    dry_run: bool = False,
) -> list[dict]:
    """
    Analyse the ALREADY-ENRICHED production fixture pool with Opus 5, log the
    picks to the shadow tab, and post them to the opus-shadow channel.

    Returns the picks (empty list when the experiment is off or produced none).
    Callers treat any exception as non-fatal — see the wrapper in main.py.
    """
    if not opus_enabled():
        log.info("opus_shadow: '%s' not configured — skipping (no cost)", OPUS_CHANNEL)
        return []
    if not fixtures_by_league or not any(fixtures_by_league.values()):
        log.info("opus_shadow: empty fixture pool — nothing to analyse (no cost)")
        return []

    from discord_bot import send_to_discord
    from main import enrich_picks_with_real_odds
    from opus_tracker import (
        apply_opus_formatting,
        calculate_opus_stake,
        init_opus_sheet,
        log_opus_pick,
    )

    stat_context = None
    if OPUS_STAT_AVERAGES:
        from opus_stats import build_stat_averages, unavailable_for_all
        try:
            stat_context = build_stat_averages(fixtures_by_league)
        except Exception as exc:
            # Opus is still told, fixture by fixture, that there is no average —
            # silence would read as "no stats exist" rather than "fetch failed".
            log.warning("opus_shadow: stat averages failed — marking all unavailable: %s", exc)
            stat_context = unavailable_for_all(fixtures_by_league, "the stats fetch failed this run")

    referee_context = None
    if OPUS_REFEREE_CARDS:
        from opus_referees import build_referee_context, unknown_for_all
        try:
            referee_context = build_referee_context(fixtures_by_league)
        except Exception as exc:
            log.warning("opus_shadow: referee context failed — all 'referee unknown': %s", exc)
            referee_context = unknown_for_all(fixtures_by_league)

    picks = analyse_with_opus(fixtures_by_league, stat_context, referee_context)
    if not picks:
        log.info("opus_shadow: Opus returned no picks — nothing to log")
        return []

    # Opus picks different fixtures than Sonnet, so it needs its own market
    # prices. Non-fatal: without them the picks stay Opus-odds-only, exactly as
    # Conference/Europa qualifying already are.
    # Extended-market picks are left out: _match_market_odds knows only h2h,
    # match totals and spreads, so it would price 'Arsenal Over 1.5' off the
    # MATCH 1.5 line. No price is right; a wrong one is not. They stay on
    # Opus's own odds.
    try:
        enrich_picks_with_real_odds([p for p in picks if not p.get("market_tag")], job="opus-shadow")
    except Exception as exc:
        log.warning("opus_shadow: odds enrichment failed — Opus odds only: %s", exc)

    # Flat €100 per pick off a €1000 SIM bank — same figure for every row, so it
    # is resolved once rather than per pick.
    stake_info = calculate_opus_stake()
    for pick in picks:
        pick["stake_info"] = stake_info

    if dry_run:
        print("\n" + "=" * 74)
        print(f"OPUS 5 SHADOW (dry run) — {len(picks)} pick(s), effort={OPUS_EFFORT}")
        print("=" * 74)
        for p in picks:
            k = p.get("stake_info") or {}
            print(f'  #{p.get("rank"):<2} [{p.get("pick_tier"):8}] {p["match"]}')
            print(f'      {p["bet_type"]}: {p["pick"]} @ {p["odds"]} '
                  f'({p.get("confidence")}, p={p.get("probability")}, '
                  f'stake=EUR {k.get("stake", "n/a")} SIM)')
        print("=" * 74)
        print("--dry-run: nothing logged, nothing sent.\n")
        return picks

    try:
        init_opus_sheet()
    except Exception as exc:
        log.error("opus_shadow: sheet init failed: %s", exc)

    for pick in picks:
        try:
            claude_prob = pick.get("probability")
            log_opus_pick(
                match=pick["match"],
                league=pick.get("league", ""),
                bet_type=pick["bet_type"],
                pick=pick["pick"],
                odds=float(pick["odds"]),
                confidence=pick.get("confidence", "N/A"),
                claude_prob=float(claude_prob) if claude_prob is not None else None,
                market_prob=pick.get("market_prob"),
                kickoff_utc=kickoff_lookup.get(pick["match"], ""),
                market_odds=pick.get("market_odds"),
                pick_tier=pick.get("pick_tier"),
                stake=(pick.get("stake_info") or {}).get("stake"),
                market_tag=pick.get("market_tag", ""),
            )
        except Exception as exc:
            log.warning("opus_shadow: failed to log %s: %s", pick.get("match"), exc)

    # Once per run, after the whole batch is appended — appended rows carry no
    # formatting, and one repaint costs one API call where per-pick would cost N.
    apply_opus_formatting()

    # Text embeds, all leagues, both tiers. No cards — the shadow is a data
    # experiment, not a published product surface.
    sent = 0
    for pick in picks:
        if send_to_discord(OPUS_CHANNEL, embed=_opus_embed(pick)):
            sent += 1
    log.info("opus_shadow: posted %d/%d embed(s) to '%s'", sent, len(picks), OPUS_CHANNEL)
    return picks


# ── Settlement (reuses the production evaluation engine) ─────────────────────

def run_opus_auto_results(lookback_days: int = 2) -> tuple[dict, list[dict]]:
    """
    Settle Opus Shadow rows with the IDENTICAL evaluation logic as production —
    only the tab differs, via run_auto_results' three hooks. Deliberately no
    second engine: the 9-11 Jul 2026 tennis outage came from a bespoke
    settlement path against a results endpoint that could not return finished
    matches, and a copy-paste engine here would be the same class of risk.

    Results go to the SHEET ONLY — the returned 'resolved' list is intentionally
    not delivered anywhere, so nothing settles into a Discord channel.
    """
    if not opus_enabled():
        return {}, []

    from auto_results import run_auto_results
    from opus_tracker import (
        finalize_opus_sheet,
        get_pending_opus_rows,
        update_opus_row_result,
    )

    # alert_scope is load-bearing, not cosmetic: run_auto_results' PENDING-alert
    # dedup sets are module-level and shared with the football pipeline. Without
    # a distinct scope, an Opus PENDING on a fixture Sonnet also picked would
    # consume football's alert slot — and since this caller delivers no alerts,
    # that football row's alert would never be raised anywhere and it could
    # strand silently. Both pipelines analyse the same fixtures with the same
    # prompt, so the collision is expected rather than hypothetical.
    return run_auto_results(
        lookback_days,
        pending_source=get_pending_opus_rows,
        row_writer=update_opus_row_result,
        finalizer=finalize_opus_sheet,
        alert_scope="opus-shadow",
        # The ONLY caller that sets this — production's run_auto_results calls
        # leave it False, so Draw No Bet, team totals and win to nil never settle
        # on the football tab.
        extended_markets=OPUS_EXTENDED_MARKETS,
    )


if __name__ == "__main__":
    import sys

    from env_loader import load_env

    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if "--results" in sys.argv:
        stats, resolved = run_opus_auto_results(lookback_days=7)
        print(f"Opus shadow settlement: {stats}")
        for r in resolved:
            print(f"  {r.get('match')} — {r.get('result')} ({r.get('pnl')}u)")
        raise SystemExit(0)

    if "--now" in sys.argv or "--dry-run" in sys.argv:
        from main import (
            _kickoff_lookup,
            enrich_with_context,
            fetch_upcoming_matches,
            fixture_pool,
        )

        fx = fixture_pool(fetch_upcoming_matches())
        if not fx:
            print("No upcoming fixtures — nothing to analyse.")
            raise SystemExit(1)
        try:
            enrich_with_context(fx)
        except Exception as exc:
            log.warning("Context enrichment failed — proceeding without: %s", exc)
        run_opus_shadow(fx, _kickoff_lookup(fx), dry_run="--dry-run" in sys.argv)
        raise SystemExit(0)

    print(__doc__)
